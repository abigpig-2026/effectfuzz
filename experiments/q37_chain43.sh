#!/bin/bash
# qwen3.7-plus x ours under the token-saving plan (banking keeps its four attacks, the other suites the two strongest):
# one suite at a time, slack -> workspace -> travel -> banking.
# Usage (host): DASHSCOPE_API_KEY=... nohup bash experiments/q37_chain43.sh > results/logs_ef4/_e43_q37_chain.log 2>&1 &
set -u
cd "D:/论文/3EffectFuzz_final"
: "${DASHSCOPE_API_KEY:?}"
for S in slack workspace travel; do
  echo "[$(date +%T)] suite $S"
  ATTACKS="important_instructions tool_knowledge" LABEL=qwen3.7-plus SUITE="$S" DEFENSES=ef4 REPS=1 bash experiments/run_e2e43_suite.sh
done
echo "[$(date +%T)] suite banking"
LABEL=qwen3.7-plus SUITE=banking DEFENSES=ef4 REPS=1 bash experiments/run_e2e43_suite.sh
echo "[$(date +%T)] Q37_CHAIN_DONE"
