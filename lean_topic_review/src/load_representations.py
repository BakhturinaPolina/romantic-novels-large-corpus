"""Read the original BERTopic topic representations and representative docs.

Primary source: ``<model_dir>/model_compare/topics.json`` (BERTopic save format):
``topic_representations`` holds Main c-TF-IDF (word, score) pairs and
``topic_aspects`` holds KeyBERT / POS / MMR (word, score) pairs.
Fallbacks: ``top_words.csv`` for Main (with scores) and ``topic_info.csv`` for the
aspects (words only, weight null). Words are copied verbatim; padding entries
with an empty word are dropped; nothing is cleaned, re-ranked or backfilled.
"""

from __future__ import annotations

import ast
import csv
import json
from pathlib import Path
from typing import Any

from .common import REPRESENTATIONS

ASPECT_KEYS = {"keybert": "KeyBERT", "pos": "POS", "mmr": "MMR"}
TOPIC_INFO_COLUMNS = {"main": "Representation", "keybert": "KeyBERT", "pos": "POS", "mmr": "MMR"}

csv.field_size_limit(1 << 30)


def _clean_pairs(pairs: list[Any] | None, limit: int) -> list[dict[str, Any]]:
    out = []
    for pair in pairs or []:
        if isinstance(pair, (list, tuple)) and pair:
            word = pair[0]
            weight = float(pair[1]) if len(pair) > 1 and pair[1] is not None else None
        else:
            word, weight = pair, None
        if word is None or not str(word).strip():
            continue
        out.append({"word": str(word), "weight": weight})
        if len(out) >= limit:
            break
    return out


def _from_topics_json(path: Path, main_n: int, aspect_n: int) -> tuple[dict[int, dict[str, list]], dict[str, str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    main = data.get("topic_representations") or {}
    aspects = data.get("topic_aspects") or {}
    topic_ids = sorted(int(t) for t in main if int(t) >= 0)
    reps: dict[int, dict[str, list]] = {}
    for tid in topic_ids:
        entry = {"main": _clean_pairs(main.get(str(tid)), main_n)}
        for rep, key in ASPECT_KEYS.items():
            entry[rep] = _clean_pairs((aspects.get(key) or {}).get(str(tid)), aspect_n)
        reps[tid] = entry
    sources = {"main": f"{path}#topic_representations"}
    for rep, key in ASPECT_KEYS.items():
        sources[rep] = f"{path}#topic_aspects.{key}" if key in aspects else "absent"
    return reps, sources


def _read_topic_info(path: Path) -> dict[int, dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return {int(row["Topic"]): row for row in csv.DictReader(fh) if int(row["Topic"]) >= 0}


def _from_csv_fallback(model_dir: Path, main_n: int, aspect_n: int) -> tuple[dict[int, dict[str, list]], dict[str, str]]:
    info_path = model_dir / "topic_info.csv"
    top_words = model_dir / "top_words.csv"
    info = _read_topic_info(info_path) if info_path.exists() else {}
    main_pairs: dict[int, list] = {}
    if top_words.exists():
        with top_words.open(newline="", encoding="utf-8") as fh:
            rows = sorted(csv.DictReader(fh), key=lambda r: (int(r["topic"]), int(r["rank"])))
        for row in rows:
            tid = int(row["topic"])
            if tid >= 0:
                main_pairs.setdefault(tid, []).append([row["word"], float(row["ctfidf_score"])])
    topic_ids = sorted(set(info) | set(main_pairs))
    reps: dict[int, dict[str, list]] = {}
    for tid in topic_ids:
        entry: dict[str, list] = {}
        if tid in main_pairs:
            entry["main"] = _clean_pairs(main_pairs[tid], main_n)
        else:
            entry["main"] = _clean_pairs(_literal_list(info.get(tid, {}).get("Representation")), main_n)
        for rep in ("keybert", "pos", "mmr"):
            entry[rep] = _clean_pairs(_literal_list(info.get(tid, {}).get(TOPIC_INFO_COLUMNS[rep])), aspect_n)
        reps[tid] = entry
    sources = {
        "main": str(top_words) if main_pairs else f"{info_path}#Representation (no weights)",
        **{rep: f"{info_path}#{TOPIC_INFO_COLUMNS[rep]} (no weights)" for rep in ("keybert", "pos", "mmr")},
    }
    return reps, sources


def _literal_list(value: str | None) -> list:
    if not value:
        return []
    try:
        parsed = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return []
    return list(parsed) if isinstance(parsed, (list, tuple)) else []


def load_representations(model_dir: str | Path, main_n: int = 15, aspect_n: int = 15) -> tuple[dict[int, dict[str, list]], dict[str, Any]]:
    """Return ({topic_id: {main, keybert, pos, mmr: [{word, weight}]}}, provenance)."""
    model_dir = Path(model_dir)
    topics_json = model_dir / "model_compare" / "topics.json"
    if topics_json.exists():
        reps, sources = _from_topics_json(topics_json, main_n, aspect_n)
    elif (model_dir / "topic_info.csv").exists() or (model_dir / "top_words.csv").exists():
        reps, sources = _from_csv_fallback(model_dir, main_n, aspect_n)
    else:
        raise FileNotFoundError(f"No topic representations found under {model_dir}")
    for entry in reps.values():
        for rep in REPRESENTATIONS:
            entry.setdefault(rep, [])
    return reps, {"sources": sources, "n_topics": len(reps)}


def load_representative_docs(model_dir: str | Path) -> dict[int, list[tuple[int, str]]]:
    """Return {topic_id: [(doc_rank, text)]} from BERTopic's representative_docs.csv (outlier excluded)."""
    path = Path(model_dir) / "representative_docs.csv"
    docs: dict[int, list[tuple[int, str]]] = {}
    if path.exists():
        with path.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                tid = int(row["topic"])
                if tid >= 0 and row["sentence"] is not None:
                    docs.setdefault(tid, []).append((int(row["doc_rank"]), row["sentence"]))
    else:
        info_path = Path(model_dir) / "topic_info.csv"
        if info_path.exists():
            for tid, row in _read_topic_info(info_path).items():
                texts = [str(t) for t in _literal_list(row.get("Representative_Docs"))]
                if texts:
                    docs[tid] = list(enumerate(texts, start=1))
    return {tid: sorted(items) for tid, items in docs.items()}
