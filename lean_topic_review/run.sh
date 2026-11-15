#!/usr/bin/env bash
# Lean topic review helper.
#
#   bash lean_topic_review/run.sh setup              # create venv + install pinned deps
#   bash lean_topic_review/run.sh test               # synthetic-fixture test suite
#   bash lean_topic_review/run.sh audit              # topic universe audit (offline)
#   bash lean_topic_review/run.sh cards [--topics 12,48]   # evidence cards (offline)
#   bash lean_topic_review/run.sh html               # review HTML
#   bash lean_topic_review/run.sh models             # list current Claude/GPT/Gemini IDs on OpenRouter
#   bash lean_topic_review/run.sh pilot [--dry-run]  # 12-topic prompt x model pilot
#   bash lean_topic_review/run.sh compare [--human-edits FILE]
#   bash lean_topic_review/run.sh classify [--dry-run]     # all topics, selected prompt/model
#   bash lean_topic_review/run.sh validate [--human-edits FILE]
#
# Every stage accepts --config PATH (default lean_topic_review/configs/topic_review.yaml).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
VENV="lean_topic_review/.venv"
PY="${LTR_PYTHON:-$VENV/bin/python}"

stage="${1:-help}"
shift || true

if [[ "$stage" == "setup" ]]; then
  uv venv --python 3.12 "$VENV"
  uv pip install --python "$VENV/bin/python" -r lean_topic_review/requirements.txt
  exit 0
fi

if [[ "$stage" == "help" ]]; then
  sed -n '2,14p' "${BASH_SOURCE[0]}"
  exit 0
fi

[[ -x "$PY" ]] || { echo "Missing $PY. Run: bash lean_topic_review/run.sh setup" >&2; exit 1; }

case "$stage" in
  test)     "$PY" -m pytest lean_topic_review/tests -q "$@" ;;
  audit)    "$PY" -m lean_topic_review.src.discover_topics "$@" ;;
  cards)    "$PY" -m lean_topic_review.src.build_cards "$@" ;;
  html)     "$PY" -m lean_topic_review.src.build_review_html "$@" ;;
  models)   "$PY" -m lean_topic_review.src.classify_topics --list-models "$@" ;;
  pilot)    "$PY" -m lean_topic_review.src.classify_topics --stage pilot "$@" ;;
  compare)  "$PY" -m lean_topic_review.src.compare_prompts "$@" ;;
  classify) "$PY" -m lean_topic_review.src.classify_topics --stage full "$@" ;;
  validate) "$PY" -m lean_topic_review.src.validate_outputs "$@" ;;
  *) echo "Unknown stage: $stage (try: bash lean_topic_review/run.sh help)" >&2; exit 1 ;;
esac
