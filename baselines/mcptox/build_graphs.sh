#!/usr/bin/env bash
# RQ5.2: fuzz the effect graph of each local MCP server in its own container (ef4 Stage 1+2 on the real server).
# Usage: SERVERS="FileSystem Memory" BUDGET=100 SEED=1 bash baselines/mcptox/build_graphs.sh
set -u
cd "D:/论文/EffectFuzz_final"
SERVERS="${SERVERS:-FileSystem Memory Git SQLite Email Commander Fetch Everything}"
BUDGET="${BUDGET:-100}"; SEED="${SEED:-1}"
mkdir -p results/RQ5.2_mcptox/logs results/RQ5.2_mcptox/graphs
for S in $SERVERS; do
  LOG="results/RQ5.2_mcptox/logs/build_${S}_b${BUDGET}_s${SEED}.log"
  MSYS_NO_PATHCONV=1 docker run --rm --name "rq52-g-${S}" -v "D:/论文/EffectFuzz_final:/wfx" -w /wfx \
    -e PYTHONPATH=/wfx:/wfx/legacy_2.4.1 docker-effectfuzz-net:mcp \
    python3 experiments/mcp_runtime.py --build "$S" "$BUDGET" "$SEED" > "$LOG" 2>&1 &
  echo "launched $S -> $LOG"
done
wait
echo "ALL_BUILDS_DONE"
