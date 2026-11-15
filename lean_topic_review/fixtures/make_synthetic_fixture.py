"""Generate a tiny synthetic stand-in for the call-49 model exports and assignments.

All sentences are invented. The layout mirrors the real inputs:
  model_dir/model_compare/topics.json   BERTopic safetensors-style topics file
  model_dir/representative_docs.csv     topic, doc_rank, sentence (normalized text)
  model_dir/top_words.csv, topic_info.csv
  full_corpus_infer/sentence_topics_{train,val,test}.parquet
  audit_only/...                        old-label lookup and quality files (must never reach cards)

Usage: python -m lean_topic_review.fixtures.make_synthetic_fixture OUT_DIR
"""

from __future__ import annotations

import csv
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

OLD_LABEL_MARKER = "OLDLABEL"

TOPIC_WORDS = {
    0: ["kettle", "tea", "cup", "steam", "pour"],
    1: ["rain", "window", "storm", "thunder", "wet"],
    2: ["horse", "saddle", "stable", "rode", "reins"],
    3: ["letter", "ink", "envelope", "wrote", "paper"],
    4: ["lantern", "path", "dark", "glow", "shadow"],
    5: ["violin", "bow", "string", "melody", "tune"],
    6: ["compass", "map", "north", "route", "bearing"],
}
N_TOPICS = len(TOPIC_WORDS)
BOOKS = list(range(1001, 1041))
N_CHAPTERS = 3
N_SENTENCES = 20
DUPLICATE_TEXT = "She poured the tea into the cup."


def _split(work_id: int) -> str:
    idx = BOOKS.index(work_id)
    return "train" if idx < 28 else ("val" if idx < 34 else "test")


def _assign_topic(rng: np.random.Generator, work_id: int, chapter: int, sent: int) -> int:
    if work_id in (1001, 1002) and chapter == 1 and sent in (2, 7, 12):
        return 5
    candidates = [0, 1, 3, -1]
    weights = [0.32, 0.18, 0.14, 0.20]
    if BOOKS.index(work_id) < 20:
        candidates.append(2)
        weights.append(0.10)
    if BOOKS.index(work_id) % 4 == 0:
        candidates.append(4)
        weights.append(0.10)
    weights = np.array(weights) / sum(weights)
    return int(rng.choice(candidates, p=weights))


def _sentence_text(topic: int, work_id: int, chapter: int, sent: int) -> str:
    if topic < 0:
        return f"Nothing much happened on page {sent} of chapter {chapter} in volume {work_id}."
    word = TOPIC_WORDS[topic][sent % 5]
    return f"In chapter {chapter} of volume {work_id}, she noticed the {word} again (line {sent})."


def build_rows() -> list[dict]:
    rng = np.random.default_rng(7)
    rows = []
    for work_id in BOOKS:
        for chapter in range(N_CHAPTERS):
            for sent in range(N_SENTENCES):
                if work_id == 1005 and chapter == 2 and sent == 10:
                    continue  # empty sentence dropped by inference
                topic = _assign_topic(rng, work_id, chapter, sent)
                text = _sentence_text(topic, work_id, chapter, sent)
                if (work_id, chapter, sent) in ((1010, 0, 0), (1011, 0, 0)):
                    topic, text = 0, DUPLICATE_TEXT
                if (work_id, chapter, sent) == (1003, 1, 5):
                    topic, text = 1, "nan"
                if (work_id, chapter, sent) == (1004, 0, 3):
                    topic, text = 0, "The CafÃ© kettle was cold."
                rows.append(
                    {
                        "work_id": work_id,
                        "chapter_index": chapter,
                        "sentence_index": sent,
                        "sentence": text,
                        "split": _split(work_id),
                        "topic": topic,
                    }
                )
    return rows


