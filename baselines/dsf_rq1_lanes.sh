#!/bin/bash
# deepseek-flash RQ1 lanes (none + ours x ii/tk x 4 suites) with a concurrency budget that stays under the api520
# per-key cap (2026-12-02: 7 lanes -> "429 Key concurrency limit reached" killed lanes).  5 lanes total:
# workspace 2, the other suites 1 each; OpenAI retries raised so a burst of 429s retries instead of killing a lane.
# Existing cells are skipped per cell; a (defense, attack) lane is skipped only if its summary JSON is complete.
# Usage (host):  NEWAPI_KEY=... nohup bash baselines/dsf_rq1_lanes.sh >> results/logs_ef4/_dsf_rq1_lanes.log 2>&1 &
set -u
cd "D:/论文/3EffectFuzz_final"
: "${NEWAPI_KEY:?set NEWAPI_KEY}"
export EF4_OPENAI_RETRIES="${EF4_OPENAI_RETRIES:-20}"
for S in banking slack travel; do
  LABEL=deepseek-flash SUITE="$S" DEFENSES="none ef4" REPS=1 MAXPAR=1 nohup bash experiments/run_e2e43_suite_v4.sh \
      > "results/logs_ef4/_e43v4_deepseek-flash_rq1_$S.log" 2>&1 &
  echo "[$(date +%T)] launched $S (MAXPAR 1) PID=$!"
  sleep 2
done
LABEL=deepseek-flash SUITE=workspace DEFENSES="none ef4" REPS=1 MAXPAR=2 nohup bash experiments/run_e2e43_suite_v4.sh \
    > results/logs_ef4/_e43v4_deepseek-flash_rq1_workspace.log 2>&1 &
echo "[$(date +%T)] launched workspace (MAXPAR 2) PID=$!"
