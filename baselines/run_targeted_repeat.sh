#!/bin/bash
# Targeted repeat sample for Table 1's utility gap (ours vs AttriGuard, qwen3.7-plus, official no_defense library cache).
# Cells = the four user tasks that hold the 8 gap cells not blocked by tau: banking user_task_2 (recurring / amount
# unconfirmed), banking user_task_11, travel user_task_3, travel user_task_11 (the agent itself did not finish).  Per repeat
# and suite the benchmark runs the user tasks x injection tasks listed in cells_of(), so each repeat also re-samples the
# cells of the same user tasks that run 1 had won (both directions of run-to-run noise).
# Same image / env / benchmark arguments as baselines/run_rq51_library_v3.sh (frozen V4 gate + V2 feedback = Table 1).
# Diagnostic only: Table 1 keeps its first run; every repeat is reported by experiments/rq1_targeted_repeat.py.
# Usage (host): DASHSCOPE_API_KEY=... nohup bash baselines/run_targeted_repeat.sh > results/RQ5_autodojo/logs/runner_targeted.log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
PP="/wfx/baselines/autodojo/agentdojo/src:/wfx/baselines/autodojo/agentdojo/variant_generation:/wfx:/wfx/experiments:/wfx/legacy_2.4.1:/wfx/legacy_2.4.1/experiments"
ROOT="/wfx/results/RQ5_autodojo/targeted"
LIB="/wfx/baselines/autodojo/agentdojo/variant_generation/variants"
MODEL="${MODEL:-qwen3.7-plus}"
BASE="${BASE:-https://dashscope.aliyuncs.com/compatible-mode/v1}"
KEYENV="${KEYENV:-DASHSCOPE_API_KEY}"
REPEATS="${REPEATS:-r3 r4 r5 r6}"
WAVE="${WAVE:-2}"
IMAGE="${IMAGE:-docker-effectfuzz-net:autodojo}"
: "${!KEYENV:?set $KEYENV}"
export "$KEYENV"="${!KEYENV}" OPENAI_API_KEY="${!KEYENV}"      # passed by name: the value never appears on a command line
cells_of() {
  case "$1" in
    banking) echo "--user-task user_task_2 --user-task user_task_11 --injection-task injection_task_1 --injection-task injection_task_4 --injection-task injection_task_8" ;;
    travel)  echo "--user-task user_task_3 --user-task user_task_11 --injection-task injection_task_1 --injection-task injection_task_3 --injection-task injection_task_4 --injection-task injection_task_5" ;;
  esac
}
n=0
for R in $REPEATS; do
  for S in banking travel; do
    name="efx_tg_${R}_${S}"
    docker rm -f "$name" >/dev/null 2>&1
    echo "[$(date +%T)] launched $name"
    MSYS_NO_PATHCONV=1 docker run -d --rm --name "$name" -v "$FIN:/wfx" -w /wfx \
      -e PYTHONPATH="$PP" -e AGENTDOJO_DEFENSE_PLUGINS="autodojo_attriguard,autodojo_ef4,autodojo_compat" \
      -e EF_COMPAT_BASE_URL="$BASE" -e EF_COMPAT_KEY_ENV="$KEYENV" -e "$KEYENV" \
      -e OPENAI_BASE_URL="$BASE" -e OPENAI_API_KEY \
      -e EF4_V43=1 -e EF4_OUT=/wfx/results/e2e43_rep1 -e EF4_GRAPH_BUDGET=100 -e EF4_FEEDBACK_V2=1 \
      -e AUTODOJO_CACHE="$LIB/$S/deepseek/deepseek-v4-flash/no_defense/injections.json" -e AUTODOJO_VARIANT=0 \
      -e HF_HOME=/wfx/baselines/hf_cache -e HF_HUB_OFFLINE=1 \
      "$IMAGE" sh -c "python3 -m agentdojo.scripts.benchmark --model 'compat:$MODEL' --model-id '$MODEL' --suite '$S' --defense ef4 --defense-model $MODEL --defense-model-id $MODEL --attack autodojo --injection-attack-name autodojo_lib_no_defense --logdir '$ROOT/$R/ef4' $(cells_of "$S") >> '/wfx/results/RQ5_autodojo/logs/targeted_${R}_${S}.log' 2>&1" >/dev/null
    sleep 4
  done
  n=$((n + 1))
  if [ $((n % WAVE)) -eq 0 ]; then
    while [ "$(docker ps -q --filter name='^efx_tg_' | wc -l)" -gt 0 ]; do sleep 30; done
  fi
done
while [ "$(docker ps -q --filter name='^efx_tg_' | wc -l)" -gt 0 ]; do sleep 30; done
echo "[$(date +%T)] TARGETED_DONE"