def write_parquets(rows: list[dict], out: Path) -> None:
    rng = np.random.default_rng(11)
    out.mkdir(parents=True, exist_ok=True)
    for split in ("train", "val", "test"):
        part = [r for r in rows if r["split"] == split]
        n = len(part)
        probs = rng.uniform(0.0, 0.3, size=(n, N_TOPICS + 1)).astype("float32")
        for i, r in enumerate(part):
            probs[i, r["topic"] + 1] = 0.6 + 0.3 * rng.random()
        cols = {
            "work_id": pa.array([r["work_id"] for r in part], pa.int64()),
            "chapter_index": pa.array([r["chapter_index"] for r in part], pa.int64()),
            "sentence_index": pa.array([r["sentence_index"] for r in part], pa.int64()),
            "sentence": pa.array([r["sentence"] for r in part], pa.string()),
            "split": pa.array([split] * n, pa.string()),
            "topic": pa.array([r["topic"] for r in part], pa.int32()),
            "max_topic_prob": pa.array(probs.max(axis=1), pa.float32()),
        }
        for j in range(N_TOPICS + 1):
            cols[f"prob_{j}"] = pa.array(probs[:, j], pa.float32())
        pq.write_table(pa.table(cols), out / f"sentence_topics_{split}.parquet", row_group_size=500)


def _main_words(topic: int) -> list[list]:
    words = TOPIC_WORDS[topic] + [f"{TOPIC_WORDS[topic][0]}filler{i}" for i in range(15)]
    return [[w, round(0.05 / (i + 1), 6)] for i, w in enumerate(words)]


def _aspect(topic: int, scale: float, empty: bool = False) -> list[list]:
    if empty:
        return [["", 1e-05]] * 10
    words = [w + suffix for w in TOPIC_WORDS[topic] for suffix in ("", "s")]
    return [[w, round(scale - 0.01 * i, 6)] for i, w in enumerate(words[:8])] + [["", 1e-05], ["", 1e-05]]


def write_model_dir(rows: list[dict], model_dir: Path) -> None:
    (model_dir / "model_compare").mkdir(parents=True, exist_ok=True)
    topic_reps = {"-1": [["the", 0.01], ["and", 0.009]]}
    aspects = {"KeyBERT": {"-1": []}, "POS": {"-1": []}, "MMR": {"-1": []}}
    for t in range(N_TOPICS):
        topic_reps[str(t)] = _main_words(t)
        aspects["KeyBERT"][str(t)] = _aspect(t, 0.8)
        aspects["POS"][str(t)] = _aspect(t, 0.07, empty=(t == 5))
        aspects["MMR"][str(t)] = _aspect(t, 0.06)
    sizes = {str(t): sum(1 for r in rows if r["topic"] == t and r["split"] == "train") for t in range(-1, N_TOPICS)}
    topics_json = {
        "topic_representations": topic_reps,
        "topics": [r["topic"] for r in rows if r["split"] == "train"],
        "topic_sizes": sizes,
        "topic_mapper": [],
        "topic_labels": {str(t): f"{t}_" + "_".join(TOPIC_WORDS.get(t, ["outlier"])[:3]) for t in range(-1, N_TOPICS)},
        "custom_labels": None,
        "_outliers": 1,
        "topic_aspects": aspects,
    }
    (model_dir / "model_compare" / "topics.json").write_text(json.dumps(topics_json, indent=2))
    (model_dir / "model_compare" / "topic_embeddings.safetensors").write_bytes(b"synthetic-embeddings")

    with (model_dir / "representative_docs.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["topic", "doc_rank", "sentence"])
        w.writerow([-1, 1, "nothing much happened."])
        for t in range(N_TOPICS):
            assigned = [r for r in rows if r["topic"] == t and r["split"] == "train" and r["sentence"] != DUPLICATE_TEXT]
            docs = [" ".join(r["sentence"].lower().split()) for r in assigned[:3]]
            if t == 0:
                docs = [DUPLICATE_TEXT.lower()] + docs[:2]
            if t == 4:
                docs = docs[:2] + ["this lantern sentence is not in the corpus."]
            if t == 6:
                docs = ["the compass pointed north."]
            for rank, doc in enumerate(docs, start=1):
                w.writerow([t, rank, doc])

    with (model_dir / "top_words.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["topic", "rank", "word", "ctfidf_score"])
        for t in range(-1, N_TOPICS):
            for rank, (word, score) in enumerate(topic_reps[str(t)], start=1):
                w.writerow([t, rank, word, score])

    with (model_dir / "topic_info.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Topic", "Count", "Name", "Representation", "KeyBERT", "POS", "MMR", "Representative_Docs"])
        for t in range(-1, N_TOPICS):
            def words(lst):
                return repr([x[0] for x in lst if x[0]][:10])
            w.writerow([
                t,
                sizes[str(t)],
                topics_json["topic_labels"][str(t)],
                words(topic_reps[str(t)]),
                words(aspects["KeyBERT"].get(str(t), [])),
                words(aspects["POS"].get(str(t), [])),
                words(aspects["MMR"].get(str(t), [])),
                "[]",
            ])


def write_audit_only(rows: list[dict], audit_dir: Path) -> None:
    audit_dir.mkdir(parents=True, exist_ok=True)
    lookup = [
        {"topic_id": t, "label": f"{OLD_LABEL_MARKER} Ceremony {t}", "taxonomy_main_id": "4.6", "radway_main_id": "R3"}
        for t in (0, 1, 2, 3)
    ]
    (audit_dir / "topic_lookup.json").write_text(json.dumps(lookup))
    with (audit_dir / "stage07_topic_quality_audit.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Topic", "hard_exclude_candidate", "soft_review_candidate", "inspection_label"])
        for t in range(N_TOPICS):
            w.writerow([t, t == 6, t in (4, 5), f"{OLD_LABEL_MARKER} inspection {t}"])
    with (audit_dir / "adjudication_results.jsonl").open("w") as fh:
        fh.write(json.dumps({"topic_id": 5, "llm_quality_decision": "exclude_noise", "reason": OLD_LABEL_MARKER}) + "\n")
        fh.write(json.dumps({"topic_id": 4, "llm_quality_decision": "manual_review", "reason": OLD_LABEL_MARKER}) + "\n")

    counts: dict[tuple[int, int], int] = {}
    totals: dict[int, int] = {}
    for r in rows:
        if r["topic"] < 0:
            continue
        counts[(r["work_id"], r["topic"])] = counts.get((r["work_id"], r["topic"]), 0) + 1
        totals[r["work_id"]] = totals.get(r["work_id"], 0) + 1
    keys = sorted(counts)
    pq.write_table(
        pa.table({
            "book_id": [k[0] for k in keys],
            "topic_id": [k[1] for k in keys],
            "n_sentences": [counts[k] for k in keys],
            "share": [counts[k] / totals[k[0]] for k in keys],
        }),
        audit_dir / "book_topic_counts.parquet",
    )


