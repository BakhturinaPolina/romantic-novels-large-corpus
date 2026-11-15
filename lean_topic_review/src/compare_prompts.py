"""Compare pilot runs (prompt x model) on the same topics.

Reads every run directory under experiments/<pilot.name>/ and writes there:
  comparison.csv          one row per topic x run
  comparison_metrics.csv  one row per run
  comparison.md           metrics, pairwise category agreement and a per-topic grid

Optional --human-edits (exported from the blind review HTML) adds agreement
with the researcher's own category and status judgments.
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from itertools import combinations
from pathlib import Path
from typing import Any

from .common import experiments_dir, load_config, log, read_json, read_jsonl

SOFT_VAGUE_WORDS = {"moments", "moment", "dynamics", "interaction", "interactions", "feelings", "emotional",
                    "various", "aspects", "themes", "experiences", "situations", "meaningful", "complex"}


def load_runs(pilot_dir: Path) -> list[dict[str, Any]]:
    runs = []
    for run_dir in sorted(p for p in pilot_dir.iterdir() if p.is_dir() and (p / "run_manifest.json").exists()):
        manifest = read_json(run_dir / "run_manifest.json")
        ok = {int(r["topic_id"]): r for r in read_jsonl(run_dir / "classifications_raw.jsonl") if r.get("status") == "ok"}
        failed = {int(r["topic_id"]): r for r in read_jsonl(run_dir / "errors.jsonl") if int(r["topic_id"]) not in ok}
        runs.append({"run_key": manifest["run_key"], "model": manifest["model_id"], "prompt": manifest["prompt_id"],
                     "manifest": manifest, "ok": ok, "failed": failed})
    return runs


def _agree(a: dict[int, str], b: dict[int, str]) -> tuple[float | None, int]:
    common = sorted(set(a) & set(b))
    if not common:
        return None, 0
    return sum(a[t] == b[t] for t in common) / len(common), len(common)


def compare(runs: list[dict[str, Any]], topic_ids: list[int], human: dict[int, dict[str, Any]] | None = None):
    human = human or {}
    cats = {r["run_key"]: {t: rec["output"]["primary_content_category"] for t, rec in r["ok"].items()} for r in runs}
    majority = {}
    for t in topic_ids:
        votes = Counter(c[t] for c in cats.values() if t in c)
        if votes:
            majority[t] = votes.most_common(1)[0][0]

    rows, metrics = [], []
    for r in runs:
        outs = {t: rec["output"] for t, rec in r["ok"].items()}
        for t in topic_ids:
            o = outs.get(t)
            rows.append({
                "topic_id": t, "run_key": r["run_key"], "model": r["model"], "prompt": r["prompt"],
                "valid": o is not None,
                "attempts": len(r["ok"][t]["attempts"]) if o else len((r["failed"].get(t) or {}).get("attempts", [])),
                "label": o["short_content_label"] if o else "",
                "category": o["primary_content_category"] if o else "",
                "status": o["classification_status"] if o else ("failed" if t in r["failed"] else "missing"),
                "summary": o["brief_evidence_summary"] if o else "; ".join((r["failed"].get(t) or {}).get("errors", [])),
                "supporting_ids": len(o["supporting_sentence_ids"]) if o else 0,
            })
        n = len(topic_ids)
        valid = [t for t in topic_ids if t in outs]
        human_cat = {t: h["human_category"] for t, h in human.items() if h.get("human_category") and t in outs}
        human_stat = {t: h["human_status"] for t, h in human.items() if h.get("human_status") and t in outs}
        metrics.append({
            "run_key": r["run_key"], "model": r["model"], "prompt": r["prompt"],
            "n_topics": n,
            "validity_rate": round(len(valid) / n, 3) if n else None,
            "first_attempt_valid_rate": round(sum(len(r["ok"][t]["attempts"]) == 1 for t in valid) / n, 3) if n else None,
            "mixed_or_unclear_rate": round(sum(outs[t]["classification_status"] != "clear" for t in valid) / len(valid), 3) if valid else None,
            "soft_vague_label_hits": sum(bool(set(outs[t]["short_content_label"].lower().split()) & SOFT_VAGUE_WORDS) for t in valid),
            "mean_supporting_ids": round(sum(len(outs[t]["supporting_sentence_ids"]) for t in valid) / len(valid), 2) if valid else None,
            "agreement_with_majority_category": round(sum(outs[t]["primary_content_category"] == majority.get(t) for t in valid) / len(valid), 3) if valid else None,
            "agreement_with_human_category": round(sum(outs[t]["primary_content_category"] == c for t, c in human_cat.items()) / len(human_cat), 3) if human_cat else None,
            "agreement_with_human_status": round(sum(outs[t]["classification_status"] == s for t, s in human_stat.items()) / len(human_stat), 3) if human_stat else None,
            "n_human_judgments": len(human_cat),
        })

    pairwise = []
    for a, b in combinations(runs, 2):
        rate, n = _agree(cats[a["run_key"]], cats[b["run_key"]])
        same = "same model" if a["model"] == b["model"] else ("same prompt" if a["prompt"] == b["prompt"] else "different")
        pairwise.append({"run_a": a["run_key"], "run_b": b["run_key"], "relation": same, "category_agreement": rate, "n_common": n})
    return rows, metrics, pairwise


def write_outputs(pilot_dir: Path, rows, metrics, pairwise, topic_ids: list[int]) -> None:
    for name, data in (("comparison.csv", rows), ("comparison_metrics.csv", metrics)):
        with (pilot_dir / name).open("w", newline="", encoding="utf-8") as fh:
            if data:
                w = csv.DictWriter(fh, fieldnames=list(data[0]))
                w.writeheader()
                w.writerows(data)
    lines = ["# Pilot comparison", "", "LLM outputs only; not human-validated.", "", "## Per run", ""]
    if metrics:
        cols = list(metrics[0])
        lines += ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        lines += ["| " + " | ".join("" if m[c] is None else str(m[c]) for c in cols) + " |" for m in metrics]
    lines += ["", "## Pairwise category agreement", "", "| run A | run B | relation | agreement | n |", "|---|---|---|---|---|"]
    lines += [f"| {p['run_a']} | {p['run_b']} | {p['relation']} | {'' if p['category_agreement'] is None else round(p['category_agreement'], 3)} | {p['n_common']} |"
              for p in pairwise]
    lines += ["", "## Per topic", ""]
    for t in topic_ids:
        lines += [f"### Topic {t}", "", "| run | status | category | label | summary |", "|---|---|---|---|---|"]
        for r in (r for r in rows if r["topic_id"] == t):
            summary = r["summary"].replace("|", "/").replace("\n", " ")
            lines.append(f"| {r['prompt']} / {r['model']} | {r['status']} | {r['category']} | {r['label']} | {summary} |")
        lines.append("")
    (pilot_dir / "comparison.md").write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None)
    parser.add_argument("--pilot-dir", default=None, help="default: experiments/<pilot.name>")
    parser.add_argument("--human-edits", default=None, help="human_review_edits*.jsonl from the blind review page")
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    pilot_dir = Path(args.pilot_dir) if args.pilot_dir else experiments_dir(cfg, cfg["pilot"]["name"])
    runs = load_runs(pilot_dir)
    if not runs:
        raise SystemExit(f"No completed runs under {pilot_dir}; run: bash lean_topic_review/run.sh pilot")
    human = {}
    if args.human_edits:
        for rec in read_jsonl(Path(args.human_edits)):
            if not human.get(rec["topic_id"]) or rec.get("timestamp", "") >= human[rec["topic_id"]].get("timestamp", ""):
                human[rec["topic_id"]] = rec
    topic_ids = sorted({t for r in runs for t in list(r["ok"]) + list(r["failed"])} | set(cfg["pilot"]["topic_ids"]))
    rows, metrics, pairwise = compare(runs, topic_ids, human)
    write_outputs(pilot_dir, rows, metrics, pairwise, topic_ids)
    for m in metrics:
        log(f"{m['run_key']}: valid {m['validity_rate']}, mixed/unclear {m['mixed_or_unclear_rate']}, "
            f"majority agreement {m['agreement_with_majority_category']}, human agreement {m['agreement_with_human_category']}")
    log(f"Wrote {pilot_dir / 'comparison.md'}")


if __name__ == "__main__":
    main()
