import json

import pytest
from helpers import MODEL_INFO, FakeClient, good

from lean_topic_review.src import classify_topics as ct
from lean_topic_review.src.common import read_jsonl


class Transient(Exception):
    status_code = 503


@pytest.fixture()
def setup(cfg, cards):
    categories = ct.load_categories(cfg)
    schema = ct.load_schema(cfg, categories)
    prompt = ct.load_prompt(cfg, "minimal_evidence_first", categories, schema)
    by_id = {c["topic_id"]: c for c in cards}
    return categories, schema, prompt, by_id


def run(cfg, cards, prompt, schema, client, run_dir, **kw):
    return ct.run_classification(cfg, cards, prompt, "test/model", run_dir, dry_run=False, client=client,
                                 model_info=MODEL_INFO, schema=schema, progress=lambda m: None, **kw)


def test_valid_response_is_stored(cfg, setup, tmp_path):
    _, schema, prompt, by_id = setup
    card = by_id[0]
    client = FakeClient({0: [good(card)]})
    m = run(cfg, [card], prompt, schema, client, tmp_path)
    recs = list(read_jsonl(tmp_path / "classifications_raw.jsonl"))
    assert m["n_ok"] == 1 and recs[0]["status"] == "ok"
    assert recs[0]["output"]["primary_content_category"] == "everyday_activities_spaces"
    assert recs[0]["prompt_sha"] == prompt.sha and recs[0]["model_id"] == "test/model"


def test_correction_retry_then_ok(cfg, setup, tmp_path):
    _, schema, prompt, by_id = setup
    card = by_id[0]
    client = FakeClient({0: [good(card, primary_content_category="romance"), good(card)]})
    run(cfg, [card], prompt, schema, client, tmp_path)
    rec = next(read_jsonl(tmp_path / "classifications_raw.jsonl"))
    assert len(rec["attempts"]) == 2
    assert "failed validation" in client.calls[1][1][-1]["content"]


def test_invalid_twice_is_failed_and_resume_retries_only_failures(cfg, setup, tmp_path):
    _, schema, prompt, by_id = setup
    c0, c1 = by_id[0], by_id[1]
    bad = good(c1, classification_status="unclear")  # unclear needs mixed_or_unclear
    client = FakeClient({0: [good(c0)], 1: [bad, bad]})
    m = run(cfg, [c0, c1], prompt, schema, client, tmp_path)
    assert m["n_ok"] == 1 and m["n_not_ok"] == 1
    err = next(read_jsonl(tmp_path / "errors.jsonl"))
    assert err["topic_id"] == 1 and err["status"] == "failed" and err["output"] is None
    assert 1 not in ct.completed_topics(tmp_path)

    client2 = FakeClient({1: [good(c1, primary_content_category="mixed_or_unclear", classification_status="unclear")]})
    m2 = run(cfg, [c0, c1], prompt, schema, client2, tmp_path)
    assert [t for t, _ in client2.calls] == [1]
    assert m2["n_ok"] == 2


def test_prose_is_never_mapped_to_a_category(cfg, setup, tmp_path):
    _, schema, prompt, by_id = setup
    card = by_id[0]
    prose = "The category is everyday_activities_spaces and the status is clear."
    client = FakeClient({0: [prose, prose]})
    run(cfg, [card], prompt, schema, client, tmp_path)
    assert not (tmp_path / "classifications_raw.jsonl").exists()
    err = next(read_jsonl(tmp_path / "errors.jsonl"))
    assert any("invalid JSON" in e for e in err["errors"])


def test_api_error_and_transient_retry(cfg, setup, tmp_path, monkeypatch):
    _, schema, prompt, by_id = setup
    monkeypatch.setattr(ct.time, "sleep", lambda s: None)
    card = by_id[0]
    client = FakeClient({0: [Transient("busy"), good(card)]})
    run(cfg, [card], prompt, schema, client, tmp_path / "a")
    assert ct.completed_topics(tmp_path / "a") == {0}
    client = FakeClient({0: [ValueError("bad request")]})
    run(cfg, [card], prompt, schema, client, tmp_path / "b")
    err = next(read_jsonl(tmp_path / "b" / "errors.jsonl"))
    assert err["status"] == "failed" and "api_error" in err["errors"][0]


