import csv
import json
from pathlib import Path

import pytest
from helpers import MODEL_INFO, FakeClient, good

from lean_topic_review.src import build_review_html, compare_prompts, validate_outputs
from lean_topic_review.src import classify_topics as ct
from lean_topic_review.src.common import read_json, read_jsonl, write_jsonl


def _run(cfg, cards, prompt_id, model, base, responses):
    categories = ct.load_categories(cfg)
    schema = ct.load_schema(cfg, categories)
    prompt = ct.load_prompt(cfg, prompt_id, categories, schema)
    run_dir = base / ct.run_key_for(prompt, model)
    ct.run_classification(cfg, cards, prompt, model, run_dir, dry_run=False, client=FakeClient(responses),
                          model_info=MODEL_INFO, schema=schema, progress=lambda m: None)
    return run_dir


@pytest.fixture(scope="module")
def full_run(cfg, cards, tmp_path_factory):
    by_id = {c["topic_id"]: c for c in cards}
    responses = {t: [good(by_id[t])] for t in (0, 1, 2, 3)}
    responses[4] = [good(by_id[4], primary_content_category="mixed_or_unclear", classification_status="unclear")]
    bad = good(by_id[5], short_content_label="X")
    responses[5] = [bad, bad]
    return _run(cfg, cards, "minimal_evidence_first", "test/model", tmp_path_factory.mktemp("runs"), responses)


def test_validate_exports_one_row_per_topic_with_unresolved(cfg, full_run):
    report = validate_outputs.validate(cfg, full_run)
    assert report["errors"] == []
    assert report["n_classified"] == 5 and report["n_unresolved"] == 2
    assert report["unresolved_reasons"] == {"5": "failed", "6": "skipped_no_evidence"}
    assert report["n_mixed_or_unclear"] == 1
    final = list(read_jsonl(Path(cfg["outputs"]["root"]) / "final" / "topic_classifications.jsonl"))
    assert [r["topic_id"] for r in final] == list(range(7))
    assert final[5]["classification_status"] == "unresolved" and final[5]["primary_content_category"] is None
    counts = {r["category"]: int(r["n_topics_model"]) for r in csv.DictReader(open(Path(cfg["outputs"]["root"]) / "final" / "category_counts.csv"))}
    assert counts["everyday_activities_spaces"] == 4 and counts["unresolved"] == 2
    manifest = read_json(Path(cfg["outputs"]["root"]) / "final" / "run_manifest.json")
    assert manifest["classification"]["prompt_sha"] and manifest["cards"]["sha256"]


def test_validate_detects_tampered_record(cfg, full_run, tmp_path):
    tampered = tmp_path / "run"
    tampered.mkdir()
    recs = list(read_jsonl(full_run / "classifications_raw.jsonl"))
    recs[0]["output"]["supporting_sentence_ids"] = ["Bdoesnotexist.0.0"]
    write_jsonl(tampered / "classifications_raw.jsonl", recs)
    report = validate_outputs.validate(cfg, tampered)
    assert any("fails validation" in e for e in report["errors"])


def test_human_edits_are_merged_without_overwriting(cfg, full_run, tmp_path):
    edits = tmp_path / "human_review_edits.jsonl"
    write_jsonl(edits, [
        {"topic_id": 0, "human_label": "Making Tea", "human_category": None, "note": "fine", "timestamp": "2026-01-01T00:00:00Z"},
        {"topic_id": 0, "human_label": "Brewing Tea", "human_category": "everyday_activities_spaces", "timestamp": "2026-01-02T00:00:00Z"},
        {"topic_id": 4, "human_category": "danger_violence_illness_crisis", "human_status": "clear", "timestamp": "2026-01-01T00:00:00Z"},
    ])
    report = validate_outputs.validate(cfg, full_run, edits)
    assert report["errors"] == [] and report["n_human_edits"] == 2
    rows = {int(r["topic_id"]): r for r in csv.DictReader(open(Path(cfg["outputs"]["root"]) / "final" / "topic_classification_table.csv"))}
    assert rows[0]["model_label"] == "Pouring Tea Into Cups" and rows[0]["effective_label"] == "Brewing Tea"
    assert rows[4]["model_category"] == "mixed_or_unclear" and rows[4]["effective_category"] == "danger_violence_illness_crisis"
    final = list(read_jsonl(Path(cfg["outputs"]["root"]) / "final" / "topic_classifications.jsonl"))
    assert final[0]["short_content_label"] == "Pouring Tea Into Cups"

    bad = tmp_path / "bad_edits.jsonl"
    write_jsonl(bad, [{"topic_id": 99, "timestamp": "x"}, {"topic_id": 1, "human_category": "romance", "timestamp": "x"}])
    assert len(validate_outputs.validate(cfg, full_run, bad)["errors"]) == 2


