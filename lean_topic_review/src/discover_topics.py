"""Stage 1: establish the authoritative topic universe.

Writes:
  outputs/audit/topic_universe_audit.json   counts, ID list, gaps, discrepancies, missing inputs
  outputs/audit/topic_book_index.parquet    (topic_id, work_id) -> n_sentences + best-similarity sentence

The authoritative topic IDs are those of the model that produced the sentence
assignments. Files listed under ``audit_only`` in the config are read here only
to explain earlier topic counts; nothing downstream reads them.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from .common import (
    REPRESENTATIONS,
    duckdb_connect,
    file_fingerprint,
    load_config,
    log,
    output_dir,
    parquet_fingerprint,
    resolve,
    sentence_topic_files,
    sha256_file,
    sql_file_list,
    utc_now,
    write_json,
)
from .load_representations import load_representations, load_representative_docs

# Stage 10 notebook 00 prevalence screen (reconstructed): present in >=5% of books, mean share >=0.0005.
SCREEN_MIN_BOOK_FRACTION = 0.05
SCREEN_MIN_MEAN_SHARE = 0.0005


def model_topic_ids(model_dir: Path) -> tuple[list[int], str]:
    topics_json = model_dir / "model_compare" / "topics.json"
    if topics_json.exists():
        data = json.loads(topics_json.read_text(encoding="utf-8"))
        ids = {int(t) for t in (data.get("topic_representations") or {})}
        ids |= {int(t) for t in (data.get("topic_sizes") or {})}
        return sorted(t for t in ids if t >= 0), str(topics_json)
    info = model_dir / "topic_info.csv"
    if info.exists():
        with info.open(newline="", encoding="utf-8") as fh:
            return sorted(int(r["Topic"]) for r in csv.DictReader(fh) if int(r["Topic"]) >= 0), str(info)
    return [], "missing"


def build_topic_book_index(con, files: list[str], out_path: Path) -> None:
    """One aggregate scan: per (topic, book) counts and the highest-similarity sentence (ties: earliest)."""
    order_key = "{'p': max_topic_prob, 'c': -chapter_index, 's': -sentence_index}"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    con.execute(
        f"""
        COPY (
            SELECT topic::INTEGER AS topic_id,
                   work_id,
                   count(*) AS n_sentences,
                   max(max_topic_prob) AS best_similarity,
                   arg_max(chapter_index, {order_key}) AS best_chapter_index,
                   arg_max(sentence_index, {order_key}) AS best_sentence_index
            FROM read_parquet({sql_file_list(files)})
            WHERE topic >= 0
            GROUP BY topic, work_id
            ORDER BY topic_id, work_id
        ) TO '{out_path.as_posix()}' (FORMAT parquet)
        """
    )


def assignment_summary(con, files: list[str], index_path: Path) -> dict[str, Any]:
    totals = con.execute(
        f"""
        SELECT count(*), count(*) FILTER (WHERE topic = -1), count(DISTINCT work_id)
        FROM read_parquet({sql_file_list(files)})
        """
    ).fetchone()
    per_topic = con.execute(
        f"""
        SELECT topic_id, sum(n_sentences)::BIGINT, count(*)::BIGINT
        FROM read_parquet('{index_path.as_posix()}') GROUP BY topic_id ORDER BY topic_id
        """
    ).fetchall()
    return {
        "n_rows": int(totals[0]),
        "n_outlier_rows": int(totals[1]),
        "outlier_share": round(totals[1] / totals[0], 6) if totals[0] else None,
        "n_books": int(totals[2]),
        "per_topic": {int(t): {"n_assigned_sentences": int(n), "n_books": int(b)} for t, n, b in per_topic},
    }


def prevalence_screen(con, index_path: Path, n_books_total: int) -> list[int]:
    if not n_books_total:
        return []
    rows = con.execute(
        f"""
        WITH idx AS (SELECT * FROM read_parquet('{index_path.as_posix()}')),
             totals AS (SELECT work_id, sum(n_sentences) AS assigned FROM idx GROUP BY work_id)
        SELECT topic_id,
               count(*) / {n_books_total}::DOUBLE AS book_fraction,
               sum(n_sentences / assigned::DOUBLE) / {n_books_total}::DOUBLE AS mean_share
        FROM idx JOIN totals USING (work_id)
        GROUP BY topic_id
        """
    ).fetchall()
    return sorted(
        int(t) for t, frac, share in rows if frac >= SCREEN_MIN_BOOK_FRACTION and share >= SCREEN_MIN_MEAN_SHARE
    )


def prob_column_check(con, files: list[str], n_model_topics: int, sample_rows: int = 2000) -> dict[str, Any]:
    names = [n for n in pq.read_schema(files[0]).names if n.startswith("prob_")]
    result: dict[str, Any] = {"n_prob_columns": len(names), "n_model_topics": n_model_topics}
    if not names:
        result["note"] = "no prob_* columns"
        return result
    names = sorted(names, key=lambda n: int(n.split("_")[1]))
    cols = ", ".join(names)
    rows = con.execute(
        f"SELECT topic, {cols} FROM read_parquet('{files[0]}') WHERE topic >= 0 LIMIT {sample_rows}"
    ).fetchall()
    offsets = Counter()
    for row in rows:
        probs = row[1:]
        argmax = max(range(len(probs)), key=lambda i: (probs[i] if probs[i] is not None else float("-inf")))
        offsets[argmax - int(row[0])] += 1
    if offsets:
        offset, count = offsets.most_common(1)[0]
        result.update(
            {
                "sampled_rows": len(rows),
                "argmax_minus_topic_most_common": offset,
                "share_with_that_offset": round(count / len(rows), 4),
                "interpretation": (
                    "prob_0 is the outlier column; prob_(k+1) belongs to topic k" if offset == 1
                    else "prob_k belongs to topic k" if offset == 0
                    else "unexpected offset; inspect manually"
                ),
            }
        )
    return result


def model_identity(inference_dir: Path, comparison_dir: Path | None) -> dict[str, Any]:
    if comparison_dir is None or not comparison_dir.exists():
        return {"status": "not_checked", "reason": f"comparison model dir missing: {comparison_dir}"}
    rel_files = sorted(
        str(p.relative_to(inference_dir))
        for p in inference_dir.rglob("*")
        if p.is_file() and not p.name.startswith("topic_info_backup")
    )
    differing, missing = [], []
    for rel in rel_files:
        other = comparison_dir / rel
        if not other.exists():
            missing.append(rel)
        elif sha256_file(inference_dir / rel) != sha256_file(other):
            differing.append(rel)
    result: dict[str, Any] = {"files_compared": len(rel_files), "differing_files": differing, "missing_in_comparison": missing}
    a, b = inference_dir / "model_compare" / "topics.json", comparison_dir / "model_compare" / "topics.json"
    if a.exists() and b.exists():
        reps_a = json.loads(a.read_text())["topic_representations"]
        reps_b = json.loads(b.read_text())["topic_representations"]
        top = lambda reps, t: [w for w, _ in (reps.get(t) or [])[:10]]  # noqa: E731
        ids = sorted(set(reps_a) | set(reps_b), key=int)
        result["n_topics_inference"] = sum(1 for t in reps_a if int(t) >= 0)
        result["n_topics_comparison"] = sum(1 for t in reps_b if int(t) >= 0)
        result["topics_with_different_top10_main_words"] = [int(t) for t in ids if top(reps_a, t) != top(reps_b, t)]
    if not differing and not missing:
        result["status"] = "identical_files"
    elif result.get("topics_with_different_top10_main_words") == [] and result.get("n_topics_inference") == result.get("n_topics_comparison"):
        result["status"] = "same_topics_different_files"
    else:
        result["status"] = "different_models"
    return result


def _truthy(value: Any) -> bool:
    return str(value).strip().lower() in {"true", "1", "yes"}


def historical_reconciliation(cfg: dict[str, Any], universe: list[int]) -> dict[str, Any]:
    """Explain earlier topic counts. Only IDs and reason codes are read; never labels or text."""
    paths = {k: resolve(v) for k, v in (cfg.get("audit_only") or {}).items() if v}
    found = {k: bool(p and p.exists()) for k, p in paths.items()}
    reasons: dict[int, list[str]] = {}
    labeled: set[int] | None = None

    p = paths.get("previously_labeled_ids")
    if p and p.exists():
        if p.suffix == ".json":
            labeled = {int(r["topic_id"]) for r in json.loads(p.read_text())}
        else:
            import duckdb

            labeled = {int(r[0]) for r in duckdb.sql(f"SELECT topic_id FROM read_parquet('{p.as_posix()}')").fetchall()}

    p = paths.get("stage07_quality_audit_csv")
    if p and p.exists():
        with p.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                tid = int(row.get("Topic", row.get("topic_id")))
                if _truthy(row.get("hard_exclude_candidate")):
                    reasons.setdefault(tid, []).append("stage07_hard_exclude")
                if _truthy(row.get("soft_review_candidate")):
                    reasons.setdefault(tid, []).append("stage07_soft_review")

    p = paths.get("stage08a_adjudication_jsonl")
    if p and p.exists():
        with p.open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    rec = json.loads(line)
                    decision = rec.get("llm_quality_decision")
                    if decision and decision != "pass_to_labeling":
                        reasons.setdefault(int(rec["topic_id"]), []).append(f"stage08a_{decision}")

    out: dict[str, Any] = {"sources_found": found}
    if labeled is not None:
        not_labeled = sorted(set(universe) - labeled)
        out.update(
            {
                "n_previously_labeled": len(labeled),
                "previously_labeled_ids_outside_universe": sorted(labeled - set(universe)),
                "ids_not_previously_labeled": not_labeled,
                "exclusion_reason_codes": {str(t): reasons.get(t, ["no_reason_found"]) for t in not_labeled},
            }
        )
    else:
        out["exclusion_reason_codes"] = {str(t): r for t, r in sorted(reasons.items())}
    return out


def book_counts_crosscheck(cfg: dict[str, Any], con, index_path: Path) -> dict[str, Any]:
    p = resolve((cfg.get("audit_only") or {}).get("book_topic_counts"))
    if not p or not p.exists():
        return {"status": "not_checked", "reason": f"missing: {p}"}
    row = con.execute(
        f"""
        WITH a AS (SELECT topic_id, work_id, n_sentences FROM read_parquet('{index_path.as_posix()}')),
             b AS (SELECT topic_id, book_id AS work_id, n_sentences FROM read_parquet('{p.as_posix()}') WHERE topic_id >= 0)
        SELECT count(*) FILTER (WHERE a.n_sentences IS NULL),
               count(*) FILTER (WHERE b.n_sentences IS NULL),
               count(*) FILTER (WHERE a.n_sentences <> b.n_sentences)
        FROM a FULL OUTER JOIN b USING (topic_id, work_id)
        """
    ).fetchone()
    return {
        "status": "match" if row == (0, 0, 0) else "mismatch",
        "pairs_only_in_book_topic_counts": int(row[0]),
        "pairs_only_in_assignments": int(row[1]),
        "pairs_with_different_counts": int(row[2]),
    }


def build_audit(cfg: dict[str, Any]) -> dict[str, Any]:
    model_dir = resolve(cfg["model"]["inference_model_dir"])
    audit_dir = output_dir(cfg, "audit")
    index_path = audit_dir / "topic_book_index.parquet"
    discrepancies: list[str] = []
    missing_inputs: list[str] = []

    model_ids, model_source = model_topic_ids(model_dir)
    if not model_ids:
        missing_inputs.append(f"model topic list under {model_dir}")

    files = sentence_topic_files(cfg)
    con = duckdb_connect(cfg)
    log(f"Scanning {len(files)} assignment file(s) into the topic-by-book index ...")
    build_topic_book_index(con, files, index_path)
    summary = assignment_summary(con, files, index_path)
    assigned_ids = sorted(summary["per_topic"])
    log(f"Assignments: {summary['n_rows']:,} rows, {len(assigned_ids)} topics with sentences, {summary['n_books']:,} books")

    if model_ids:
        universe, source = model_ids, f"model export ({model_source})"
    else:
        universe, source = assigned_ids, "sentence assignments (model export missing)"
        discrepancies.append("Model topic list missing; universe taken from assignments.")

    expected = cfg["inputs"].get("expected_n_topics")
    gaps = sorted(set(range(max(universe) + 1)) - set(universe)) if universe else []
    if expected is not None and len(universe) != expected:
        discrepancies.append(f"Universe has {len(universe)} topics; config expects {expected}.")
    if gaps:
        discrepancies.append(f"Topic IDs are not contiguous; gaps: {gaps}")
    no_assign = sorted(set(universe) - set(assigned_ids))
    extra = sorted(set(assigned_ids) - set(universe))
    if no_assign:
        discrepancies.append(f"{len(no_assign)} model topics have no full-corpus assignments: {no_assign}")
    if extra:
        discrepancies.append(f"Assignments contain topic IDs absent from the model: {extra}")

    reps, rep_meta = load_representations(model_dir, cfg["cards"]["main_keywords"], cfg["cards"]["aspect_keywords"])
    rep_docs = load_representative_docs(model_dir)
    missing_reps = {
        str(t): [r for r in REPRESENTATIONS if not reps.get(t, {}).get(r)]
        for t in universe
        if any(not reps.get(t, {}).get(r) for r in REPRESENTATIONS)
    }
    no_docs = [t for t in universe if not rep_docs.get(t)]
    if missing_reps:
        discrepancies.append(f"{len(missing_reps)} topics have at least one empty representation.")
    if no_docs:
        discrepancies.append(f"{len(no_docs)} topics have no BERTopic representative docs: {no_docs}")
    rep_ids_outside = sorted(set(reps) - set(universe))
    if rep_ids_outside:
        discrepancies.append(f"Representation topics outside the universe: {rep_ids_outside}")

    prob_check = prob_column_check(con, files, len(universe))
    identity = model_identity(model_dir, resolve((cfg.get("audit_only") or {}).get("comparison_model_dir")))
    if identity["status"] == "different_models":
        discrepancies.append(
            "The comparison model (source of earlier Stage 06-09 labels) differs from the inference model; "
            "earlier topic IDs may not refer to the same topics."
        )
    screened = prevalence_screen(con, index_path, summary["n_books"])
    history = historical_reconciliation(cfg, universe)
    crosscheck = book_counts_crosscheck(cfg, con, index_path)
    if crosscheck.get("status") == "mismatch":
        discrepancies.append("book_topic_counts.parquet disagrees with the assignments (see crosscheck).")

    per_topic = [
        {
            "topic_id": t,
            "n_assigned_sentences": summary["per_topic"].get(t, {}).get("n_assigned_sentences", 0),
            "n_books": summary["per_topic"].get(t, {}).get("n_books", 0),
            "empty_representations": missing_reps.get(str(t), []),
            "n_bertopic_representative_docs": len(rep_docs.get(t, [])),
        }
        for t in universe
    ]
    return {
        "created_at": utc_now(),
        "model_identifier": cfg["model"]["identifier"],
        "authoritative_n_topics": len(universe),
        "authoritative_topic_ids": universe,
        "authoritative_source": source,
        "expected_n_topics": expected,
        "topic_ids_contiguous": not gaps,
        "missing_ids_in_range": gaps,
        "assignments": {
            "files": [parquet_fingerprint(f) for f in files],
            "n_rows": summary["n_rows"],
            "n_outlier_rows": summary["n_outlier_rows"],
            "outlier_share": summary["outlier_share"],
            "n_books": summary["n_books"],
            "n_topics_with_assignments": len(assigned_ids),
            "topics_without_assignments": no_assign,
            "assignment_ids_not_in_model": extra,
        },
        "representations": {**rep_meta, "topics_with_empty_representations": missing_reps, "topics_without_representative_docs": no_docs},
        "prob_columns": prob_check,
        "model_identity": identity,
        "count_reconciliation": {
            "model_topics": len(universe),
            "topics_with_assignments": len(assigned_ids),
            "topics_passing_reconstructed_stage10_screen": len(screened),
            "previously_labeled_topics": history.get("n_previously_labeled"),
            "note_365": "No 365-topic count exists in the repository or these inputs.",
        },
        "historical_exclusions": history,
        "book_topic_counts_crosscheck": crosscheck,
        "inputs": {
            "inference_model_dir": str(model_dir),
            "model_files": [file_fingerprint(p) for p in sorted(model_dir.rglob("*")) if p.is_file()],
        },
        "per_topic": per_topic,
        "discrepancies": discrepancies,
        "missing_inputs": missing_inputs,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None)
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    audit = build_audit(cfg)
    path = output_dir(cfg, "audit") / "topic_universe_audit.json"
    write_json(path, audit)
    log(f"Authoritative topics: {audit['authoritative_n_topics']} ({audit['authoritative_source']})")
    log(f"Model identity vs comparison dir: {audit['model_identity']['status']}")
    for d in audit["discrepancies"]:
        log(f"DISCREPANCY: {d}")
    log(f"Wrote {path}")


if __name__ == "__main__":
    main()