def test_missing_evidence_card_is_not_sent(cfg, setup, tmp_path):
    _, schema, prompt, by_id = setup
    client = FakeClient({})
    run(cfg, [by_id[6]], prompt, schema, client, tmp_path)
    assert client.calls == []
    assert next(read_jsonl(tmp_path / "errors.jsonl"))["status"] == "skipped_no_evidence"


def test_dry_run_makes_no_calls_and_no_records(cfg, setup, cards, tmp_path):
    _, schema, prompt, _ = setup
    s = ct.run_classification(cfg, cards, prompt, "test/model", tmp_path, dry_run=True, client=None,
                              schema=schema, progress=lambda m: None)
    assert s["dry_run"] and s["n_topics"] == len(cards)
    assert not (tmp_path / "classifications_raw.jsonl").exists() and not (tmp_path / "errors.jsonl").exists()
    assert len(list((tmp_path / "dry_run").glob("topic_*.txt"))) == len(cards)


@pytest.mark.parametrize(
    "over,needle",
    [
        ({"primary_content_category": "mixed_or_unclear"}, "requires a real category"),
        ({"supporting_sentence_ids": ["B000.0.0"]}, "not in the evidence"),
        ({"short_content_label": "Tea"}, "2-6 words"),
        ({"short_content_label": "Emotional Moments"}, "banned"),
        ({"topic_id": 99}, "does not match"),
        ({"primary_content_category": "romance"}, "schema"),
        ({"extra": 1}, "schema"),
    ],
)
def test_semantic_validation(setup, over, needle):
    _, schema, _, by_id = setup
    card = by_id[0]
    errors = ct.validate_output(json.loads(good(card, **over)), card, schema)
    assert any(needle in e for e in errors), errors


def test_mixed_may_use_dominant_category(setup):
    _, schema, _, by_id = setup
    card = by_id[0]
    assert ct.validate_output(json.loads(good(card, classification_status="mixed")), card, schema) == []


def test_schema_enum_matches_categories(cfg, setup, tmp_path):
    categories, _, _, _ = setup
    with pytest.raises(ValueError):
        ct.load_schema(cfg, categories[:-1])


def test_prompts_contain_only_card_evidence(cfg, setup, cards):
    categories, schema, _, _ = setup
    for pid in cfg["pilot"]["prompts"]:
        prompt = ct.load_prompt(cfg, pid, categories, schema)
        systems = set()
        for card in cards:
            system, user = ct.build_messages(prompt, card, 2)
            systems.add(system["content"])
            text = user["content"].lower()
            assert "oldlabel" not in text and "oldlabel" not in system["content"].lower()
            for forbidden in ("taxonomy", "radway", "rating", "hypothes", "inspection", "stage0"):
                assert forbidden not in text
        assert len(systems) == 1  # no per-topic information in the system prompt


def test_sentence_first_puts_random_sentences_first(cfg, setup, cards):
    categories, schema, _, by_id = setup
    a = ct.load_prompt(cfg, "representation_first", categories, schema)
    b = ct.load_prompt(cfg, "sentence_first", categories, schema)
    card = by_id[0]
    ua, ub = ct.build_messages(a, card, 2)[1]["content"], ct.build_messages(b, card, 2)[1]["content"]
    assert ua.index("KEYWORD") < ua.index("REPRESENTATIVE") < ua.index("RANDOM")
    assert ub.index("RANDOM") < ub.index("REPRESENTATIVE") < ub.index("KEYWORD")


def test_request_options_and_provider_schema(setup):
    _, schema, _, _ = setup
    opts = ct.request_options({"supported_parameters": ["structured_outputs", "temperature"]}, schema)
    assert opts["response_format"]["type"] == "json_schema" and opts["temperature"] and not opts["max_tokens"]
    ps = opts["response_format"]["json_schema"]["schema"]
    assert "minLength" not in json.dumps(ps) and ps["required"] == schema["required"]
    assert ct.request_options({"supported_parameters": ["response_format"]}, schema)["response_format"] == {"type": "json_object"}
    assert ct.request_options({"supported_parameters": ["temperature"]}, schema)["response_format"] is None


def test_full_stage_requires_selection(cfg):
    with pytest.raises(SystemExit):
        ct.main(["--config", cfg["_config_path"], "--stage", "full"])