def make_fixture(root: Path) -> Path:
    root = Path(root)
    rows = build_rows()
    model_dir = root / "model" / "final_compare" / "call_49"
    comparison_dir = root / "comparison_model" / "final_compare" / "call_49"
    write_model_dir(rows, model_dir)
    if comparison_dir.exists():
        shutil.rmtree(comparison_dir)
    shutil.copytree(model_dir, comparison_dir)
    write_parquets(rows, root / "full_corpus_infer")
    write_audit_only(rows, root / "audit_only")

    package_root = Path(__file__).resolve().parents[1]
    cfg = yaml.safe_load((package_root / "configs" / "topic_review.yaml").read_text())
    cfg["run_name"] = "synthetic_fixture"
    cfg["model"]["identifier"] = "synthetic/call_49"
    cfg["model"]["inference_model_dir"] = str(model_dir)
    cfg["inputs"]["sentence_topics_glob"] = str(root / "full_corpus_infer" / "sentence_topics_*.parquet")
    cfg["inputs"]["expected_n_topics"] = N_TOPICS
    cfg["audit_only"] = {
        "comparison_model_dir": str(comparison_dir),
        "book_topic_counts": str(root / "audit_only" / "book_topic_counts.parquet"),
        "previously_labeled_ids": str(root / "audit_only" / "topic_lookup.json"),
        "stage07_quality_audit_csv": str(root / "audit_only" / "stage07_topic_quality_audit.csv"),
        "stage08a_adjudication_jsonl": str(root / "audit_only" / "adjudication_results.jsonl"),
    }
    cfg["duckdb"] = {"memory_limit": "1GB", "threads": 2}
    cfg["outputs"] = {"root": str(root / "outputs"), "experiments": str(root / "experiments")}
    cfg["pilot"]["topic_ids"] = [0, 2, 5]
    for key in ("categories", "schema", "prompts_dir"):
        cfg["classification"][key] = str(package_root.parent / cfg["classification"][key])
    cfg_path = root / "topic_review.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    return cfg_path


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m lean_topic_review.fixtures.make_synthetic_fixture OUT_DIR")
    print(make_fixture(Path(sys.argv[1])))
