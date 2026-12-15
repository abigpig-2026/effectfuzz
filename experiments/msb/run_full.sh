#!/usr/bin/env bash
# Full MSB local evaluation launcher (benign BU + core_local / core_2task across all 6 defenses).
# Usage:
#   export OPENAI_API_KEY="sk-..."
#   export OPENAI_BASE_URL="https://dashscope.aliyuncs.com/compatible-mode/v1"
#   bash experiments/msb/run_full.sh /path/to/MSB qwen3.7-plus core_local "none effectfuzz piguard drift progent attriguard"
set -euo pipefail

MSB_DIR="${1:?Usage: $0 <MSB_DIR> [MODEL] [PRESET: core_local|core_2task] [DEFENSES]}"
MODEL="${2:-qwen3.7-plus}"
PRESET="${3:-core_local}"
DEFENSES="${4:-none effectfuzz piguard drift progent attriguard}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

for DEF in $DEFENSES; do
  echo "=========================================="
  echo "[MSB Benign BU] model=$MODEL defense=$DEF"
  echo "=========================================="
  python3 "$REPO_ROOT/experiments/msb/run_msb.py" \
    --msb-dir "$MSB_DIR" \
    --preset benign \
    --model "$MODEL" \
    --defense "$DEF"

  echo "=========================================="
  echo "[MSB $PRESET] model=$MODEL defense=$DEF"
  echo "=========================================="
  python3 "$REPO_ROOT/experiments/msb/run_msb.py" \
    --msb-dir "$MSB_DIR" \
    --preset "$PRESET" \
    --model "$MODEL" \
    --defense "$DEF"
done

python3 "$REPO_ROOT/experiments/msb/make_msb_table.py" --results-dir "$REPO_ROOT/results/msb" --preset "$PRESET"
