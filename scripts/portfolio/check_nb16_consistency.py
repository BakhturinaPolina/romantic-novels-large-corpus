#!/usr/bin/env python3
"""Read-only pre/postflight check for Stage 11 NB16 (run from repository root).

Requires pandas + a parquet engine. Exits nonzero on inconsistencies. Does not
rerun regressions, modify files, or establish that a historical run is valid.
"""
import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "results/stage11_refined_construct_analysis/v4_l12_granular_final_call49"
COVERAGE = BASE / "constructs/construct_coverage.json"
FRAME = BASE / "book_features/book_refined_analysis_frame.parquet"
NB13 = BASE / "notebook_analysis/13_final_statistical_tests/tables/final_all_effects.parquet"
NB16 = BASE / "notebook_analysis/16_refined_goodreads_quality_reach/tables"
EXPECTED_BOOKS = 15999
EXPECTED_AUTHORS = 8263
EXPECTED_TIERS = {"low_rate": 5389, "mid_rate": 5524, "high_rate": 5086}


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def gate(coverage, feature):
    for key in ("ratios", "composites", "atoms"):
        if feature in coverage.get(key, {}):
            return coverage[key][feature].get("gate", "unknown")
    if feature in ("RARC", "DELTA_rising", "DELTA_falling"):
        atoms = coverage.get("atoms", {})
        n = min(atoms.get("RAX_arc_rising", {}).get("n_topics", 0),
                atoms.get("RAX_arc_falling", {}).get("n_topics", 0))
        return "unmeasurable" if n <= 0 else "thin" if n <= 2 else "viable"
    return "unknown"


def indexed(frame, label):
    if frame["feature"].duplicated().any():
        raise ValueError(f"{label}: duplicate feature IDs")
    return frame.set_index("feature")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("pre", "post"), default="post")
    args = parser.parse_args()
    errors = []
    paths = [COVERAGE, FRAME, NB13,
             ROOT / "configs/stage11/refined_constructs.yaml",
             ROOT / "configs/stage11/exploratory_security_care_appearance.yaml",
             ROOT / "configs/stage11/exploratory_emotion_embodiment_social_world.yaml",
             ROOT / "src/stage11_refined_construct_analysis/analysis/notebook_helpers.py",
             ROOT / "src/stage11_refined_construct_analysis/analysis/presentation.py",
             ROOT / "notebooks/08_refined_construct_analysis/16_refined_goodreads_quality_reach.ipynb"]
    if args.phase == "post":
        paths += [NB16 / f"{stem}.parquet" for stem in
                  ("refined_feature_registry", "refined_two_channel_betas_wide",
                   "channel_pattern_counts", "refined_rating_vs_reach_deltas")]
    for path in paths:
        if not path.is_file():
            errors.append(f"Missing file: {path.relative_to(ROOT)}")
        else:
            print(f"{digest(path)}  {path.relative_to(ROOT)}")
    if errors:
        print("\n".join(errors))
        return 1
    coverage = json.loads(COVERAGE.read_text(encoding="utf-8"))
    effects = indexed(pd.read_parquet(NB13), "NB13")
    frame = pd.read_parquet(FRAME)
    if "analysable" in frame:
        frame = frame.loc[frame["analysable"].fillna(True)]
    if len(frame) != EXPECTED_BOOKS:
        errors.append(f"Book count: {len(frame)} != {EXPECTED_BOOKS}")
    if "author_id" not in frame or frame["author_id"].nunique() != EXPECTED_AUTHORS:
        errors.append("Author count or author_id column inconsistent")
    if "rating_class" not in frame or frame["rating_class"].value_counts().to_dict() != EXPECTED_TIERS:
        errors.append("Rating tier counts inconsistent")
    for col in ("rating_shrunk", "avg_rating", "log_n_ratings", "reliability",
                "log_pages", "n_sentences", "publication_year", "genre_group"):
        if col not in frame:
            errors.append(f"Missing required frame column {col}")
    if len(effects) != 21:
        errors.append(f"Expected 21 NB13 primary/component rows, got {len(effects)}")
    for feature, row in effects.iterrows():
        expected = row["measurement_gate"]
        actual = gate(coverage, feature)
        if expected != actual:
            errors.append(f"{feature}: NB13={expected}, coverage={actual}")
        if expected in ("viable", "thin"):
            if feature not in frame:
                errors.append(f"{feature}: measurable but absent from frame")
            elif frame[feature].notna().sum() < 10 or not (frame[feature].std(ddof=0) > 0):
                errors.append(f"{feature}: measurable but insufficient/nonvarying values")
    if args.phase == "post":
        registry = indexed(pd.read_parquet(NB16 / "refined_feature_registry.parquet"), "NB16 registry")
        fitted = indexed(pd.read_parquet(NB16 / "refined_two_channel_betas_wide.parquet"), "NB16 betas")
        counts = pd.read_parquet(NB16 / "channel_pattern_counts.parquet")
        deltas = indexed(pd.read_parquet(NB16 / "refined_rating_vs_reach_deltas.parquet"), "NB16 deltas")
        for feature, row in effects.iterrows():
            if feature not in registry.index:
                errors.append(f"{feature}: missing from NB16 registry")
                continue
            expected = row["measurement_gate"]
            actual = registry.loc[feature, "measurement_gate"]
            if actual != expected:
                errors.append(f"{feature}: NB13={expected}, NB16={actual}")
            if expected in ("viable", "thin") and feature not in fitted.index:
                errors.append(f"{feature}: measurable but not fitted")
            if expected == "unmeasurable" and feature in fitted.index:
                errors.append(f"{feature}: unmeasurable but fitted")
            if feature in deltas.index and pd.notna(row["cliffs_delta"]):
                delta = deltas.loc[feature, "delta_rating"]
                if pd.isna(delta) or abs(float(delta) - float(row["cliffs_delta"])) > 1e-4:
                    errors.append(f"{feature}: NB13 and NB16 rating-tier delta mismatch")
        if not fitted.index.isin(registry.index).all():
            errors.append("Fitted feature missing from registry")
        if "channel_pattern" not in fitted:
            errors.append("Missing channel_pattern in fitted betas")
        else:
            actual = fitted["channel_pattern"].value_counts().to_dict()
            reported = counts.set_index("pattern")["n"].to_dict()
            if actual != reported:
                errors.append(f"Pattern counts mismatch: fitted={actual}, reported={reported}")
        print(f"Fitted features: {len(fitted)}; NB16 registry: {len(registry)}")
    for message in errors:
        print("FAIL:", message)
    print("PASS: checked invariants" if not errors else f"BLOCK: {len(errors)} issue(s)")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
