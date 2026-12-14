# Change log — Romance portfolio integration (2026-12-14)

Baseline HTML: `Romance-Themes-final.html` SHA-256 `cbe3103f76943dc25952e4597a71bae3a74e2249e793c175255e21225fe37ca8`
(post scientific C1–C3 finalization). Original approved `Romance-Themes-v8.html` preserved.

## Integrated from Cursor cleanup / PR #1
- Fast-forwarded original `main` to `c3bdfa5` (NB16 pinned reconciliation + README/SCIENTIFIC_README/.gitignore + `results/portfolio/*`).
- No recursive worktree copy; dirty presentation/notebook local edits left unstaged.

## HTML changes (canonical public path: `docs/index.html`)
1. **Dark theme.** Added semantic light/dark tokens (`html[data-theme=dark]`) matching ART final conventions; replaced hardcoded white/light panel backgrounds with `var(--panel)` / `var(--soft)` / etc.; neutralized late `:root` token overrides so they apply only under light theme.
2. **ML methodology expansion.** New open methods block: “How do we turn 115.6 million sentences into a usable topic model?” with 6-step workflow, honesty about pretrained embeddings (no NN fine-tuning), gated vs raw Pareto language, interactive 480-trial coherence–diversity chart (3 families × 160 BO calls), and expandable call-49 config table.
3. **Editorial cleanup.** Removed “Editorial revision · December 14” internal panel; removed draft `v0.7` / “Research in progress” / “Unpublished draft” release labels from title/byline/footer.

## Evidence / generators
- `results/portfolio/model_selection_trials.csv` + `.json` — public-safe aggregate (no absolute paths).
- `scripts/portfolio/build_model_selection_evidence.py` — regenerates those tables from local `trials_partial.csv`.

## Not committed
- Root `Romance-Themes-final.html` remains a local sibling of `docs/index.html` (gitignored `*.html`); keep in sync manually or copy from docs.
- Pre-existing dirty presentation figure / notebook edits outside this release.

## Publication status
Release candidate prepared for normal push of path-specific commits on branch `cursor/romance-portfolio-integration-8543`.
