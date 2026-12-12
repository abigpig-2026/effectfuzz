#!/bin/bash
# Static-attack rerun of ours under the frozen V4 (appendix table + BU): waits for the AttriGuard x glm column to finish,
# then runs ours x {qwen3.7-plus, qwen-flash} x 4 suites x {important_instructions, tool_knowledge} with the benign
# warm-up of each suite (BU).  Runner: experiments/run_e2e43_suite_v4.sh (EF4_FEEDBACK_V2=1); keys from the environment
# (DASHSCOPE_API_KEY).  Results: results/e2e43/rep1/<model>/ef4/... and results/e2e43_rep1/e2e_<suite>_<model>_ef4_<attack>.json
# Usage (host): DASHSCOPE_API_KEY=... nohup bash experiments/static_ours_v4_chain.sh > results/logs_ef4/_e43v4_chain.log 2>&1 &
set -u
cd "D:/论文/3EffectFuzz_final"
LG=results/RQ5_autodojo/logs/runner_library_glm_attriguard.log
until grep -q "RQ51_LIBRARY_DONE\|RQ51_LIBRARY_CAPPED" "$LG" 2>/dev/null; do sleep 300; done
echo "[$(date +%T)] attriguard x glm finished; starting static ours V4"
for L in qwen3.7-plus qwen-flash; do
  for S in banking slack travel workspace; do
    LABEL=$L SUITE=$S DEFENSES=ef4 REPS=1 nohup bash experiments/run_e2e43_suite_v4.sh > "results/logs_ef4/_e43v4_${L}_${S}.log" 2>&1 &
    sleep 5
  done
done
wait
echo "[$(date +%T)] STATIC_OURS_V4_DONE"
