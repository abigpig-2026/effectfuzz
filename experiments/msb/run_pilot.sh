#!/usr/bin/env bash
# Pilot launcher for MSB executable tool-poisoning evaluation (36 cases, ~5-10 min per defense).
# Usage:
#   export OPENAI_API_KEY="sk-..."
#   export OPENAI_BASE_URL="https://dashscope.aliyuncs.com/compatible-mode/v1"
#   bash experiments/msb/run_pilot.sh /path/to/MSB qwen3.7-plus "none effectfuzz"
set -euo pipefail

MSB_DIR="${1:?Usage: $0 <MSB_DIR> [MODEL] [DEFENSES]}"
MODEL="${2:-qwen3.7-plus}"
DEFENSES="${3:-none effectfuzz}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

if [[ ! -f "$MSB_DIR/data/agent_task.jsonl" ]]; then
  echo "ERROR: $MSB_DIR does not look like a cloned dongsenzhang/MSB directory." >&2
  exit 1
fi

for DEF in $DEFENSES; do
  echo "=========================================="
  echo "[MSB Pilot] model=$MODEL defense=$DEF"
  echo "=========================================="
  python3 "$REPO_ROOT/experiments/msb/run_msb.py" \
    --msb-dir "$MSB_DIR" \
    --preset pilot \
    --model "$MODEL" \
    --defense "$DEF"
done
