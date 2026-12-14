# What Gets Read Is Not What Gets Loved

**Research question.** Which thematic patterns in modern romance novels track with reader *appreciation* (ratings) versus *reach* (how widely a book is rated)—and which hypothesized literary constructs survive measurement refinement?

**Current status (supported).** On a confirmatory analysis frame of **15,999 books** and **8,263 authors** (English-only v3 modeling corpus; one work dropped for a missing rating), none of the six pre-registered Stage 11 hypotheses is simply confirmed. Several are unmeasurable or contradicted after contextual refinement; exploratory two-channel contrasts remain draft evidence. Reach is operationalized as **rating count**, not observed reading.

**Author contribution.** End-to-end research engineering: EPUB → sentence corpus, GPU BERTopic search, taxonomy mapping, Stage 10/11 hypothesis tests, construct freezes, and a self-contained portfolio report with an evidence registry.

**One limitation.** Rating count is a **reach proxy**. It does not measure whether a book was finished, reread, or liked in the wild. Shrinkage of ratings toward the prior also partly depends on the number of ratings, so “shrunk quality vs reach” is not a fully independent pair.

---

## Inspect the demo (≈30 seconds)

The portfolio report is a **tracked HTML file**, not a live GitHub Pages site. A GitHub blob view is source text; it is not the intended reading experience.

1. Open [`docs/index.html`](docs/index.html) from a clone (or download that file) in a desktop browser.
2. Use the **Dark mode** toggle; the report is self-contained (inline CSS/JS/SVG).
3. Provenance: [`results/portfolio/evidence_registry.csv`](results/portfolio/evidence_registry.csv), [`results/portfolio/audit.md`](results/portfolio/audit.md), [`results/portfolio/snapshot.json`](results/portfolio/snapshot.json).
4. Model-selection evidence (480 BO trials × 3 embedding families): [`results/portfolio/model_selection_trials.csv`](results/portfolio/model_selection_trials.csv). Rebuild with `python scripts/portfolio/build_model_selection_evidence.py`.

The HTML is a **finalized portfolio report built from saved notebook and Stage 03/04 trial outputs**, not a fresh statistical rerun of Stage 10/11.

---

## One evidence-backed example

**Grooming / self-presentation** (stable across the reconciled NB16 shortlists; secondary reportable):

| Channel | Standardized β | 95% CI (approx.) |
|---------|----------------|------------------|
| Appreciation (shrunk rating) | −0.152 | [−0.186, −0.117] |
| Reach (rating count) | +0.070 | [+0.049, +0.092] |

Same textual feature, opposite associations with the two outcomes—with a visible zero line in the report’s paired coefficient view. Effect direction depends on which outcome is coded. This illustrates the title claim; it is not a license to treat every theme as double-signed.

Primary Stage 11 H1–H6 verdicts (from saved NB13 outputs) are summarized in [`SCIENTIFIC_README.md`](SCIENTIFIC_README.md) and `final_verdict_table.md` under the Stage 11 notebook_analysis tables. Failed measurement ≠ a null finding.

---

## Reading map

| Start here | Why |
|------------|-----|
| [`docs/index.html`](docs/index.html) | Final portfolio narrative + interactive figures (light/dark) |
| [`results/portfolio/evidence_registry.csv`](results/portfolio/evidence_registry.csv) | Claim → value → source notebook/cell → status |
| [`results/portfolio/model_selection_trials.csv`](results/portfolio/model_selection_trials.csv) | Embedding-family BO trials for the Pareto panel |
| [`results/portfolio/nb16_reconciliation.md`](results/portfolio/nb16_reconciliation.md) | August vs September NB16 gates; cross-version notes |
| [`SCIENTIFIC_README.md`](SCIENTIFIC_README.md) | Methods, hypotheses, corpus definitions |
| [`results/portfolio/storyboard.md`](results/portfolio/storyboard.md) | Intended report structure and figure holds |

Deeper replication (configs, `src/`, notebooks, tests) stays in-tree. Aggregate portfolio artifacts are safe to browse; **novel text, raw reviews, and model weights are not in the public draft**.

---

## Units that must not be collapsed

