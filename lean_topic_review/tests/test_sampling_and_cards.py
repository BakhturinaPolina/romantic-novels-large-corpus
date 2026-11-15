import json
from pathlib import Path

import duckdb
import jsonschema
import pytest

from lean_topic_review.src import build_cards
from lean_topic_review.src.common import anon_book_id, book_salt, read_json
from lean_topic_review.src.sample_sentences import allocate_books

SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "topic_card.schema.json"


def _key_lookup(cfg):
    book_map = read_json(Path(cfg["outputs"]["root"]) / "private" / "book_id_map.json")

    def to_key(sentence_id):
        book, ch, si = sentence_id.split(".")
        return book_map[book], int(ch), int(si)

    return to_key


def _rows(parquet_glob):
    rows = duckdb.sql(
        f"SELECT work_id, chapter_index, sentence_index, sentence, topic FROM read_parquet('{parquet_glob}')"
    ).fetchall()
    return {(w, ch, si): (text, t) for w, ch, si, text, t in rows}


# --- coverage -------------------------------------------------------------

def test_one_valid_card_per_universe_topic(cards, audit):
    ids = [c["topic_id"] for c in cards]
    assert ids == audit["authoritative_topic_ids"]
    assert len(ids) == len(set(ids))
    schema = json.loads(SCHEMA.read_text())
    for card in cards:
        jsonschema.validate(card, schema)


def test_status_and_missing_evidence_reported(cards):
    status = {c["topic_id"]: c["evidence_status"] for c in cards}
    assert status == {0: "complete", 1: "complete", 2: "complete", 3: "complete", 4: "partial", 5: "partial", 6: "missing"}
    card6 = next(c for c in cards if c["topic_id"] == 6)
    assert any("no sentences are assigned" in n for n in card6["evidence_notes"])
    card4 = next(c for c in cards if c["topic_id"] == 4)
    assert any("10 books" in n for n in card4["evidence_notes"])


# --- fidelity -------------------------------------------------------------

def test_random_focal_sentences_have_topic_assignment(cfg, cards, parquet_glob):
    rows, to_key = _rows(parquet_glob), _key_lookup(cfg)
    for card in cards:
        for s in card["random_sentences"]:
            text, topic = rows[to_key(s["sentence_id"])]
            assert topic == card["topic_id"]
            assert s["focal"] == text


def test_linked_representatives_belong_to_topic(cfg, cards, parquet_glob):
    rows, to_key = _rows(parquet_glob), _key_lookup(cfg)
    for card in cards:
        for s in card["representative_sentences"]:
            if s["sentence_id"] is None:
                assert "unlinked_representative_doc" in s["text_flags"]
                continue
            text, topic = rows[to_key(s["sentence_id"])]
            assert topic == card["topic_id"] and s["focal"] == text


def test_duplicate_text_doc_links_to_earliest_book(cfg, cards):
    to_key = _key_lookup(cfg)
    first = next(c for c in cards if c["topic_id"] == 0)["representative_sentences"][0]
    assert first["source"] == "representative_bertopic"
    assert to_key(first["sentence_id"]) == (1010, 0, 0)


def test_context_same_chapter_ordered_and_bounded(cfg, cards, parquet_glob):
    rows, to_key = _rows(parquet_glob), _key_lookup(cfg)
    by_chapter = {}
    for (w, ch, si), (text, _) in rows.items():
        by_chapter.setdefault((w, ch), []).append((si, text))
    for sents in by_chapter.values():
        sents.sort()
    for card in cards:
        for s in card["representative_sentences"] + card["random_sentences"]:
            if s["sentence_id"] is None:
                continue
            w, ch, si = to_key(s["sentence_id"])
            chapter = by_chapter[(w, ch)]
            pos = [x[0] for x in chapter].index(si)
            assert s["context_before"] == [t for _, t in chapter[max(0, pos - 2):pos]]
            assert s["context_after"] == [t for _, t in chapter[pos + 1:pos + 3]]
            if pos == 0:
                assert s["context_before"] == []


