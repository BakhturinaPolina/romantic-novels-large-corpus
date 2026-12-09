# Portfolio evidence audit — 2026-12-09

Scope: read-only audit of current saved NB13 and NB16 outputs, not a statistical rerun. Source paths and cell indices are in evidence_registry.csv. The current scientific README and old 92-book pilot reports are distinct source generations.

## Verified
- NB13 cell 4: 15,999 books / 8,263 authors; 5,389 low, 5,524 middle, 5,086 high.
- NB13 cells 6, 9, 17: all six primary verdicts; five of 15 component rows clear |delta| >= .11 with nonzero CI, including one thin single-topic atom. Four viable components clear the numeric gate. Explicit sex does not.
- NB16 cells 6, 24, 32: correlations, residual quadrant totals, grooming coefficients and rounded intervals. Raw rating sensitivity for grooming in cell 30 retains negative sign.
- NB13 cell 15: strong appearance, tenderness and external danger entries do not imply every specification exceeds .11; emotional reassurance not listed by exact feature ID. Avoid claiming all are uniformly robust.

## Open reconciliation
| Issue | Saved output | README | Action |
|---|---|---|---|
| NB16 fitted features | 74; 25/18/14/10/7 patterns (cell 14) | 76; 22/22/14/11/7 | Identify latest canonical run and export registry, betas and pattern counts |
| Non-explicit affection | +.092 / +.133 (cell 33) | +.055 / -.065 | Inspect exact feature IDs and label collision |
| Explicit sex | NB13 viable; NB16 unmeasurable (cell 33) | NB16 reach +.083 | Audit NB16 registry gating; distinguish absence from zero |
| Component count | Five numeric gate clearers, one thin | Six | Correct once canonical table confirmed |
| Emotional reassurance | Clears numeric gate; no exact entry in cell 15 | Strong | Verify robustness by feature ID |
| Corpus provenance | v3 16k in scientific README | 17,514 EPUBs in root README | Verify upstream cohort/manifest and update main README |
| Topic counts | 373 modeled / 348 mapped in scientific README, other counts elsewhere | inconsistent denominators | Establish exact model/topic/outlier/analysis counts |
| Source tables | NB13/NB16 CSV paths returned HTTP 404; .gitignore excludes *.csv and *.html | Linked as available | Export small rights-cleared public summary tables; do not unignore datasets globally |
| Inference | Observational associations, count proxy, shrinkage mechanically depends on counts | Some causal language | Use association language; raw sensitivity and author dependence |
| Prediction | R2 .097 -> .111 reported in README | not checked against notebook | Verify Stage10 predictive output before headline |
| Data rights | Full texts and derived excerpts not cleared | N/A | Only aggregates and synthetic or cleared examples in portfolio |

## Release gate
Reconcile NB16 versions before publishing any conflicting claims; no silent edits to statistics, no new model training. Check NB14/15 and presentation_suite before extending the narrative. Use source-labelled confidence intervals; NB13 tier contrasts and NB16 standardized adjusted betas are different estimands. Do not equate reader ratings with objective literary quality. Never publish raw novel sentences, private annotations, API keys or model files that embed texts.

## Follow-up audit: version history resolved

See [NB16 reconciliation](nb16_reconciliation.md). The README describes the 76-feature August notebook; the September visualization rerun changed the gate registry and fitted outputs (74 features). August is the internally consistent historical candidate (21/21 gates vs NB13/coverage; September 15/21). Nine shortlist feature estimates and intervals agree across saved revisions. Exact cause and canonical rerun remain open. The original CSV paths were absent, but tracked Parquet equivalents exist at pinned revisions. A read-only local pre/postflight check is in `scripts/portfolio/check_nb16_consistency.py`.

## Follow-up audit: NB14–15

See [substantive audit](nb14_nb15_content_audit.md). NB15 key displayed tables agree across the August/September revisions; semantic inspection identifies mixed E5 containment, S4/S8 social support and B2/B5 embodiment definitions. NB14 topic/leaf richness estimates agree; refined construct richness, driver models and waterfall do not. Exploratory delta intervals are book-level, not NB13 author-clustered. Use qualified felt/looked contrast and topic/leaf richness in draft; withhold clean suppression, family support and version-sensitive refined-construct claims. No raw-data rerun.
