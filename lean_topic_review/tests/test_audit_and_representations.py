import json
import shutil
from pathlib import Path

from lean_topic_review.src.load_representations import load_representations, load_representative_docs


def test_universe_comes_from_model_and_covers_unassigned_topic(audit):
    assert audit["authoritative_topic_ids"] == list(range(7))
    assert audit["authoritative_n_topics"] == 7
    assert audit["topic_ids_contiguous"] is True
    assert audit["assignments"]["topics_without_assignments"] == [6]
    assert audit["assignments"]["assignment_ids_not_in_model"] == []


def test_prob_column_offset_detected(audit):
    assert audit["prob_columns"]["n_prob_columns"] == 8
    assert audit["prob_columns"]["argmax_minus_topic_most_common"] == 1


def test_model_identity_and_crosscheck(audit):
    assert audit["model_identity"]["status"] == "identical_files"
    assert audit["book_topic_counts_crosscheck"]["status"] == "match"


def test_history_only_reason_codes(audit):
    hist = audit["historical_exclusions"]
    assert hist["ids_not_previously_labeled"] == [4, 5, 6]
    assert hist["exclusion_reason_codes"]["5"] == ["stage07_soft_review", "stage08a_exclude_noise"]
    assert "OLDLABEL" not in json.dumps(audit)


def test_model_identity_detects_different_model(cfg, fixture_root, tmp_path):
    from lean_topic_review.src.discover_topics import model_identity

    inference = Path(cfg["model"]["inference_model_dir"])
    other = tmp_path / "other"
    shutil.copytree(inference, other)
    topics = json.loads((other / "model_compare" / "topics.json").read_text())
    topics["topic_representations"]["2"][0][0] = "carriage"
    (other / "model_compare" / "topics.json").write_text(json.dumps(topics))
    result = model_identity(inference, other)
    assert result["status"] == "different_models"
    assert result["topics_with_different_top10_main_words"] == [2]


def test_keywords_and_weights_copied_verbatim(cfg, cards):
    source = json.loads((Path(cfg["model"]["inference_model_dir"]) / "model_compare" / "topics.json").read_text())
    for card in cards:
        t = str(card["topic_id"])
        main = [{"word": w, "weight": s} for w, s in source["topic_representations"][t] if w][:15]
        assert card["representations"]["main"] == main
        for rep, key in (("keybert", "KeyBERT"), ("pos", "POS"), ("mmr", "MMR")):
            expected = [{"word": w, "weight": s} for w, s in source["topic_aspects"][key][t] if w][:15]
            assert card["representations"][rep] == expected


def test_empty_representation_is_reported_not_filled(cards):
    card = next(c for c in cards if c["topic_id"] == 5)
    assert card["representations"]["pos"] == []
    assert any("'pos' is empty" in n for n in card["evidence_notes"])


def test_csv_fallback_keeps_words_without_weights(cfg, tmp_path):
    model_dir = tmp_path / "model"
    shutil.copytree(cfg["model"]["inference_model_dir"], model_dir)
    (model_dir / "model_compare" / "topics.json").unlink()
    reps, meta = load_representations(model_dir)
    assert reps[0]["main"][0] == {"word": "kettle", "weight": 0.05}
    assert all(k["weight"] is None for k in reps[0]["keybert"])
    assert "no weights" in meta["sources"]["keybert"]


def test_representative_docs_exclude_outlier(cfg):
    docs = load_representative_docs(cfg["model"]["inference_model_dir"])
    assert -1 not in docs
    assert [rank for rank, _ in docs[0]] == [1, 2, 3]
