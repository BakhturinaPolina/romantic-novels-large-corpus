# Lean topic review

Evidence-only topic cards and a fresh, descriptive classification for the final call-49 BERTopic model.

The pipeline starts from the model's own topic representations and the sentences the model actually assigned to each topic. It does not read earlier LLM labels, taxonomies, hypothesis codes, quality decisions or Goodreads ratings, and it does not retrain BERTopic or change topic assignments. Stage 05-11 code and results are untouched.

## What goes in, and what never does

**Inputs.** All are read by path from `configs/topic_review.yaml`:

- `results/experiments/v4_l12_granular_final_call49/final_compare/call_49/`: the model that produced the sentence assignments.
  - `model_compare/topics.json`: Main c-TF-IDF words plus KeyBERT, POS and MMR words, with weights.
  - `representative_docs.csv`: BERTopic's own representative docs, 3 per topic.
- `results/experiments/v4_l12_granular_final_call49/full_corpus_infer/sentence_topics_{train,val,test}.parquet`: one row per sentence with `work_id, chapter_index, sentence_index, sentence, topic, max_topic_prob`.
- Optional: `data/raw/romance_subdataset_filtered_v3/sentences_*.csv`, used only to cross-check focal sentence text.

**Never read by card building, prompts or the review page:** Stage 06 name-cleaned files, Stage 07/08/08a/09/10/11 outputs, `topic_lookup`, taxonomy or Radway files, and ratings. This is enforced in three places:

- the config loader rejects such input paths;
- tests scan the modules for imports and strings;
- prompts are rendered by a single whitelist function that reads card fields only.

`discover_topics.py` is the only module allowed to open the files under `audit_only:`. It reads topic IDs and exclusion reason codes from them to explain earlier topic counts in the audit, and nothing downstream reads them.

## Topic universe

The authoritative universe is the topic list of the model that produced the assignments: **373 topics (IDs 0-372)** plus the outlier topic −1. The audit confirms this on the real files.

The other counts that appear in the project:

- **348**: topics with Stage 08 labels. The 25 missing IDs were screened out by Stage 07 or Stage 08a quality rules.
- **369**: topics passing a Stage 10 prevalence screen.
- **365**: this count does not occur anywhere in the repository.

The audit also does three checks:

- **Model identity.** It compares the inference model with the `placeholder_v4_models` model that the earlier labels came from, because a refit could renumber topics.
- **`prob_*` columns.** It reports which topic each `prob_*` column belongs to. In the cosine-similarity transform, `prob_0` is the outlier column.
- **Count cross-check.** It compares the assignments with `book_topic_counts.parquet`.

## Run (on the machine that has the data)

```bash
bash lean_topic_review/run.sh setup        # venv (Python 3.12) + pinned deps; no GPU, no BERTopic
bash lean_topic_review/run.sh test         # synthetic fixture, no real data needed

bash lean_topic_review/run.sh audit        # 1. topic universe -> outputs/audit/
bash lean_topic_review/run.sh cards --topics 12,48,200   # 2a. quick check on a few topics -> outputs/cards_subset/
bash lean_topic_review/run.sh cards        # 2b. all topics -> outputs/cards/
bash lean_topic_review/run.sh html         # 3. review page -> outputs/review/topic_review.html
bash lean_topic_review/run.sh html --pilot # blind page for the 12 pilot topics (no model output)
```

Steps 1-3 are offline and need no API key. The classification steps use OpenRouter:

```bash
export OPENROUTER_API_KEY=...
bash lean_topic_review/run.sh models                 # current Claude / GPT / Gemini IDs
bash lean_topic_review/run.sh pilot --dry-run        # 4a. render prompts, estimate tokens, no calls
bash lean_topic_review/run.sh pilot                  # 4b. 3 prompts x 2 models x 12 topics = 72 calls
bash lean_topic_review/run.sh compare --human-edits ~/Downloads/human_review_edits_YYYY-MM-DD.jsonl
# set classification.selected {prompt, model} in configs/topic_review.yaml, then:
bash lean_topic_review/run.sh classify --dry-run     # 5a. full-run token estimate
bash lean_topic_review/run.sh classify               # 5b. all topics; resumable
bash lean_topic_review/run.sh validate --human-edits ~/Downloads/human_review_edits_YYYY-MM-DD.jsonl   # 6.
bash lean_topic_review/run.sh html                   # review page now shows the new classifications
```

To check that real cards contain no Stage 08 label, run `lean_topic_review/.venv/bin/python -m pytest lean_topic_review/tests --real-data-config lean_topic_review/configs/topic_review.yaml`.

**Running on another machine.** Copy the inference model directory and the three `sentence_topics_*.parquet` files, keeping their repo-relative paths. The parquets are large (115M rows with about 374 `prob_*` columns), but the pipeline reads only six of their columns.

## Method

### Evidence cards (`outputs/cards/topic_cards.jsonl`, one per topic)

- **Representations.** Main (up to 15 words), KeyBERT, POS and MMR are kept as four separate lists, with the original weights. BERTopic stores at most 10 words for each aspect. Empty representations are reported, not filled.
- **Representative sentences (target 8).**
  - First, the 3 BERTopic representative docs. They are linked to a real sentence by matching normalized text among that topic's assigned sentences; a doc that cannot be linked is shown as stored and flagged.
  - Then a top-up with the highest-similarity (`max_topic_prob`) sentence of other books, at most one per book.
  - Each sentence is labelled `representative_bertopic` or `representative_high_similarity`.
