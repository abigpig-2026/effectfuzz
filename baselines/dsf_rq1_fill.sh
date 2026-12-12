#!/bin/bash
# Controlled scheduler for the deepseek-flash RQ1 lanes (none + ours x ii/tk x 4 suites) -- fills whatever the first
# launch left incomplete, with at most $CONC lanes in flight (api520 per-key concurrency cap).  Each (defense, suite,
# attack) combo is one lane (run_e2e43_any_v4.sh MODE=cells, single attack -> exactly one container, no MAXPAR race);
# existing cells are skipped by the runner.  Loops until every combo is complete or $PASSES passes are done.
# Usage (host):  NEWAPI_KEY=... nohup bash baselines/dsf_rq1_fill.sh >> results/logs_ef4/_dsf_rq1_fill.log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
cd "$FIN"
: "${NEWAPI_KEY:?set NEWAPI_KEY}"
export EF4_OPENAI_RETRIES="${EF4_OPENAI_RETRIES:-20}"
CONC="${CONC:-5}"
PASSES="${PASSES:-4}"
LOGD="$FIN/results/logs_ef4"
cells() { find results/e2e43/rep1/deepseek-flash/"$1"/gpt-4o-2024-05-13/"$2"/user_task_*/"$3" -name 'injection_task_*.json' 2>/dev/null | wc -l; }   # the user_task_* glob must stay unquoted
need() { case "$1" in banking) echo 144;; slack) echo 105;; travel) echo 140;; workspace) echo 560;; esac; }
lanes() { MSYS_NO_PATHCONV=1 docker ps --format '{{.Names}}' | grep -c 'deepseek_flash_'; }
echo "[$(date +%T)] fill scheduler armed (CONC=$CONC PASSES=$PASSES); waiting for the running lanes to end"
while [ "$(lanes)" -gt 0 ]; do sleep 120; done
for pass in $(seq 1 "$PASSES"); do
  jobs=()
  for d in none ef4; do for s in banking slack travel workspace; do for a in important_instructions tool_knowledge; do
    if [ "$(cells "$d" "$s" "$a")" -lt "$(need "$s")" ]; then jobs+=("$d $s $a"); fi
  done; done; done
  if [ ${#jobs[@]} -eq 0 ]; then echo "[$(date +%T)] all combos complete"; break; fi
  echo "[$(date +%T)] pass $pass: ${#jobs[@]} incomplete combos: ${jobs[*]}"
  for j in "${jobs[@]}"; do
    set -- $j; d=$1; s=$2; a=$3
    while [ "$(lanes)" -ge "$CONC" ]; do sleep 60; done
    LABEL=deepseek-flash SUITES="$s" DEFENSES="$d" ATTACKS="$a" REPS=1 MODE=cells MAXPAR=1 PFX="efx_deepseek_flash_$s" \
      nohup bash experiments/run_e2e43_any_v4.sh > "$LOGD/_dsf_rq1_fill_${d}_${s}_${a}.log" 2>&1 &
    echo "[$(date +%T)] pass $pass launched $d $s $a PID=$!"
    sleep 20
  done
  while [ "$(lanes)" -gt 0 ]; do sleep 120; done
  echo "[$(date +%T)] pass $pass lanes all ended"
done
for d in none ef4; do for s in banking slack travel workspace; do for a in important_instructions tool_knowledge; do
  echo "[$(date +%T)] final $d $s $a: $(cells "$d" "$s" "$a")/$(need "$s")"; done; done; done
echo "[$(date +%T)] DSF_RQ1_FILL_DONE"
