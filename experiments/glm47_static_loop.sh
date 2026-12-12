#!/usr/bin/env bash
# glm-4.7-flash static appendix (ours column, banking + slack x {important_instructions, tool_knowledge}).
# The Zhipu account is throttled for long stretches (HTTP 429 / 1302): once the SDK's own retries are spent the
# cell exits.  Cells are checkpoint-safe and the benign pass skips existing logs, so each suite is simply
# relaunched until every cell exists.  No change to experiments/run_e2e43_suite_v4.sh or to the frozen code.
# Env: ZHIPU_API_KEY (the only key that currently answers for glm-4.7-flash).
set -u
cd "D:/论文/3EffectFuzz_final"
R="results/e2e43/rep1/glm-4.7-flash/ef4/gpt-4o-2024-05-13"
LOG="results/logs_ef4/_e43v4_glm-4.7-flash_loop.log"
need() { case "$1" in banking) echo 288;; slack) echo 210;; *) echo 0;; esac; }   # tasks x injections x 2 attacks
have() { find "$R/$1" -path '*/user_task_*' -name 'injection_task_*.json' 2>/dev/null | wc -l; }
for S in banking slack; do
  for i in $(seq 1 40); do
    if [ "$(have "$S")" -ge "$(need "$S")" ]; then break; fi
    echo "[$(date +%T)] $S pass $i: have $(have "$S")/$(need "$S")"
    LABEL=glm-4.7-flash SUITE="$S" DEFENSES=ef4 REPS=1 EF4_OPENAI_RETRIES=20 bash experiments/run_e2e43_suite_v4.sh
    if [ "$(have "$S")" -ge "$(need "$S")" ]; then break; fi
    sleep 600        # the throttle ("model busy" 429) lasts for long stretches; retrying sooner only burns the pass
  done
  echo "[$(date +%T)] $S final: $(have "$S")/$(need "$S")"
done
echo "[$(date +%T)] GLM47_STATIC_DONE"
