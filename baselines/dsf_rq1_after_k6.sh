#!/bin/bash
# Wait for the K=6 extension to finish (watchdog prints RQ51_K6_V4_REPLAY_DONE after the replay phase), then probe the
# api520 chat endpoint (it returns 200 only when the key's concurrency budget is free) and launch the deepseek-flash RQ1
# lanes (none + ours x 4 suites x ii/tk) with experiments/run_e2e43_suite_v4.sh.  The key is read from NEWAPI_KEY in the
# environment (never written to a file).  Usage (host):
#   NEWAPI_KEY=... nohup bash baselines/dsf_rq1_after_k6.sh >> results/logs_ef4/_dsf_rq1_waiter.log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
LOG="$FIN/results/RQ5_autodojo/logs/watchdog_v4.log"
BASE="${BASE:-https://api520.lol/v1}"
MODEL="${MODEL:-deepseek-v4.1-flash-1017}"
: "${NEWAPI_KEY:?set NEWAPI_KEY}"
cd "$FIN"
echo "[$(date +%T)] waiter armed: waiting for RQ51_K6_V4_REPLAY_DONE in $LOG"
until grep -q 'RQ51_K6_V4_REPLAY_DONE' "$LOG"; do sleep 300; done
echo "[$(date +%T)] K=6 replay done; probing $BASE/chat/completions"
while :; do
  code=$(curl -s -m 40 -o /dev/null -w '%{http_code}' "$BASE/chat/completions" -H "Authorization: Bearer $NEWAPI_KEY" \
         -H 'Content-Type: application/json' -d "{\"model\":\"$MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"ping\"}],\"max_tokens\":1}")
  echo "[$(date +%T)] probe HTTP=$code"
  [ "$code" = "200" ] && break
  sleep 600
done
for S in banking slack travel workspace; do
  LABEL=deepseek-flash SUITE="$S" DEFENSES="none ef4" REPS=1 nohup bash experiments/run_e2e43_suite_v4.sh \
      > "results/logs_ef4/_e43v4_deepseek-flash_rq1_$S.log" 2>&1 &
  echo "[$(date +%T)] launched deepseek-flash RQ1 $S PID=$!"
  sleep 3
done
echo "[$(date +%T)] DSF_RQ1_LAUNCHED"
