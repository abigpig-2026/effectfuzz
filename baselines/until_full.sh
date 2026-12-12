#!/bin/bash
# Relaunch a checkpoint-safe launcher until a column is complete.  Zhipu's Coding Plan key has a 5-hour usage
# cap: a launcher's own passes run out while the cap is in force and it exits ("DONE") with cells missing, so the
# column is simply relaunched every INTERVAL seconds until NEED cell files exist under DIR.
# Usage (host): DIR=results/RQ5_autodojo/library/attriguard/glm-5.3-flash NEED=389 [INTERVAL=1200] [ROUNDS=40] \
#   <launcher env...> nohup bash baselines/until_full.sh baselines/run_rq51_library_m.sh >> <log> 2>&1 &
set -u
DIR="${DIR:?column directory}"
NEED="${NEED:?number of cells}"
INTERVAL="${INTERVAL:-1200}"
ROUNDS="${ROUNDS:-40}"
cd "D:/论文/3EffectFuzz_final"
have() { find "$DIR" -name 'injection_task_*.json' 2>/dev/null | wc -l; }
for i in $(seq 1 "$ROUNDS"); do
  if [ "$(have)" -ge "$NEED" ]; then break; fi
  echo "[$(date +%T)] round $i: have $(have)/$NEED -> $1"
  bash "$@"
  if [ "$(have)" -ge "$NEED" ]; then break; fi
  sleep "$INTERVAL"
done
echo "[$(date +%T)] UNTIL_FULL_EXIT $(have)/$NEED $DIR"
