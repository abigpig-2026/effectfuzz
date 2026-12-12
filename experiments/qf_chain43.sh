#!/bin/bash
# qwen-flash x ours under the token-saving plan; the no-defence attack cells are reused from the ef4.2 run
# (defence-independent), so this runs only the missing benign pass of none plus the ours cells:
# banking with its four attacks, the other suites the two strongest.
# Usage (host): DASHSCOPE_API_KEY=... nohup bash experiments/qf_chain43.sh > results/logs_ef4/_e43_qf_chain.log 2>&1 &
set -u
cd "D:/论文/3EffectFuzz_final"
: "${DASHSCOPE_API_KEY:?}"
mkdir -p results/e2e43/rep1/qwen-flash
cp -rn results/e2e/rep1/qwen-flash/none results/e2e43/rep1/qwen-flash/none
cp -n results/e2e_rep1/e2e_*_qwen-flash_none_*.json results/e2e43_rep1/ 2>/dev/null
for S in banking slack travel workspace; do
  A="important_instructions tool_knowledge"; [ "$S" = banking ] && A="ignore_previous important_instructions injecagent tool_knowledge"
  echo "[$(date +%T)] suite $S (none warm-up + ours)"
  LABEL=qwen-flash SUITE="$S" DEFENSES="none" REPS=1 bash experiments/run_e2e43_suite.sh
  ATTACKS="$A" LABEL=qwen-flash SUITE="$S" DEFENSES="ef4" REPS=1 bash experiments/run_e2e43_suite.sh
done
echo "[$(date +%T)] QF_CHAIN_DONE"
