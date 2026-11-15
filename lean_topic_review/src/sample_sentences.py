"""Select evidence sentences for each topic and attach chapter-bounded context.

Order of operations per topic (all deterministic for a fixed seed):
1. Link BERTopic representative docs to assigned sentences by normalized text.
2. Top up representative examples with the highest-similarity sentence of
   distinct books (from the topic-by-book index built by the audit).
3. Draw books at random (seeded, no ratings or labels involved), allocate one
   sentence per book (round-robin extras, capped per book when books are few),
   then draw sentences inside each book from its sorted candidate keys.
4. Fetch +-k neighbouring sentences inside the same book and chapter.

DuckDB reads the assignment parquets in four projected queries in total, not once per topic.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import numpy as np
import pyarrow as pa

from .common import log, normalize_text, sql_file_list, stable_int

Key = tuple[Any, int, int]  # (work_id, chapter_index, sentence_index)


def load_index(con, index_path) -> dict[int, list[dict[str, Any]]]:
    rows = con.execute(
        f"""
        SELECT topic_id, work_id, n_sentences, best_similarity, best_chapter_index, best_sentence_index
        FROM read_parquet('{index_path.as_posix()}') ORDER BY topic_id, work_id
        """
    ).fetchall()
    index: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for t, w, n, sim, ch, si in rows:
        index[int(t)].append(
            {"work_id": w, "n": int(n), "best_similarity": sim, "best_key": (w, int(ch), int(si))}
        )
    return index


def link_representative_docs(con, files: list[str], rep_docs: dict[int, list[tuple[int, str]]], topic_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    """Match each representative doc to sentences of the same topic with identical normalized text."""
    wanted = [(t, rank, normalize_text(text)) for t in topic_ids for rank, text in rep_docs.get(t, [])]
    linked: dict[int, list[dict[str, Any]]] = {
        t: [{"doc_rank": rank, "text": text, "matches": []} for rank, text in rep_docs.get(t, [])] for t in topic_ids
    }
    if not wanted:
        return linked
    con.register(
        "rep_docs",
        pa.table({
            "topic_id": [w[0] for w in wanted],
            "doc_rank": [w[1] for w in wanted],
            "norm_text": [w[2] for w in wanted],
            "norm_len": [len(w[2]) for w in wanted],
        }),
    )
    rows = con.execute(
        f"""
        SELECT r.topic_id, r.doc_rank, p.work_id, p.chapter_index, p.sentence_index
        FROM read_parquet({sql_file_list(files)}) p
        JOIN rep_docs r
          ON p.topic = r.topic_id
         AND length(p.sentence) >= r.norm_len
         AND length(p.sentence) <= 2 * r.norm_len + 20
         AND trim(regexp_replace(lower(p.sentence), '\\s+', ' ', 'g')) = r.norm_text
        ORDER BY r.topic_id, r.doc_rank, p.work_id, p.chapter_index, p.sentence_index
        """
    ).fetchall()
    con.unregister("rep_docs")
    by_doc = {(t, d["doc_rank"]): d for t, docs in linked.items() for d in docs}
    for t, rank, w, ch, si in rows:
        by_doc[(int(t), int(rank))]["matches"].append((w, int(ch), int(si)))
    return linked


def select_representatives(linked_docs: list[dict[str, Any]], index_rows: list[dict[str, Any]], target: int) -> list[dict[str, Any]]:
    """BERTopic docs first (earliest match when the text occurs more than once), then high-similarity top-up."""
    selected: list[dict[str, Any]] = []
    used_keys: set[Key] = set()
    used_books: set[Any] = set()
    for doc in linked_docs:
        key = doc["matches"][0] if doc["matches"] else None
        if key in used_keys:
            key = next((m for m in doc["matches"] if m not in used_keys), None)
        selected.append({
            "source": "representative_bertopic",
            "key": key,
            "stored_text": doc["text"],
            "doc_rank": doc["doc_rank"],
            "n_text_matches": len(doc["matches"]),
        })
        if key is not None:
            used_keys.add(key)
            used_books.add(key[0])
    ranked = sorted(index_rows, key=lambda r: (-(r["best_similarity"] or 0.0), str(r["work_id"])))
    for row in ranked:
        if len(selected) >= target:
            break
        if row["work_id"] in used_books or row["best_key"] in used_keys:
            continue
        selected.append({"source": "representative_high_similarity", "key": row["best_key"]})
        used_keys.add(row["best_key"])
        used_books.add(row["work_id"])
    return selected


def allocate_books(topic_id: int, eligible: list[tuple[Any, int]], target: int, cap: int, seed: int) -> list[tuple[Any, int]]:
    """Seeded book draw, then one sentence per book; extras round-robin up to ``cap`` per book."""
    eligible = sorted(((w, n) for w, n in eligible if n > 0), key=lambda x: str(x[0]))
    if not eligible or target <= 0:
        return []
    rng = np.random.default_rng([seed, topic_id])
    order = rng.permutation(len(eligible))[: min(target, len(eligible))]
    picked = [eligible[i] for i in order]
    alloc = {w: 1 for w, _ in picked}
    remaining = target - len(picked)
    while remaining > 0:
        progressed = False
        for w, n in picked:
            if remaining == 0:
                break
            if alloc[w] < min(cap, n):
                alloc[w] += 1
                remaining -= 1
                progressed = True
        if not progressed:
            break
    return [(w, alloc[w]) for w, _ in picked]


def fetch_candidates(con, files: list[str], pairs: list[tuple[int, Any]]) -> dict[tuple[int, Any], list[tuple[int, int]]]:
    if not pairs:
        return {}
    con.register("pairs", pa.table({"topic_id": [p[0] for p in pairs], "work_id": [p[1] for p in pairs]}))
    rows = con.execute(
        f"""
        SELECT p.topic, p.work_id, p.chapter_index, p.sentence_index
        FROM read_parquet({sql_file_list(files)}) p
        JOIN pairs s ON p.topic = s.topic_id AND p.work_id = s.work_id
        """
    ).fetchall()
    con.unregister("pairs")
    out: dict[tuple[int, Any], list[tuple[int, int]]] = defaultdict(list)
    for t, w, ch, si in rows:
        out[(int(t), w)].append((int(ch), int(si)))
    return {k: sorted(set(v)) for k, v in out.items()}


def choose_in_book(topic_id: int, work_id: Any, candidates: list[tuple[int, int]], k: int, exclude: set[Key], seed: int) -> list[Key]:
    pool = [c for c in candidates if (work_id, c[0], c[1]) not in exclude]
    if not pool:
        return []
    rng = np.random.default_rng([seed, topic_id, stable_int(work_id)])
    idx = sorted(rng.choice(len(pool), size=min(k, len(pool)), replace=False).tolist())
    return [(work_id, pool[i][0], pool[i][1]) for i in idx]


def fetch_context(con, files: list[str], keys: list[Key], window: int) -> dict[Key, dict[str, Any]]:
    """Return {key: {focal, before, after, duplicate_key}}; neighbours never cross a chapter or book."""
    if not keys:
        return {}
    con.register(
        "focal",
        pa.table({
            "work_id": [k[0] for k in keys],
            "chapter_index": [k[1] for k in keys],
            "sentence_index": [k[2] for k in keys],
        }),
    )
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE chap AS
        SELECT work_id, chapter_index, sentence_index, sentence,
               row_number() OVER (PARTITION BY work_id, chapter_index ORDER BY sentence_index, sentence) AS rn
        FROM (
            SELECT p.work_id, p.chapter_index, p.sentence_index, p.sentence
            FROM read_parquet({sql_file_list(files)}) p
            SEMI JOIN (SELECT DISTINCT work_id, chapter_index FROM focal) f
              ON p.work_id = f.work_id AND p.chapter_index = f.chapter_index
        )
        """
    )
    rows = con.execute(
        f"""
        WITH fr AS (
            SELECT f.work_id, f.chapter_index, f.sentence_index, min(c.rn) AS rn, count(*) AS n_rows
            FROM focal f JOIN chap c
              ON c.work_id = f.work_id AND c.chapter_index = f.chapter_index AND c.sentence_index = f.sentence_index
            GROUP BY f.work_id, f.chapter_index, f.sentence_index
        )
        SELECT fr.work_id, fr.chapter_index, fr.sentence_index, fr.n_rows, c.rn - fr.rn AS rel_pos, c.sentence
        FROM fr JOIN chap c
          ON c.work_id = fr.work_id AND c.chapter_index = fr.chapter_index
         AND c.rn BETWEEN fr.rn - {int(window)} AND fr.rn + {int(window)}
        ORDER BY fr.work_id, fr.chapter_index, fr.sentence_index, rel_pos
        """
    ).fetchall()
    con.execute("DROP TABLE chap")
    con.unregister("focal")
    out: dict[Key, dict[str, Any]] = {}
    for w, ch, si, n_rows, offset, text in rows:
        entry = out.setdefault((w, int(ch), int(si)), {"focal": None, "before": [], "after": [], "duplicate_key": n_rows > 1})
        if offset < 0:
            entry["before"].append(text)
        elif offset > 0:
            entry["after"].append(text)
        else:
            entry["focal"] = text
    return out


