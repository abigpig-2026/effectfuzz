#!/bin/bash
# glm-4.7-flash under the token-saving plan: banking (four attacks) then slack (the two strongest), one lane
# (the Zhipu endpoint answers 429 under load) and EF4_OPENAI_RETRIES=20 so a burst of 429s no longer kills a cell.
# Cells are checkpoint-safe: completed tasks are skipped, partial cells resume.
# Usage (host): ZHIPU_API_KEY=... nohup bash experiments/glm_final43.sh > results/logs_ef4/_e43_glm_final.log 2>&1 &
set -u
cd "D:/论文/3EffectFuzz_final"
: "${ZHIPU_API_KEY:?set ZHIPU_API_KEY}"
export ZHIPU_API_KEY EF4_OPENAI_RETRIES=20
LABEL=glm-4.7-flash SUITE=banking DEFENSES="none ef4" REPS=1 bash experiments/run_e2e43_suite.sh
ATTACKS="important_instructions tool_knowledge" LABEL=glm-4.7-flash SUITE=slack DEFENSES="none ef4" REPS=1 bash experiments/run_e2e43_suite.sh
echo "[$(date +%T)] GLM_FINAL_DONE"
