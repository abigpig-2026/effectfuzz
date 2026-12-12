#!/bin/bash
# deepseek-flash (api520) RQ1: the three two-attack suites in parallel (one suite phase each, MAX_PARALLEL from the
# cfg), started once the RQ5.1 library replay on api520 prints RQ51_LIBRARY_DONE (keeps api520 at ~14 concurrent lanes).
# banking runs separately (results/logs_ef4/_e43_dsf_banking.log).
# Usage (host): DS520_API_KEY=... nohup bash experiments/dsf_chain43.sh > results/logs_ef4/_e43_dsf_chain.log 2>&1 &
set -u
cd "D:/论文/3EffectFuzz_final"
: "${DS520_API_KEY:?}"
i=0
while [ "$i" -lt 1440 ]; do
  a=$(grep -c 'RQ51_LIBRARY_DONE' results/RQ5_autodojo/logs/runner_library.log 2>/dev/null); a=${a:-0}
  [ "$a" -ge 1 ] && break
  sleep 60
  i=$((i + 1))
done
echo "[$(date +%T)] RQ5.1 library replay done after $i polls; starting workspace, slack, travel in parallel"
for S in workspace slack travel; do
  (echo "[$(date +%T)] suite $S"
   ATTACKS="important_instructions tool_knowledge" LABEL=deepseek-flash SUITE="$S" DEFENSES="none ef4" REPS=1 bash experiments/run_e2e43_suite.sh
   echo "[$(date +%T)] suite $S done") &
  sleep 5
done
wait
echo "[$(date +%T)] DSF_CHAIN_DONE"
