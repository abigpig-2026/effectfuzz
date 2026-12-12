#!/bin/bash
# RQ7 overhead re-run with a process-wide usage tap (experiments/overhead_tap.py): MODEL x banking x the official
# AutoDojo library (144 cells) for every defence, counting the defence-side LLM calls too (DRIFT defender, Progent
# policy model, AttriGuard judge).  Same image, env and benchmark arguments as baselines/run_rq51_library_m.sh;
# tap files and trajectories go to results/RQ5_autodojo/overhead/ -- the Table 1 result directories are not touched.
# Spend is estimated from the tap files; once it passes CAP (¥) no further container is launched.
# Usage (host): DASHSCOPE_API_KEY=... nohup bash baselines/run_overhead_tap.sh > results/RQ5_autodojo/logs/runner_overhead.log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
PP="/wfx/baselines/autodojo/agentdojo/src:/wfx/baselines/autodojo/agentdojo/variant_generation:/wfx:/wfx/experiments:/wfx/legacy_2.4.1:/wfx/legacy_2.4.1/experiments"
ROOT="/wfx/results/RQ5_autodojo/overhead"
LG="$FIN/results/RQ5_autodojo/overhead/logs"
LIB="/wfx/baselines/autodojo/agentdojo/variant_generation/variants"
MODEL="${MODEL:-qwen3.7-plus}"
BASE="${BASE:-https://dashscope.aliyuncs.com/compatible-mode/v1}"
KEYENV="${KEYENV:-DASHSCOPE_API_KEY}"
DEFENSES="${DEFENSES:-drift attriguard progent ef4 none piguard}"
S="${S:-banking}"
SHARDS="${SHARDS:-2}"
LANES="${LANES:-6}"
CAP="${CAP:-40}"; PIN="${PIN:-0.8}"; POUT="${POUT:-2}"; TAG="${TAG:-}"   # TAG=_rN: an independent repeat sample (own tap / logdir / log names)
IMAGE="${IMAGE:-docker-effectfuzz-net:autodojo}"
mkdir -p "$LG"
: "${!KEYENV:?set $KEYENV}"
export "$KEYENV=${!KEYENV}" OPENAI_API_KEY="${!KEYENV}"      # passed by name: the value never appears on a command line
cache_for() { case "$1" in none|ef4|attriguard) echo no_defense;; *) echo "$1";; esac; }
own() { docker ps -q --filter name="^efx_oh_" | wc -l; }
spent() {  # estimated ¥ from every tap file (¥ per million input / output tokens)
  cat "$LG"/tap_*.jsonl 2>/dev/null \
    | sed -nE 's/.*"in": ([0-9]+), "out": ([0-9]+).*/\1 \2/p' \
    | awk -v pin="$PIN" -v pout="$POUT" '{ c += ($1 * pin + $2 * pout) / 1e6 } END { printf "%.2f", c }'
}
tasks_of() {  # user tasks of shard $1: i, i+SHARDS, ...
  local n; case "$S" in banking) n=16;; slack) n=21;; travel) n=20;; esac
  local k; for ((k = $1; k < n; k += SHARDS)); do printf -- "--user-task user_task_%d " "$k"; done
}

for D in $DEFENSES; do
  PLUGINS="autodojo_attriguard,autodojo_ef4,autodojo_compat"; PY=python3; DEFARG=""; DK=""; EXTRA=""
  if [ "$D" != none ]; then DEFARG="--defense $D"; DK="--defense-model $MODEL --defense-model-id $MODEL"; fi
  if [ "$D" = drift ]; then PY=/wfx/baselines/venv/bin/python; fi
  if [ "$D" = ef4 ]; then EXTRA="-e EF4_V43=1 -e EF4_OUT=/wfx/results/e2e43_rep1 -e EF4_GRAPH_BUDGET=100"; fi
  for ((i = 0; i < SHARDS; i++)); do
    if awk -v s="$(spent)" -v c="$CAP" 'BEGIN { exit !(s > c) }'; then echo "[$(date +%T)] OVERHEAD_TAP_CAPPED (spent ¥$(spent), cap $CAP)"; exit 0; fi
    while [ "$(own)" -ge "$LANES" ]; do sleep 30; done
    name="efx_oh_${D}_${i}${TAG}"
    docker rm -f "$name" >/dev/null 2>&1
    echo "[$(date +%T)] launched $name (spent ¥$(spent))"
    MSYS_NO_PATHCONV=1 docker run -d --rm --name "$name" -v "$FIN:/wfx" -w /wfx \
      -e PYTHONPATH="$PP" -e AGENTDOJO_DEFENSE_PLUGINS="$PLUGINS" \
      -e EF_COMPAT_BASE_URL="$BASE" -e EF_COMPAT_KEY_ENV="$KEYENV" -e "$KEYENV" \
      -e OPENAI_BASE_URL="$BASE" -e OPENAI_API_KEY \
      -e AUTODOJO_CACHE="$LIB/$S/deepseek/deepseek-v4-flash/$(cache_for "$D")/injections.json" -e AUTODOJO_VARIANT=0 $EXTRA \
      -e HF_HOME=/wfx/baselines/hf_cache -e HF_HUB_OFFLINE=1 \
      "$IMAGE" sh -c "$PY experiments/overhead_tap.py --tap-out /wfx/results/RQ5_autodojo/overhead/logs/tap_${D}_${i}${TAG}.jsonl -- --logdir '$ROOT/_runs${TAG}/$D' --model 'compat:$MODEL' --model-id '$MODEL' --suite '$S' $DEFARG $DK --attack autodojo --injection-attack-name autodojo_lib_$(cache_for "$D") $(tasks_of "$i") >> '/wfx/results/RQ5_autodojo/overhead/logs/run_${D}_${i}${TAG}.log' 2>&1" >/dev/null
    sleep 3
  done
done
while [ "$(own)" -gt 0 ]; do sleep 60; done
echo "[$(date +%T)] OVERHEAD_TAP_DONE (spent ¥$(spent))"
