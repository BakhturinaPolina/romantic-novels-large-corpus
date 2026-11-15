"""Structural guarantees that earlier labels, taxonomies, hypotheses and ratings cannot leak in."""

import ast
import json
import re
from pathlib import Path

import pytest
import yaml

from lean_topic_review.src.common import REPO_ROOT, check_input_paths

SRC = Path(__file__).resolve().parents[1] / "src"
# discover_topics.py may read audit_only history for the audit; common.py holds the forbidden list itself.
AUDIT_EXEMPT = {"discover_topics.py", "common.py", "__init__.py"}
EVIDENCE_MODULES = sorted(p for p in SRC.glob("*.py") if p.name not in AUDIT_EXEMPT)
FORBIDDEN_LITERAL = re.compile(
    r"stage0?6_name|stage0?7_|stage0?8|stage0?9|stage1[01]|topic_lookup|taxonomy|radway|goodreads|\brating|"
    r"audit_only|exclusion_reason|historical_exclusions|use_in_macro_axes|exclude_from_axes|scene_summary",
    re.IGNORECASE,
)


def test_evidence_modules_exist():
    names = {p.name for p in EVIDENCE_MODULES}
    assert {"build_cards.py", "sample_sentences.py", "load_representations.py"} <= names


@pytest.mark.parametrize("path", EVIDENCE_MODULES, ids=lambda p: p.name)
def test_no_imports_of_earlier_stages(path):
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for name in names:
            assert not name.startswith("src."), f"{path.name} imports {name}"
            assert "bertopic" not in name.lower()


@pytest.mark.parametrize("path", EVIDENCE_MODULES, ids=lambda p: p.name)
def test_no_forbidden_string_literals(path):
    tree = ast.parse(path.read_text())
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))
        and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            assert not FORBIDDEN_LITERAL.search(node.value), f"{path.name}: {node.value!r}"


@pytest.mark.parametrize(
    "key,value",
    [
        ("inference_model_dir", "results/stage08_llm_labeling/placeholder_v4_call49"),
        ("inference_model_dir", "results/stage06_name_cleaning/placeholder_v4_call49"),
        ("sentence_topics_glob", "results/stage10_correlation_analysis/x/topic_lookup.parquet"),
        ("sentence_topics_glob", "results/stage11_refined_construct_analysis/x/*.parquet"),
        ("corpus_csv_glob", "data/goodreads.csv"),
    ],
)
def test_config_rejects_forbidden_inputs(key, value):
    cfg = yaml.safe_load((REPO_ROOT / "lean_topic_review/configs/topic_review.yaml").read_text())
    section = "model" if key == "inference_model_dir" else "inputs"
    cfg[section][key] = value
    with pytest.raises(ValueError):
        check_input_paths(cfg)


def test_default_config_is_accepted():
    cfg = yaml.safe_load((REPO_ROOT / "lean_topic_review/configs/topic_review.yaml").read_text())
    check_input_paths(cfg)


def test_cards_contain_no_planted_old_labels_or_codes(cfg, cards):
    text = json.dumps(cards).lower()
    assert "oldlabel" not in text
    for forbidden in ("taxonomy", "radway", "rating", "exclude_from_axes", "inspection"):
        assert forbidden not in text
    schema = json.loads((SRC.parent / "schemas" / "topic_card.schema.json").read_text())
    for card in cards:
        assert set(card) == set(schema["properties"])


def test_real_cards_contain_no_stage08_labels(real_cfg):
    """Opt-in: pytest --real-data-config lean_topic_review/configs/topic_review.yaml"""
    lookup = REPO_ROOT / "results/stage10_correlation_analysis/v4_l12_granular_final_call49/taxonomy_radway_eda/topic_lookup.json"
    if not lookup.exists():
        pytest.skip("tracked label file not available")
    labels = {r["label"].strip().lower() for r in json.loads(lookup.read_text()) if r.get("label")}
    cards_path = Path(real_cfg["outputs"]["root"])
    cards_path = (cards_path if cards_path.is_absolute() else REPO_ROOT / cards_path) / "cards" / "topic_cards.jsonl"
    if not cards_path.exists():
        pytest.skip("real cards not built yet")
    for line in cards_path.read_text(encoding="utf-8").splitlines():
        card = json.loads(line)
        keyword_text = " ".join(k["word"] for rep in card["representations"].values() for k in rep).lower()
        meta_text = json.dumps({k: v for k, v in card.items() if k in ("evidence_notes",)}).lower()
        for label in labels:
            assert label not in keyword_text and label not in meta_text, (card["topic_id"], label)
