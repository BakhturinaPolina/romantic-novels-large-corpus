#!/usr/bin/env python3
"""Rebuild aggregate model-selection trial tables for the portfolio report.

Reads Stage 03 trials_partial.csv for three embedding families (no absolute paths
written). Outputs:
  results/portfolio/model_selection_trials.csv
  results/portfolio/model_selection_trials.json

Does not regenerate docs/index.html; that standalone report is maintained as a
curated HTML artifact. Re-run this script when trial tables change, then refresh
the embedded `#pareto-data` JSON in the report if needed.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_CSV = ROOT / "results" / "portfolio" / "model_selection_trials.csv"
OUT_JSON = ROOT / "results" / "portfolio" / "model_selection_trials.json"

FAMILY = {
    "sentence-transformers/all-MiniLM-L12-v2": "MiniLM-L12",
    "sentence-transformers/paraphrase-MiniLM-L6-v2": "MiniLM-L6",
    "sentence-transformers/paraphrase-mpnet-base-v2": "MPNet",
}
TRIAL_PATHS = [
    ROOT
    / "results/experiments/v4_l12_granular_phase1/opt_1_sentence-transformers__all-MiniLM-L12-v2/trials_partial.csv",
    ROOT
    / "results/experiments/v4_l6_granular_phase1/opt_1_sentence-transformers__paraphrase-MiniLM-L6-v2/trials_partial.csv",
    ROOT
    / "results/experiments/v4_mpnet_granular_phase1/opt_1_sentence-transformers__paraphrase-mpnet-base-v2/trials_partial.csv",
]


def load_trials() -> list[dict]:
    rows: list[dict] = []
    for path in TRIAL_PATHS:
        if not path.exists():
            raise FileNotFoundError(path)
        for r in csv.DictReader(path.open()):
            emb = r["embedding_model"]
            n_topics = int(float(r["n_topics"]))
            coherence = float(r["coherence_c_v"])
            diversity = float(r["topic_diversity"])
            outlier = float(r["outlier_rate"]) if r.get("outlier_rate") else None
            n_std = float(r["n_topics_std"]) if r.get("n_topics_std") else None
            stab = str(r.get("topic_stability_pass", "")).lower() in ("true", "1", "yes")
            n_ok = n_topics >= 100
            gated = n_ok and stab
            rows.append(
                {
                    "family": FAMILY[emb],
                    "embedding_model": emb,
                    "bo_call": int(r["bo_call"]),
                    "coherence": round(coherence, 6),
                    "diversity": round(diversity, 6),
                    "n_topics": n_topics,
                    "outlier_rate": None if outlier is None else round(outlier, 6),
                    "n_topics_std": None if n_std is None else round(n_std, 4),
                    "stability_pass": stab,
                    "n_topics_ok": n_ok,
                    "gated": gated,
                    "is_selected": FAMILY[emb] == "MiniLM-L12" and int(r["bo_call"]) == 49,
                    "top_n_words": int(float(r["bertopic__top_n_words"])),
                    "hdbscan_min_cluster_size": int(float(r["hdbscan__min_cluster_size"])),
                    "hdbscan_min_samples": int(float(r["hdbscan__min_samples"])),
                    "hdbscan_method": r["hdbscan__cluster_selection_method"],
                    "umap_min_dist": round(float(r["umap__min_dist"]), 6),
                    "umap_n_components": int(float(r["umap__n_components"])),
                    "umap_n_neighbors": int(float(r["umap__n_neighbors"])),
                    "vectorizer_min_df": int(float(r["vectorizer__min_df"])),
                }
            )

    def dominated(a: dict, b: dict) -> bool:
        return (
            b["coherence"] >= a["coherence"]
            and b["diversity"] >= a["diversity"]
            and (b["coherence"] > a["coherence"] or b["diversity"] > a["diversity"])
        )

    for i, a in enumerate(rows):
        a["pareto_raw"] = not any(dominated(a, b) for j, b in enumerate(rows) if j != i)
    gated_rows = [r for r in rows if r["gated"]]
    for i, a in enumerate(gated_rows):
        a["pareto_gated"] = not any(
            dominated(a, b) for j, b in enumerate(gated_rows) if j != i
        )
    for r in rows:
        if not r["gated"]:
            r["pareto_gated"] = False
    return rows


def main() -> None:
    rows = load_trials()
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0].keys())
    with OUT_CSV.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    compact = [
        {
            "f": r["family"],
            "c": r["bo_call"],
            "x": r["coherence"],
            "y": r["diversity"],
            "n": r["n_topics"],
            "o": r["outlier_rate"],
            "g": r["gated"],
            "pr": r["pareto_raw"],
            "pg": r["pareto_gated"],
            "s": r["is_selected"],
        }
        for r in rows
    ]
    OUT_JSON.write_text(json.dumps(compact, separators=(",", ":")))
    sel = next(r for r in rows if r["is_selected"])
    print(
        f"wrote {len(rows)} trials → {OUT_CSV.relative_to(ROOT)} ; "
        f"selected call 49 gated_pareto={sel['pareto_gated']} "
        f"coherence={sel['coherence']} diversity={sel['diversity']}"
    )


if __name__ == "__main__":
    main()