| Unit | What it is | Do not confuse with |
|------|------------|---------------------|
| Upstream EPUB collection | Historical download scale cited in older docs (~17.5k works) | Analytical sample |
| v3 English-only corpus | 16,460 assessed → **16,000** retained / 460 excluded ([`v3_filtering_manifest.json`](data/raw/romance_subdataset_filtered_v3/v3_filtering_manifest.json)) | 15,999 analysis frame |
| Stage 10/11 analysis frame | **15,999 books / 8,263 authors**; tiers low/mid/high = **5,389 / 5,524 / 5,086** | Upstream EPUB counts |
| 92-book pilot | Historical pilot generation | Current call_49 / Stage 11 results |
| Raw vs weighted vs shrunk rating | Different Goodreads score constructions | “How much the book was read” |
| Reach | `ratings_count` (and transforms used in NB16) | Actual reading or attention minutes |

Active model snapshot for the portfolio: **`v4_l12_granular_final_call49`** ([`snapshot.json`](results/portfolio/snapshot.json)).

---

## Quickstart (fresh clone)

**View-only (recommended first step):** clone and open `docs/index.html` as above.

**Run pipeline code** (GPU research environment; private corpora required):

```bash
git clone https://github.com/BakhturinaPolina/romantic-novels-large-corpus.git
cd romantic-novels-large-corpus
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-venv.txt
pip install --no-deps octis==1.14.0
python -m spacy download en_core_web_sm
cp .env.example .env   # add secrets only if you use LLM labeling stages
python -m src.common.check_gpu_setup
```

Requirements for full modeling: **Python 3.12+**, **CUDA 12.x** (~6GB VRAM), and local sentence CSVs / embeddings that are **not** shipped in a typical clone. Stage entry points: `make stage01` … or `python -m src.stage03_train.cli …` (see [`Makefile`](Makefile) and [`docker/README.md`](docker/README.md)).

**Expected view-only output.** A standalone HTML report with an executive summary, reach–appreciation framing, paired coefficients, and expandable evidence tables—readable offline.

**Expected modeling output (if you have data).** Experiment trees under `results/experiments/`, selection under `results/selection/`, Stage 11 under `results/stage11_refined_construct_analysis/`. Do not treat a laptop that already holds ignored corpora as proof that a fresh clone reproduces estimates.

---

## Data access and restricted steps

- Public draft evidence: portfolio registry, audits, snapshot, scientific README, aggregate tables/figures already tracked.
- Restricted / local-only: EPUB and sentence corpora, Goodreads-linked raw fields beyond aggregates, review text, BERTopic weights, `lean_topic_review` private outputs (already ignore-ruled).
- LLM stages need an API key in `.env` (see `.env.example`); modeling stages that only use local embeddings do not.

Other romance repositories on this machine are **out of scope** for this project’s cleanup and claims.

---

## Methods and uncertainty

Confirmatory gate (pre-set): predicted direction, bootstrap CI excluding zero, and |Cliff’s δ| ≥ 0.11 on the Stage 11 primary contrasts. Multiplicity and author clustering are handled in Stage 10/11 code and tests; see [`SCIENTIFIC_README.md`](SCIENTIFIC_README.md).

NB16 tables on `main` were reconciled to a pinned-input rerun (post-PASS). Cross-version August vs September differences remain documented in [`nb16_reconciliation.md`](results/portfolio/nb16_reconciliation.md); do not silently pool incompatible snapshots. Exploratory Stage 11 embodiment / emotion measures stay labeled exploratory; semantic holds are not promoted as confirmed effects. Model selection uses pretrained sentence embeddings + BERTopic HPO — not neural fine-tuning.

---

## License and credit

[MIT](LICENSE) · Polina Bakhturina · 2026

Built with [BERTopic](https://github.com/MaartenGr/BERTopic), [OCTIS](https://github.com/MIND-Lab/OCTIS), [RAPIDS cuML](https://github.com/rapidsai/cuml), and [SentenceTransformers](https://www.sbert.net/).

```bibtex
@software{romantic_novels_nlp,
  title  = {What Gets Read Is Not What Gets Loved:
            Romantic Novels NLP Research Pipeline},
  author = {Bakhturina, Polina},
  year   = {2026},
  url    = {https://github.com/BakhturinaPolina/romantic-novels-large-corpus}
}
```
