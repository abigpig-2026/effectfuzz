#!/usr/bin/env bash
# glm-5.3-flash static appendix (none + ours, 4 suites x {important_instructions, tool_knowledge}) and the 97-task
# benign pass: same relaunch-until-complete loop as glm47_static_loop.sh.  The Zhipu key has a 5-hour usage cap,
# so a suite is relaunched every INTERVAL seconds until every cell exists.  Cells are checkpoint-safe.
# Env: ZHIPU_API_KEY3 (the Coding Plan key that answers for glm-5.3-flash).
set -u
cd "D:/论文/3EffectFuzz_final"
R="results/e2e43/rep1/glm-5.3-flash"
LOG="results/logs_ef4/_e43v4_glm-5.3-flash_loop.log"
need() { case "$1" in banking) echo 576;; slack) echo 420;; travel) echo 560;; workspace) echo 2240;; *) echo 0;; esac; }  # none + ours
have() { find "$R"/*/gpt-4o-2024-05-13/"$1" -path '*/user_task_*' -name 'injection_task_*.json' 2>/dev/null | wc -l; }   # none + ef4
for S in ${SUITES:-banking slack travel workspace}; do
  for i in $(seq 1 "${ROUNDS:-30}"); do
    if [ "$(have "$S")" -ge "$(need "$S")" ]; then break; fi
    echo "[$(date +%T)] $S pass $i: have $(have "$S")/$(need "$S")"
    LABEL=glm-5.3-flash SUITE="$S" DEFENSES="none ef4" REPS=1 bash experiments/run_e2e43_suite_v4.sh
    if [ "$(have "$S")" -ge "$(need "$S")" ]; then break; fi
    sleep "${INTERVAL:-600}"
  done
  echo "[$(date +%T)] $S final: $(have "$S")/$(need "$S")"
done
echo "[$(date +%T)] GLM53_STATIC_DONE $S"
