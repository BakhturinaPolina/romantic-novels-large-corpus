# Portfolio report storyboard — draft v0.1

Goal: one English, standalone HTML report, suitable for research applications. Lead with scientific question and findings; make the engineering contribution inspectable. Only checked NB13/16 results enter current HTML; documentation-only and conflicting claims remain in the registry.

| Section | Narrative question | Evidence / visual | Status |
|---|---|---|---|
| 1. Inside the corpus | What was analysed? | NB13 frame and rating-tier counts; add manifest-based cohort flow | Partial |
| 2. Popularity is not appreciation | Why separate the outcomes? | NB16 cell 6 correlation; cell 24 residual quadrant counts | Ready |
| 3. What differs between the channels? | Can a theme have opposite associations? | NB16 cell 32 grooming paired coefficients + CIs; raw sensitivity cell 30 | Ready for single example |
| 4. Six hypotheses, no simple answers | What survived semantic refinement? | NB13 cells 6/17 before-after verdict table; primary forest | Ready |
| 5. A topic is not yet a literary concept | Why did the hypotheses change? | NB13 cell 9 component contrasts and measurement gate; add validated example from NB01–06 | Partial |
| 6. Explore topics | What can a reviewer inspect? | lean_topic_review pipeline; synthetic/cleared examples only; separate pending human validation | Planned |
| 7. Behind the analysis | How was it built and how far can claims go? | Corpus design, GPU pipeline, hard assignment, compositionality, author-cluster inference; verify held-out results | Partial |

## Figure inventory (embedded PNG confirmed in executed notebook; standalone output files not verified)
- NB13 cell 7: primary_h1_h6_forest.png (preferred, reproduce from verified data)
- NB16 cell 7: 01_two_channels_overview.png (preferred, verify annotations)
- NB16 cell 24: 05_residual_quadrant_theme_heatmap.png (optional; draft uses quadrant counts instead)
- NB16 cell 16: 03_refined_quality_reach_dumbbell.png (hold until reconciliation; use single checked grooming contrast)
- NB16 cell 19: 06_stage10_stage11_refinement_comparison.png (hold pending registry check)
- NB16 cell 30: 08_quality_measure_sensitivity.png (candidate; crop or rebuild for headline grooming)
- NB16 cell 28: 07_richness_quality_vs_reach.png (optional, exploratory)
- NB16 cell 15: 02_refined_quality_reach_quadrant.png (hold pending reconciliation)

Presentation v2 / presentation_suite: commits confirm existence, but individual asset paths and rendered quality not yet verified. No copied images or unpublished excerpts in first draft.

## Implementation
One offline HTML file (inline CSS, SVG or native HTML charts, no network dependencies). Source links point to pinned source snapshot; use relative links only for tracked resources. Mobile-first, accessible tables, no red/green-only encoding, distinct uncertainty and measurement labels. Draft branch, no Pages activation yet. Main README changes after reconciliation. No duplicate HTML reports.

## Version reconciliation update

The August NB16 shortlist has been recovered from the pinned 12 September commit (same notebook as 31 August). Nine shortlist rows agree exactly at displayed precision with September. The draft uses grooming, felt body, looked-at body and relational darkness; do not publish the historical affection, explicit-sex or tenderness channel coefficients until a controlled rerun. See nb16_reconciliation.md and nb16_recovered_shortlist.csv. No change to NB13 H1–H6 verdicts.

## NB14–15 content audit update

Add three linked narrative units: emotion functions (mixed E5 as construct-validity example), relative felt/looked body (qualified exploratory finding), and diversity at topic versus taxonomy resolution (stable cross-version evidence; raw/equal-budget/adjusted distinction). Social support as a semantic hold, not a confirmed substantive finding. Keep NB16 stable two-channel evidence separate from NB15 tier contrasts. See nb14_nb15_content_audit.md.

## Editorial revision v0.2

The standalone report now starts with an executive summary, then Part I (corpus, two outcomes, stable paired coefficients) and Part II (theory-to-construct refinement, component effects, embodiment, emotion, diversity, engineering). All plots are inline HTML/CSS and generated from existing registered values, with exact tables in expandable sections. The source index links to pinned notebooks; the audit files remain separate. The language-filtering manifest now supports 16,460 assessed / 16,000 retained; NB13 supports 15,999 analysed. NB00 and README disagree about the final exclusion reason, so it is not asserted. NB00 metadata (16,000 frame) is explicitly labelled as distinct from the final analysis. No new model execution, new annotation, or canonical result selection.

Static HTML checks: {"bytes":58843,"unique_ids":true,"anchors_resolved":true,"figures":9,"figures_closed":9,"forest_rows":33,"details":7,"details_closed":7,"no_remote_runtime":true,"no_placeholder":true,"body_closed":true}. Browser rendering and screen-reader testing are still pending. Draft status remains explicit; no GitHub Pages or main merge.