def test_cards_only_validation(cfg):
    report = validate_outputs.validate(cfg, None)
    assert report["errors"] == [] and report["classification_run"] is None and report["n_classified"] == 0


def test_compare_pilot_runs(cfg, cards, tmp_path):
    by_id = {c["topic_id"]: c for c in cards}
    ids = [0, 2, 5]
    pilot = tmp_path / "pilot"
    _run(cfg, [by_id[t] for t in ids], "representation_first", "model/a", pilot, {t: [good(by_id[t])] for t in ids})
    _run(cfg, [by_id[t] for t in ids], "sentence_first", "model/a", pilot,
         {0: [good(by_id[0])], 2: [good(by_id[2], primary_content_category="family_friendship_social")],
          5: [good(by_id[5], short_content_label="Emotional Moments Together")]})
    runs = compare_prompts.load_runs(pilot)
    human = {0: {"human_category": "everyday_activities_spaces", "human_status": "clear"}}
    rows, metrics, pairwise = compare_prompts.compare(runs, ids, human)
    compare_prompts.write_outputs(pilot, rows, metrics, pairwise, ids)
    by_prompt = {m["prompt"]: m for m in metrics}
    assert by_prompt["representation_first"]["validity_rate"] == 1.0
    assert by_prompt["sentence_first"]["soft_vague_label_hits"] == 1
    assert by_prompt["sentence_first"]["agreement_with_human_category"] == 1.0
    assert pairwise[0]["relation"] == "same model" and round(pairwise[0]["category_agreement"], 3) == 0.667
    assert (pilot / "comparison.md").read_text().startswith("# Pilot comparison")
    assert len(rows) == 6


def test_html_contains_evidence_and_classification_but_no_old_labels(cfg, full_run, tmp_path):
    out = tmp_path / "review.html"
    build_review_html.main(["--config", cfg["_config_path"], "--classifications", str(full_run / "classifications_raw.jsonl"), "--out", str(out)])
    html = out.read_text()
    assert "OLDLABEL" not in html and "taxonomy" not in html.lower() and "radway" not in html.lower()
    data = json.loads(html.split('<script type="application/json" id="data">')[1].split("</script>")[0].replace("<\\/", "</"))
    assert len(data["cards"]) == 7 and data["classifications"]["0"]["short_content_label"] == "Pouring Tea Into Cups"
    assert "Export edits" in html and "localStorage" in html

    blind = tmp_path / "blind.html"
    build_review_html.main(["--config", cfg["_config_path"], "--pilot", "--out", str(blind)])
    bdata = json.loads(blind.read_text().split('id="data">')[1].split("</script>")[0].replace("<\\/", "</"))
    assert bdata["classifications"] == {} and [c["topic_id"] for c in bdata["cards"]] == cfg["pilot"]["topic_ids"]


def test_html_escapes_script_breakers(cfg, cards, tmp_path):
    card = json.loads(json.dumps(cards[0]))
    card["random_sentences"][0]["focal"] = "</script><script>alert(1)</script>"
    html = build_review_html.build_html([card], {}, [{"id": "x", "name": "X", "definition": "d"}], "t", None)
    assert "</script><script>alert(1)" not in html