def fetch_csv_texts(con, csv_glob: str, keys: list[Key]) -> dict[Key, str]:
    """Optional cross-check against the original Stage 01 sentence CSVs."""
    con.register(
        "focal_csv",
        pa.table({
            "work_id": [str(k[0]) for k in keys],
            "chapter_index": [str(k[1]) for k in keys],
            "sentence_index": [str(k[2]) for k in keys],
        }),
    )
    rows = con.execute(
        f"""
        SELECT c.work_id, c.chapter_index, c.sentence_index, c.sentence
        FROM read_csv('{csv_glob}', header = true, all_varchar = true) c
        JOIN focal_csv f USING (work_id, chapter_index, sentence_index)
        """
    ).fetchall()
    con.unregister("focal_csv")
    by_str = {(str(k[0]), str(k[1]), str(k[2])): k for k in keys}
    return {by_str[(w, ch, si)]: text for w, ch, si, text in rows if (w, ch, si) in by_str}


def sample_topics(con, files: list[str], topic_ids: list[int], index: dict[int, list[dict[str, Any]]],
                  rep_docs: dict[int, list[tuple[int, str]]], card_cfg: dict[str, Any], seed: int) -> dict[int, dict[str, Any]]:
    """Return per-topic selections with raw keys (real work IDs); build_cards anonymizes them."""
    rep_target = int(card_cfg["representative_target"])
    rnd_target = int(card_cfg["random_target"])
    cap = int(card_cfg["max_random_per_book"])

    log(f"Linking BERTopic representative docs for {len(topic_ids)} topics ...")
    linked = link_representative_docs(con, files, rep_docs, topic_ids)

    selections: dict[int, dict[str, Any]] = {}
    pairs: list[tuple[int, Any]] = []
    for t in topic_ids:
        reps = select_representatives(linked.get(t, []), index.get(t, []), rep_target)
        rep_keys = {r["key"] for r in reps if r["key"] is not None}
        rep_per_book: dict[Any, int] = defaultdict(int)
        for k in rep_keys:
            rep_per_book[k[0]] += 1
        eligible = [(r["work_id"], r["n"] - rep_per_book.get(r["work_id"], 0)) for r in index.get(t, [])]
        alloc = allocate_books(t, eligible, rnd_target, cap, seed)
        selections[t] = {"representatives": reps, "rep_keys": rep_keys, "allocation": alloc, "n_eligible_books": len(index.get(t, []))}
        pairs.extend((t, w) for w, _ in alloc)

    log(f"Fetching candidate sentences for {len(pairs)} (topic, book) pairs ...")
    candidates = fetch_candidates(con, files, pairs)

    for t in topic_ids:
        sel = selections[t]
        randoms: list[Key] = []
        for w, k in sel["allocation"]:
            randoms.extend(choose_in_book(t, w, candidates.get((t, w), []), k, sel["rep_keys"], seed))
        sel["random_keys"] = randoms

    all_keys = sorted(
        {k for s in selections.values() for k in s["random_keys"]}
        | {r["key"] for s in selections.values() for r in s["representatives"] if r["key"] is not None},
        key=lambda k: (str(k[0]), k[1], k[2]),
    )
    log(f"Fetching +-{card_cfg['context_window']} context for {len(all_keys)} focal sentences ...")
    context = fetch_context(con, files, all_keys, int(card_cfg["context_window"]))
    for sel in selections.values():
        sel["context"] = context
    return selections
