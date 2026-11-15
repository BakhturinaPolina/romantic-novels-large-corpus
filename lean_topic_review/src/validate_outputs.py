"""Stage 6: validate completeness and export the final classification table.

Checks the cards against the authoritative topic universe and re-validates every
stored classification against its card. Topics without a valid classification
are exported as ``unresolved``. Human edits (exported from the review HTML) are
merged into the table as separate columns; model outputs are never overwritten.

Writes outputs/final/: topic_classifications.jsonl, topic_classification_table.csv,
category_counts.csv, validation_report.json, summary.md, run_manifest.json.
Exit code 1 if any integrity error is found.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import jsonschema

from .build_cards import CARD_SCHEMA
from .classify_topics import load_categories, load_prompt, load_schema, run_key_for, validate_output
from .common import load_config, log, output_dir, read_json, read_jsonl, sha256_file, software_versions, utc_now, write_json, write_jsonl

FINAL_FIELDS = ("topic_id", "short_content_label", "primary_content_category", "classification_status",
                "brief_evidence_summary", "supporting_sentence_ids")


def check_cards(cards: list[dict[str, Any]], universe: list[int]) -> list[str]:
    errors = []
    ids = [c["topic_id"] for c in cards]
    if len(ids) != len(set(ids)):
        errors.append("duplicate topic IDs in cards")
    if sorted(ids) != sorted(universe):
        errors.append(f"cards do not match the universe: missing {sorted(set(universe) - set(ids))}, "
                      f"extra {sorted(set(ids) - set(universe))}")
    schema = json.loads(CARD_SCHEMA.read_text())
    for card in cards:
        try:
            jsonschema.validate(card, schema)
        except jsonschema.ValidationError as exc:
            errors.append(f"card {card.get('topic_id')}: {exc.message}")
        sids = [s["sentence_id"] for s in card["representative_sentences"] + card["random_sentences"] if s["sentence_id"]]
        if len(sids) != len(set(sids)):
            errors.append(f"card {card['topic_id']}: duplicate focal sentence IDs")
    return errors


def load_human_edits(path: Path | None, universe: set[int], category_ids: set[str]) -> tuple[dict[int, dict[str, Any]], list[str]]:
    if path is None:
        return {}, []
    latest: dict[int, dict[str, Any]] = {}
    issues = []
    for rec in read_jsonl(path):
        tid = rec.get("topic_id")
        if tid not in universe:
            issues.append(f"human edit for unknown topic {tid}")
            continue
        if rec.get("human_category") and rec["human_category"] not in category_ids:
            issues.append(f"human edit for topic {tid} has unknown category {rec['human_category']}")
            continue
        if rec.get("human_status") and rec["human_status"] not in {"clear", "mixed", "unclear"}:
            issues.append(f"human edit for topic {tid} has unknown status {rec['human_status']}")
            continue
        if tid not in latest or (rec.get("timestamp") or "") >= (latest[tid].get("timestamp") or ""):
            latest[tid] = rec
    return latest, issues


def selected_run_dir(cfg: dict[str, Any]) -> Path | None:
    selected = cfg["classification"].get("selected")
    if not selected:
        return None
    categories = load_categories(cfg)
    prompt = load_prompt(cfg, selected["prompt"], categories, load_schema(cfg, categories))
    return output_dir(cfg, "classifications") / run_key_for(prompt, selected["model"])


def validate(cfg: dict[str, Any], run_dir: Path | None = None, human_edits_path: Path | None = None) -> dict[str, Any]:
    audit = read_json(output_dir(cfg, "audit") / "topic_universe_audit.json")
    universe: list[int] = audit["authoritative_topic_ids"]
    cards_path = output_dir(cfg, "cards") / "topic_cards.jsonl"
    cards = list(read_jsonl(cards_path))
    by_id = {c["topic_id"]: c for c in cards}
    errors = check_cards(cards, universe)
    warnings: list[str] = []
    categories = load_categories(cfg)
    category_ids = [c["id"] for c in categories]
    schema = load_schema(cfg, categories)

    run_dir = run_dir or selected_run_dir(cfg)
    model: dict[int, dict[str, Any]] = {}
    unresolved_reason: dict[int, str] = {}
    run_manifest = None
    if run_dir is not None:
        if not run_dir.exists():
            raise FileNotFoundError(f"classification run not found: {run_dir}")
        run_manifest = read_json(run_dir / "run_manifest.json") if (run_dir / "run_manifest.json").exists() else None
        for rec in read_jsonl(run_dir / "classifications_raw.jsonl"):
            tid = int(rec["topic_id"])
            if tid not in by_id:
                errors.append(f"classification for topic {tid} which has no card")
                continue
            if rec.get("status") != "ok" or rec.get("output") is None:
                errors.append(f"topic {tid}: non-ok record in classifications_raw.jsonl")
                continue
            problems = validate_output(rec["output"], by_id[tid], schema)
            if problems:
                errors.append(f"topic {tid}: stored classification fails validation: {problems}")
                continue
            if tid in model:
                warnings.append(f"topic {tid}: several ok records; using the last")
            model[tid] = {**{k: rec["output"][k] for k in FINAL_FIELDS}, "source_run": rec["run_key"]}
        for rec in read_jsonl(run_dir / "errors.jsonl"):
            tid = int(rec["topic_id"])
            if tid not in model:
                unresolved_reason[tid] = rec.get("status", "failed")

    final = []
    for tid in universe:
        if tid in model:
            final.append(model[tid])
        else:
            final.append({"topic_id": tid, "short_content_label": None, "primary_content_category": None,
                          "classification_status": "unresolved", "brief_evidence_summary": None,
                          "supporting_sentence_ids": [], "source_run": None})
            if run_dir is not None:
                unresolved_reason.setdefault(tid, "not_attempted")

    human, human_issues = load_human_edits(human_edits_path, set(universe), set(category_ids))
    errors.extend(human_issues)

    model_counts = Counter(r["primary_content_category"] or "unresolved" for r in final)
    effective_counts = Counter(
        (human.get(r["topic_id"], {}).get("human_category") or r["primary_content_category"] or "unresolved") for r in final
    )
    status_counts = Counter(r["classification_status"] for r in final)

    report = {
        "created_at": utc_now(),
        "n_topics_in_universe": len(universe),
        "n_cards": len(cards),
        "evidence_status_counts": dict(Counter(c["evidence_status"] for c in cards)),
        "classification_run": str(run_dir) if run_dir else None,
        "n_classified": len(model),
        "n_unresolved": len(universe) - len(model),
        "unresolved_reasons": {str(k): v for k, v in sorted(unresolved_reason.items())},
        "classification_status_counts": dict(status_counts),
        "n_mixed_or_unclear": status_counts.get("mixed", 0) + status_counts.get("unclear", 0),
        "n_human_edits": len(human),
        "errors": errors,
        "warnings": warnings,
    }

    out = output_dir(cfg, "final")
    if run_dir is not None:
        write_jsonl(out / "topic_classifications.jsonl", final)
    _write_table(out / "topic_classification_table.csv", final, by_id, human)
    with (out / "category_counts.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["category", "n_topics_model", "n_topics_with_human_edits_applied"])
        for cat in category_ids + ["unresolved"]:
            w.writerow([cat, model_counts.get(cat, 0), effective_counts.get(cat, 0)])
    write_json(out / "validation_report.json", report)
    cards_manifest = read_json(output_dir(cfg, "cards") / "run_manifest.json")
    write_json(out / "run_manifest.json", {
        "created_at": utc_now(),
        "run_name": cfg["run_name"],
        "model_identifier": cfg["model"]["identifier"],
        "seed": cfg["seed"],
        "cards": {**{k: cards_manifest[k] for k in ("created_at", "assignment_files", "model_files", "representation_sources",
                                                     "evidence_status_counts", "topic_cards_sha256")},
                  "path": str(cards_path), "sha256": sha256_file(cards_path)},
        "classification": run_manifest,
        "human_edits": {"path": str(human_edits_path), "sha256": sha256_file(human_edits_path)} if human_edits_path else None,
        "completeness": {k: report[k] for k in ("n_topics_in_universe", "n_cards", "n_classified", "n_unresolved", "n_mixed_or_unclear")},
        "software": software_versions(),
    })
    _write_summary(out / "summary.md", report, model_counts, effective_counts, category_ids)
    return report


def _write_table(path: Path, final: list[dict[str, Any]], cards: dict[int, dict[str, Any]], human: dict[int, dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["topic_id", "n_assigned_sentences", "n_books", "evidence_status",
                    "model_label", "model_category", "model_status", "model_summary",
                    "human_label", "human_category", "human_status", "human_note", "human_reviewer",
                    "effective_label", "effective_category", "effective_status"])
        for r in final:
            c, h = cards[r["topic_id"]], human.get(r["topic_id"], {})
            w.writerow([
                r["topic_id"], c["n_assigned_sentences"], c["n_books"], c["evidence_status"],
                r["short_content_label"] or "", r["primary_content_category"] or "", r["classification_status"],
                r["brief_evidence_summary"] or "",
                h.get("human_label") or "", h.get("human_category") or "", h.get("human_status") or "",
                h.get("note") or "", h.get("reviewer") or "",
                h.get("human_label") or r["short_content_label"] or "",
                h.get("human_category") or r["primary_content_category"] or "",
                h.get("human_status") or r["classification_status"],
            ])


def _write_summary(path: Path, report: dict[str, Any], model_counts: Counter, effective_counts: Counter, category_ids: list[str]) -> None:
    lines = [
        "# Lean topic review: validation summary",
        "",
        f"- Topics in universe: {report['n_topics_in_universe']}; cards: {report['n_cards']} "
        f"(evidence status {report['evidence_status_counts']})",
        f"- Classified: {report['n_classified']}; unresolved: {report['n_unresolved']}; "
        f"mixed or unclear: {report['n_mixed_or_unclear']}",
        f"- Human edits merged: {report['n_human_edits']} (model classifications are LLM output unless a human edit exists)",
        f"- Errors: {len(report['errors'])}; warnings: {len(report['warnings'])}",
        "",
        "| category | model | with human edits |",
        "|---|---|---|",
    ]
    lines += [f"| {c} | {model_counts.get(c, 0)} | {effective_counts.get(c, 0)} |" for c in category_ids + ["unresolved"]]
    if report["errors"]:
        lines += ["", "## Errors", ""] + [f"- {e}" for e in report["errors"]]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None)
    parser.add_argument("--run-dir", default=None, help="classification run dir (default: classification.selected)")
    parser.add_argument("--human-edits", default=None, help="human_review_edits*.jsonl exported from the review HTML")
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    report = validate(cfg, Path(args.run_dir) if args.run_dir else None, Path(args.human_edits) if args.human_edits else None)
    log(f"Cards {report['n_cards']}/{report['n_topics_in_universe']}; classified {report['n_classified']}; "
        f"unresolved {report['n_unresolved']}; mixed/unclear {report['n_mixed_or_unclear']}")
    for e in report["errors"]:
        log(f"ERROR: {e}")
    if report["errors"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