def test_context_skips_dropped_sentence_gap_and_stops_at_chapter_end(cfg):
    from lean_topic_review.src.common import duckdb_connect, sentence_topic_files
    from lean_topic_review.src.sample_sentences import fetch_context

    con = duckdb_connect(cfg)
    ctx = fetch_context(con, sentence_topic_files(cfg), [(1005, 2, 9), (1005, 1, 19)], 2)
    gap = ctx[(1005, 2, 9)]
    assert "line 11" in gap["after"][0] or "page 11" in gap["after"][0]
    assert len(gap["before"]) == 2 and len(gap["after"]) == 2
    end = ctx[(1005, 1, 19)]
    assert end["after"] == [] and len(end["before"]) == 2
    assert all("chapter 1 " in t for t in end["before"])


def test_no_duplicate_focal_sentences_and_disjoint_pools(cards):
    for card in cards:
        rep_ids = {s["sentence_id"] for s in card["representative_sentences"] if s["sentence_id"]}
        rnd_ids = [s["sentence_id"] for s in card["random_sentences"]]
        assert len(rnd_ids) == len(set(rnd_ids))
        assert not rep_ids & set(rnd_ids)


def test_books_drawn_before_sentences(cfg, cards):
    card0 = next(c for c in cards if c["topic_id"] == 0)
    assert len({s["book_id"] for s in card0["random_sentences"]}) == 28
    card2 = next(c for c in cards if c["topic_id"] == 2)
    per_book = {}
    for s in card2["random_sentences"]:
        per_book[s["book_id"]] = per_book.get(s["book_id"], 0) + 1
    assert len(per_book) == 20 and max(per_book.values()) <= 3


def test_text_flags_recorded_not_repaired(cfg, cards):
    salt = book_salt(cfg)
    flagged = {
        s["sentence_id"]: (s["focal"], s["text_flags"])
        for c in cards for s in c["random_sentences"] + c["representative_sentences"] if s["sentence_id"]
    }
    for sid, (text, flags) in flagged.items():
        if sid == f"{anon_book_id(1004, salt)}.0.3":
            assert text == "The CafÃ© kettle was cold." and "possible_mojibake" in flags
        if sid == f"{anon_book_id(1003, salt)}.1.5":
            assert text == "nan" and "null_like_text" in flags


# --- sampling unit behaviour ----------------------------------------------

def test_allocation_is_seeded_and_capped():
    eligible = [(w, 5) for w in range(100, 110)]
    a = allocate_books(3, eligible, 28, 3, 42)
    assert a == allocate_books(3, eligible, 28, 3, 42)
    assert a != allocate_books(3, eligible, 28, 3, 43)
    assert sum(k for _, k in a) == 28 and max(k for _, k in a) == 3
    assert len(allocate_books(3, [(1, 2)], 28, 3, 42)) == 1
    assert allocate_books(3, [(1, 2)], 28, 3, 42)[0][1] == 2


# --- reproducibility ------------------------------------------------------

def test_rebuild_is_byte_identical(cfg, tmp_path):
    first = Path(cfg["outputs"]["root"]) / "cards" / "topic_cards.jsonl"
    build_cards.build_cards(cfg, out_dir=tmp_path)
    assert (tmp_path / "topic_cards.jsonl").read_bytes() == first.read_bytes()
    assert (tmp_path / "sampling_provenance.jsonl").read_bytes() == (first.parent / "sampling_provenance.jsonl").read_bytes()


def test_different_seed_changes_random_sample(cfg, tmp_path):
    other = dict(cfg, seed=7)
    build_cards.build_cards(other, out_dir=tmp_path)
    a = (Path(cfg["outputs"]["root"]) / "cards" / "topic_cards.jsonl").read_text()
    assert (tmp_path / "topic_cards.jsonl").read_text() != a


def test_manifest_records_reproducibility_fields(cfg):
    m = read_json(Path(cfg["outputs"]["root"]) / "cards" / "run_manifest.json")
    assert m["seed"] == 42
    assert m["assignment_files"] and all("footer_sha256" in f for f in m["assignment_files"])
    assert m["model_files"] and all("sha256" in f for f in m["model_files"])
    assert m["software"]["duckdb"] and m["topic_cards_sha256"]
    assert m["evidence_status_counts"] == {"complete": 4, "partial": 2, "missing": 1}


def test_topic_subset_run(cfg, tmp_path):
    build_cards.build_cards(cfg, topic_subset=[2, 5], out_dir=tmp_path)
    ids = [json.loads(line)["topic_id"] for line in (tmp_path / "topic_cards.jsonl").read_text().splitlines()]
    assert ids == [2, 5]
    with pytest.raises(ValueError):
        build_cards.build_cards(cfg, topic_subset=[99], out_dir=tmp_path)
