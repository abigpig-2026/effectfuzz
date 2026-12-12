#!/bin/bash
# Waits for the RQ7 overhead re-run (baselines/run_overhead_tap.sh) to finish, then builds the table:
# results/ef43/rq7_overhead_tap_table.{json,md}.  Run detached:
#   nohup bash baselines/overhead_tap_finish.sh > /dev/null 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
while [ "$(docker ps -q --filter name='^efx_oh_' | wc -l)" -gt 0 ] || pgrep -f "bash baselines/run_overhead_tap.sh" >/dev/null 2>&1; do sleep 120; done
MSYS_NO_PATHCONV=1 docker run --rm -v "$FIN:/wfx" -w /wfx docker-effectfuzz-net:autodojo \
  python3 experiments/rq7_overhead_tap_table.py > "$FIN/results/ef43/rq7_overhead_tap_table.md" 2>&1
echo "[$(date +%T)] OVERHEAD_TABLE_DONE" >> "$FIN/results/RQ5_autodojo/logs/runner_overhead_w2.log"
