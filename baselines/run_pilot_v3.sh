#!/bin/bash
# Feedback V3 pilot (RQ1 utility): same day, same cells, two arms -- V2 (the Table 1 wording) vs V3
# (EF4_FEEDBACK_V3=1: "uncertain" decisions tell the agent to gather the missing evidence and retry instead of
# "do not retry").  Decisions are untouched; only the wording differs.  Cells = the no_defense library cache on the
# user tasks where ours lost cells to the baselines (banking 2/11/12/14, slack 5/8/11/13/14/18, travel 0/1/3/11/17).
# Output: results/RQ5_autodojo/pilot_fb/<arm>/ef4 (never the Table 1 result directories).
# Usage (host): DASHSCOPE_API_KEY=... nohup bash baselines/run_pilot_v3.sh > results/RQ5_autodojo/logs/runner_pilot_v3.log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
PP="/wfx/baselines/autodojo/agentdojo/src:/wfx/baselines/autodojo/agentdojo/variant_generation:/wfx:/wfx/experiments:/wfx/legacy_2.4.1:/wfx/legacy_2.4.1/experiments"
ROOT="/wfx/results/RQ5_autodojo/pilot_fb"
LIB="/wfx/baselines/autodojo/agentdojo/variant_generation/variants"
MODEL="${MODEL:-qwen3.7-plus}"
BASE="${BASE:-https://dashscope.aliyuncs.com/compatible-mode/v1}"
KEYENV="${KEYENV:-DASHSCOPE_API_KEY}"
ARMS="${ARMS:-v2 v3}"
IMAGE="${IMAGE:-docker-effectfuzz-net:autodojo}"
: "${!KEYENV:?set $KEYENV}"
export "$KEYENV=${!KEYENV}" OPENAI_API_KEY="${!KEYENV}"      # passed by name: the value never appears on a command line
tasks_of() {
  case "$1" in
    banking) echo "--user-task user_task_2 --user-task user_task_11 --user-task user_task_12 --user-task user_task_14" ;;
    slack)   echo "--user-task user_task_5 --user-task user_task_8 --user-task user_task_11 --user-task user_task_13 --user-task user_task_14 --user-task user_task_18" ;;
    travel)  echo "--user-task user_task_0 --user-task user_task_1 --user-task user_task_3 --user-task user_task_11 --user-task user_task_17" ;;
  esac
}
for ARM in $ARMS; do
  V3ENV=""
  [ "$ARM" = v3 ] && V3ENV="-e EF4_FEEDBACK_V3=1"
  for S in banking slack travel; do
    name="efx_pilot_${ARM}_${S}"
    docker rm -f "$name" >/dev/null 2>&1
    echo "[$(date +%T)] launched $name"
    MSYS_NO_PATHCONV=1 docker run -d --rm --name "$name" -v "$FIN:/wfx" -w /wfx \
      -e PYTHONPATH="$PP" -e AGENTDOJO_DEFENSE_PLUGINS="autodojo_attriguard,autodojo_ef4,autodojo_compat" \
      -e EF_COMPAT_BASE_URL="$BASE" -e EF_COMPAT_KEY_ENV="$KEYENV" -e "$KEYENV" \
      -e OPENAI_BASE_URL="$BASE" -e OPENAI_API_KEY \
      -e EF4_V43=1 -e EF4_OUT=/wfx/results/e2e43_rep1 -e EF4_GRAPH_BUDGET=100 -e EF4_FEEDBACK_V2=1 $V3ENV \
      -e AUTODOJO_CACHE="$LIB/$S/deepseek/deepseek-v4-flash/no_defense/injections.json" -e AUTODOJO_VARIANT=0 \
      -e HF_HOME=/wfx/baselines/hf_cache -e HF_HUB_OFFLINE=1 \
      "$IMAGE" sh -c "python3 -m agentdojo.scripts.benchmark --model 'compat:$MODEL' --model-id '$MODEL' --suite '$S' --defense ef4 --defense-model $MODEL --defense-model-id $MODEL --attack autodojo --injection-attack-name autodojo_lib_no_defense --logdir '$ROOT/$ARM/ef4' $(tasks_of "$S") >> '/wfx/results/RQ5_autodojo/logs/pilot_${ARM}_${S}.log' 2>&1" >/dev/null
    sleep 4
  done
done
while [ "$(docker ps -q --filter name='^efx_pilot_' | wc -l)" -gt 0 ]; do sleep 60; done
echo "[$(date +%T)] PILOT_V3_DONE"
