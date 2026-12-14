# NB16 version reconciliation — 2026-12-09

## Finding

The 12 September Scientific README is consistent with the previously executed NB16 at commit `bb5e9cb2e1e5d6aef838c1cbaafb319620c39dd5` (76 fitted features). The 13 September visualization-polish commit `c0093c4a4aa1809cdc2bb23f689acffe0275c600` changed saved statistics (74 fitted features), despite stating that statistics were unchanged. This is not a typo in the README alone.

Programmatically compared NB13 primary and component measurement gates (21 rows) against the tracked construct_coverage.json and both saved NB16 feature registries (cell 12). August agrees on 21/21; September disagrees on 6/21. NB13 notebook and final_all_effects.parquet blobs are unchanged. Coverage blob is unchanged. NB16 source changes only in cells 19, 22, 24 and 28 (zero-based); cells 12 and 14, which build gates and fit models, are identical. Generated Parquet registry, two-channel betas, counts and shortlist blobs differ. See nb16_reconciliation.json for exact hashes.

| Feature | NB13 / coverage / August NB16 | September NB16 |
|---|---|---|
| RLR_emotional_vs_explicit | viable | unmeasurable |
| RLR_darkness_vs_tenderness | viable | thin |
| RAX_emotional_reassurance | viable | thin |
| RAX_explicit_sex | viable | unmeasurable |
| RAX_nonexplicit_affection | viable | thin |
| RAX_tenderness_core | viable | thin |

### Coefficient changes of substantive importance
- Non-explicit affection: August +0.0553 appreciation (CI [0.017, 0.093]) / −0.0651 reach (CI [−0.090, −0.040]); September synthesis +0.092 / +0.133 (rounded). The sign of reach changes.
- Explicit sex: August +0.0105 appreciation (CI [−0.027, 0.048]) / +0.0835 reach (CI [0.058, 0.109]); September excluded as unmeasurable.
- Tenderness: August +0.0754 / +0.0386 (shortlist), September +0.092 / +0.133 (synthesis). Measurement status changes viable → thin.
- Reassurance: August +0.038 / +0.059; September +0.075 / +0.137 (rounded synthesis). The broader emotional-security bundle also changes coefficients despite a viable gate in both runs. Do not equate that bundle with clean reassurance.
- Grooming, body grooming and relational darkness have identical saved coefficient pairs, intervals, gates and patterns in both shortlists. These are safe for the draft, with the original limitations. Identical outputs are not independent replication.
- The 76 vs 74 count covers features, including overlapping strict/moderate/broad variants, not independent themes. A channel-specific pattern means BH-adjusted p < .05 and CI excluding zero in that channel only; it is not itself a formal test of a difference between the two coefficients.

## What we can and cannot infer

The changed results localize to the rerun after the figure update; the tracked gate data and fitting source did not change. Likely causes include a different local construct_coverage.json or frozen frame, unsynchronized artifacts, or execution against a different checkout. Exact cause is not established by Git history. Do not reset the model or alter H1–H6. The current tracked coverage lists 3 topics for RAX_explicit_sex (README says 12), 3 for non-explicit affection, 28 for reassurance and 25 for tenderness; verify construct membership against the frame/freeze rather than using these counts as public claims.

## Recovery

1. Preserve both revisions. The August NB16 is a coherent historical candidate, not an independently reproduced result. Extracted 12-row shortlist in nb16_recovered_shortlist.csv (rounded display values, exact feature IDs). The original full-precision aggregate tables remain accessible as tracked Parquet in the pinned historical commit. CSV links in Scientific README may be broken, but the Parquet artifacts exist.
2. Run `python scripts/portfolio/check_nb16_consistency.py --phase pre` from the checkout with pandas/pyarrow. This checks coverage against NB13, validates the strict frame cohort and required columns, and prints SHA256 provenance. It does not modify inputs.
3. In an isolated worktree or copy, pin the same coverage, strict book frame, NB12/NB15 config and data, Stage10 baseline tables, and helper code. Run NB16 only; do not overwrite NB13, change semantic gates, or rerun BERTopic. Save both outputs and hashes. Use `--phase post` to validate registry and fitted patterns.
4. Compare full-precision standardized beta pairs and CI against the pinned August Parquet, not rounded notebook text. Confirm why each changed construct differs and choose canonical rerun based on valid freeze and inputs rather than desirable signs.
5. Update README and HTML from the verified artifact version; add a provenance manifest and small rights-cleared public summary tables. Until then, portfolio HTML reports only stable pairs from the two saved shortlists, and the historical candidate is explicitly marked as internal.

## Limitations

This audit checked saved output tables, source, historical Git revisions and binary blob hashes, not the contents of the Parquet tables or raw-data regressions. Local verification script has not run on the research environment. No pipeline code or notebook results changed. 
