"""Stage 2: build one evidence-only card per topic (offline, no API key).

Writes (under outputs/cards/, or outputs/cards_subset/ with --topics):
  topic_cards.jsonl          one card per authoritative topic
  sampling_provenance.jsonl  seed, sampled books, focal keys, representative-doc links
  run_manifest.json          fingerprints, versions, seed, completeness counts
and outputs/private/book_id_map.json (anonymous book ID -> real work_id).

Cards contain keywords, sentences and counts only: no earlier labels,
taxonomy codes, hypothesis codes, ratings or model interpretations.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import jsonschema

from .common import (
    PACKAGE_ROOT,
    REPRESENTATIONS,
    anon_book_id,
    book_salt,
    duckdb_connect,
    file_fingerprint,
    load_config,
    log,
    make_sentence_id,
    normalize_text,
    output_dir,
    read_json,
    resolve,
    sentence_topic_files,
    sha256_file,
    software_versions,
    text_flags,
    utc_now,
    write_json,
    write_jsonl,
)
from .load_representations import load_representations, load_representative_docs
from .sample_sentences import fetch_csv_texts, load_index, sample_topics

CARD_SCHEMA = PACKAGE_ROOT / "schemas" / "topic_card.schema.json"


def _sentence_record(key, source: str, context: dict, salt: str, short_tokens: int, csv_texts: dict | None) -> dict[str, Any]:
    book = anon_book_id(key[0], salt)
    ctx = context.get(key)
    focal = ctx["focal"] if ctx else None
    flags = text_flags(focal, short_tokens) if ctx else ["focal_not_found_in_corpus"]
    if ctx and ctx["duplicate_key"]:
        flags.append("duplicate_corpus_key")
    if csv_texts is not None and key in csv_texts and csv_texts[key] != focal:
        flags.append("text_differs_from_csv")
    return {
        "sentence_id": make_sentence_id(book, key[1], key[2]),
        "book_id": book,
        "source": source,
        "focal": focal if focal is not None else "",
        "context_before": list(ctx["before"]) if ctx else [],
        "context_after": list(ctx["after"]) if ctx else [],
        "text_flags": flags,
    }


def _unlinked_record(stored_text: str, short_tokens: int) -> dict[str, Any]:
    return {
        "sentence_id": None,
        "book_id": None,
        "source": "representative_bertopic",
        "focal": stored_text,
        "context_before": [],
        "context_after": [],
        "text_flags": ["unlinked_representative_doc"] + text_flags(stored_text, short_tokens),
    }


def _mark_duplicate_texts(sentences: list[dict[str, Any]]) -> None:
    seen: dict[str, int] = {}
    for s in sentences:
        norm = normalize_text(s["focal"])
        seen[norm] = seen.get(norm, 0) + 1
    for s in sentences:
        if seen[normalize_text(s["focal"])] > 1 and "duplicate_text_in_card" not in s["text_flags"]:
            s["text_flags"].append("duplicate_text_in_card")


def assemble_card(topic_id: int, counts: dict[str, int], reps: dict[str, list], sel: dict[str, Any] | None,
                  card_cfg: dict[str, Any], salt: str, csv_texts: dict | None) -> dict[str, Any]:
    short = int(card_cfg["short_sentence_tokens"])
    notes: list[str] = []
    shortfall = False
    representative: list[dict[str, Any]] = []
    randoms: list[dict[str, Any]] = []
    if sel:
        context = sel["context"]
        for r in sel["representatives"]:
            if r["key"] is None:
                representative.append(_unlinked_record(r["stored_text"], short))
            else:
                representative.append(_sentence_record(r["key"], r["source"], context, salt, short, csv_texts))
        randoms = [_sentence_record(k, "random", context, salt, short, csv_texts) for k in sel["random_keys"]]

    n_assigned = counts.get("n_assigned_sentences", 0)
    n_books = counts.get("n_books", 0)
    for rep in REPRESENTATIONS:
        if not reps.get(rep):
            notes.append(f"representation '{rep}' is empty in the model export")
            shortfall = True
    if n_assigned == 0:
        notes.append("no sentences are assigned to this topic in the full corpus")
    n_unlinked = sum(1 for s in representative if s["sentence_id"] is None)
    if n_unlinked:
        notes.append(f"{n_unlinked} BERTopic representative doc(s) could not be linked to an assigned sentence")
        shortfall = True
    if len(representative) < int(card_cfg["representative_target"]):
        notes.append(f"{len(representative)} representative sentences (target {card_cfg['representative_target']})")
        shortfall = True
    random_books = len({s["book_id"] for s in randoms})
    if len(randoms) < int(card_cfg["random_target"]):
        notes.append(f"{len(randoms)} random sentences (target {card_cfg['random_target']})")
        shortfall = True
    if random_books < int(card_cfg["random_min_books"]):
        notes.append(f"random sentences come from {random_books} books; topic occurs in {n_books} books "
                     f"(target {card_cfg['random_min_books']})")
        shortfall = True
    flagged = sum(1 for s in representative + randoms if set(s["text_flags"]) - {"duplicate_text_in_card"})
    _mark_duplicate_texts(representative + randoms)
    if flagged:
        notes.append(f"{flagged} focal sentence(s) carry text flags")

    has_sentences = any(s["sentence_id"] is not None for s in representative + randoms)
    status = "missing" if not has_sentences else ("partial" if shortfall else "complete")
    return {
        "topic_id": topic_id,
        "n_assigned_sentences": n_assigned,
        "n_books": n_books,
        "representations": {rep: reps.get(rep, []) for rep in REPRESENTATIONS},
        "representative_sentences": representative,
        "random_sentences": randoms,
        "evidence_status": status,
        "evidence_notes": notes,
    }


def _provenance(topic_id: int, sel: dict[str, Any] | None, seed: int, salt: str) -> dict[str, Any]:
    if not sel:
        return {"topic_id": topic_id, "seed": seed, "n_eligible_books": 0, "sampled_books": [], "focal_sentence_ids": []}
    sid = lambda k: make_sentence_id(anon_book_id(k[0], salt), k[1], k[2])  # noqa: E731
    return {
        "topic_id": topic_id,
        "seed": seed,
        "n_eligible_books": sel["n_eligible_books"],
        "sampled_books": [{"book_id": anon_book_id(w, salt), "n_allocated": k} for w, k in sel["allocation"]],
        "random_sentence_ids": [sid(k) for k in sel["random_keys"]],
        "representative_links": [
            {
                "source": r["source"],
                "doc_rank": r.get("doc_rank"),
                "sentence_id": sid(r["key"]) if r["key"] is not None else None,
                "n_text_matches": r.get("n_text_matches"),
            }
            for r in sel["representatives"]
        ],
    }


def build_cards(cfg: dict[str, Any], topic_subset: list[int] | None = None, out_dir: Path | None = None) -> dict[str, Any]:
    audit_path = output_dir(cfg, "audit") / "topic_universe_audit.json"
    index_path = output_dir(cfg, "audit") / "topic_book_index.parquet"
    if not audit_path.exists() or not index_path.exists():
        raise FileNotFoundError("Run the audit first: bash lean_topic_review/run.sh audit")
    audit = read_json(audit_path)
    universe: list[int] = audit["authoritative_topic_ids"]
    topic_ids = universe
    subset = topic_subset or cfg["cards"].get("topic_ids")
    if subset:
        unknown = sorted(set(subset) - set(universe))
        if unknown:
            raise ValueError(f"Topics not in the authoritative universe: {unknown}")
        topic_ids = sorted(set(subset))
    out_dir = out_dir or output_dir(cfg, "cards_subset" if subset else "cards")
    out_dir.mkdir(parents=True, exist_ok=True)

    seed = int(cfg["seed"])
    salt = book_salt(cfg)
    card_cfg = cfg["cards"]
    model_dir = resolve(cfg["model"]["inference_model_dir"])
    files = sentence_topic_files(cfg)
    reps, rep_meta = load_representations(model_dir, card_cfg["main_keywords"], card_cfg["aspect_keywords"])
    rep_docs = load_representative_docs(model_dir)

    con = duckdb_connect(cfg)
    index = load_index(con, index_path)
    assigned_topics = [t for t in topic_ids if index.get(t)] + [t for t in topic_ids if not index.get(t) and rep_docs.get(t)]
    selections = sample_topics(con, files, sorted(set(assigned_topics)), index, rep_docs, card_cfg, seed)

    csv_texts = None
    csv_glob = cfg["inputs"].get("corpus_csv_glob")
    if csv_glob:
        keys = sorted({k for s in selections.values() for k in s["random_keys"]}, key=lambda k: (str(k[0]), k[1], k[2]))
        log(f"Cross-checking {len(keys)} focal sentences against the original CSVs ...")
        csv_texts = fetch_csv_texts(con, str(resolve(csv_glob)), keys)

    counts = {
        t: {"n_assigned_sentences": sum(r["n"] for r in index.get(t, [])), "n_books": len(index.get(t, []))}
        for t in topic_ids
    }
    schema = json.loads(CARD_SCHEMA.read_text())
    cards, provenance = [], []
    for t in topic_ids:
        card = assemble_card(t, counts[t], reps.get(t, {}), selections.get(t), card_cfg, salt, csv_texts)
        jsonschema.validate(card, schema)
        cards.append(card)
        provenance.append(_provenance(t, selections.get(t), seed, salt))

    cards_path = out_dir / "topic_cards.jsonl"
    write_jsonl(cards_path, cards)
    write_jsonl(out_dir / "sampling_provenance.jsonl", provenance)

    book_map_path = output_dir(cfg, "private") / "book_id_map.json"
    book_map = read_json(book_map_path) if book_map_path.exists() else {}
    for sel in selections.values():
        for w, _ in sel["allocation"]:
            book_map[anon_book_id(w, salt)] = w
        for r in sel["representatives"]:
            if r["key"] is not None:
                book_map[anon_book_id(r["key"][0], salt)] = r["key"][0]
    write_json(book_map_path, dict(sorted(book_map.items())))

    status_counts = {s: sum(1 for c in cards if c["evidence_status"] == s) for s in ("complete", "partial", "missing")}
    manifest = {
        "stage": "cards",
        "created_at": utc_now(),
        "run_name": cfg["run_name"],
        "model_identifier": cfg["model"]["identifier"],
        "seed": seed,
        "book_id_salt_source": "env LTR_BOOK_ID_SALT" if salt != cfg.get("book_id_salt") else "config",
        "card_parameters": card_cfg,
        "config": file_fingerprint(cfg["_config_path"]),
        "audit": {"path": str(audit_path), "sha256": sha256_file(audit_path)},
        "assignment_files": audit["assignments"]["files"],
        "representation_sources": rep_meta["sources"],
        "model_files": audit["inputs"]["model_files"],
        "corpus_csv_crosscheck": bool(csv_glob),
        "software": software_versions(),
        "n_topics_in_universe": len(universe),
        "n_cards": len(cards),
        "evidence_status_counts": status_counts,
        "n_random_sentences": sum(len(c["random_sentences"]) for c in cards),
        "n_representative_sentences": sum(len(c["representative_sentences"]) for c in cards),
        "topic_cards_sha256": sha256_file(cards_path),
    }
    write_json(out_dir / "run_manifest.json", manifest)
    return manifest


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None)
    parser.add_argument("--topics", default=None, help="comma-separated topic IDs for a test run")
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    subset = [int(x) for x in args.topics.split(",")] if args.topics else None
    manifest = build_cards(cfg, subset, Path(args.out_dir) if args.out_dir else None)
    log(f"Cards: {manifest['n_cards']} of {manifest['n_topics_in_universe']} topics; status {manifest['evidence_status_counts']}")
    log(f"Random sentences: {manifest['n_random_sentences']}; representative: {manifest['n_representative_sentences']}")


if __name__ == "__main__":
    main()