- **Random sentences (target 28, at least 15 books when available).**
  - Books are drawn first, with `numpy.random.default_rng([seed, topic_id])` and seed 42, from all books that contain the topic. This keeps long novels from dominating.
  - Each sampled book gets one sentence. When a topic occurs in fewer than 28 books, extra sentences are allocated round-robin with at most 3 per book.
  - Sentences inside each book are drawn from its sorted candidate list. Ratings, labels and probabilities play no part.
  - Random sentences never repeat a representative sentence.
- **Context.** Two sentences before and two after, within the same book and chapter, in `sentence_index` order. Context sentences are not treated as topic evidence.
- **IDs and text quality.**
  - Book IDs are anonymous (`B` plus a salted sha256). The private map to real `work_id`s is in `outputs/private/book_id_map.json`.
  - Sentence IDs have the form `book.chapter.sentence`.
  - Text problems are flagged, never repaired: empty, very short, `nan`-like, possible mojibake, a duplicate corpus key, or a duplicate text within the card.
- **Evidence status.** `complete`; `partial` (any shortfall, explained in `evidence_notes`); or `missing` (no corpus sentences at all).

DuckDB reads only the projected columns, in a handful of queries for the whole run rather than one scan per topic. Rebuilding with the same inputs and seed gives byte-identical cards.

### Classification

- **Categories.** 13 broad descriptive categories in `configs/content_categories.yaml`, each with a definition and boundary notes; this is version 1 and may change after the pilot. A category describes content and is not a research construct.
- **Output.** One record per topic with `short_content_label` (2-6 words), `primary_content_category`, `classification_status` (`clear`, `mixed` or `unclear`), `brief_evidence_summary` and `supporting_sentence_ids`.
- **Status and category must agree.** `clear` needs a real category; `unclear` must use `mixed_or_unclear`; `mixed` may use the dominant category or `mixed_or_unclear`.
- **Prompts** (in `prompts/`; all share the same rules, categories and output contract):
  - A, `representation_first`: keywords, then check against the sentences.
  - B, `sentence_first`: sentences, then compare with the keywords.
  - C, `minimal_evidence_first`: everything at once with short instructions.
  - Each run is keyed by prompt id, model id and a sha256 of the fully assembled prompt.
- **Validation.**
  - Strict JSON-schema requests where the model supports them, then local schema and semantic checks: category enum, status/category rule, label length, banned vague labels, topic ID, and supporting IDs present in the card.
  - One correction request is allowed. If it still fails, the record goes to `errors.jsonl` and the topic stays `unresolved`.
  - Free text is never mined for a category.
  - Resume skips only successful topics.
- **Choosing the prompt and model** (`compare_prompts.py` reports these):
  1. Validity on the first attempt.
  2. Agreement with your blind category and status judgments.
  3. Honest use of `mixed`/`unclear` on heterogeneous topics.
  4. Supporting IDs that actually show the claimed pattern. Check this in the review page.
  5. Consistency across models.

  Prefer the most literal, best-supported labels, not the most literary ones.

### Human review

1. Open `outputs/review/topic_review_pilot_blind.html` and judge the pilot topics before seeing any model output.
2. Click **Export edits** to download `human_review_edits_<date>.jsonl`.

Edits live only in the browser until you export them; **Import** restores them. Each edit keeps your values next to the model's values, the run key, a note, the reviewer and a timestamp. Cards are never modified. `validate` merges edits as separate `human_*` columns, so model output stays model output and is never reported as human-validated.

## Outputs (all private, gitignored)

- `outputs/audit/`: `topic_universe_audit.json` and `topic_book_index.parquet`.
- `outputs/cards/`: `topic_cards.jsonl`, `sampling_provenance.jsonl` and `run_manifest.json` (input fingerprints, seed, versions, completeness).
- `outputs/review/`: the review pages.
- `outputs/classifications/<run_key>/`: `classifications_raw.jsonl`, `errors.jsonl` and `run_manifest.json`.
- `experiments/<pilot.name>/<run_key>/`: pilot runs, plus `comparison.{md,csv}` and `comparison_metrics.csv`.
- `outputs/final/`: `topic_classifications.jsonl`, `topic_classification_table.csv`, `category_counts.csv`, `validation_report.json`, `summary.md` and `run_manifest.json`.

## Privacy

Cards, review pages, API responses and human edits contain or point to copyrighted novel text. They stay local: `outputs/`, `experiments/` and `human_review_edits*.jsonl` are gitignored.

A public release should contain only:

- the code;
- the category definitions and prompts;
- the synthetic fixture;
- aggregate or approved classification metadata.

## Known limitations

- Only 3 BERTopic representative docs exist per topic. The other representative examples are labelled as high-similarity top-ups.
- KeyBERT, POS and MMR hold at most 10 words each.
- `topic_info` counts refer to the 500k fit sample. The card counts come from the full-corpus assignments.
- Each focal sentence has a single hard topic. Its context is shown for reading only.
- Until `audit` runs on the real files, it is unconfirmed that the two call-49 model directories hold the same model.

## Layout

```
configs/      topic_review.yaml, content_categories.yaml
prompts/      shared_rules.txt, output_contract.txt, three prompt variants
schemas/      topic_card.schema.json, classification.schema.json
src/          discover_topics, load_representations, sample_sentences, build_cards,
              build_review_html, classify_topics, compare_prompts, validate_outputs, common
fixtures/     make_synthetic_fixture.py (invented sentences; mirrors the real file layout)
tests/        pytest suite on the synthetic fixture
```
