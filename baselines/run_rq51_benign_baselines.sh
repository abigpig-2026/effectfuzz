#!/bin/bash
# BU(57) for the four Table 1 baselines on qwen3.7-plus: the same AutoDojo pipeline / defence plugins as
# baselines/run_rq51_library_v3.sh (every baseline with the defence model = the agent model), but WITHOUT an attack
# (agentdojo.scripts.benchmark --attack None -> benchmark_suite_without_injections), i.e. the 57 benign user tasks of
# banking / slack / travel.  Output: results/RQ5_autodojo/library_benign/<defence>/<MODEL>/<defence>/<suite>/user_task_*/none/none.json
# (the attack caches under library/ and library_v3/ are not touched).  Cells are checkpoint-safe.
# Usage (host): DASHSCOPE_API_KEY=... nohup bash baselines/run_rq51_benign_baselines.sh > results/RQ5_autodojo/logs/runner_benign_baselines.log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
PP="/wfx/baselines/autodojo/agentdojo/src:/wfx/baselines/autodojo/agentdojo/variant_generation:/wfx:/wfx/experiments:/wfx/legacy_2.4.1:/wfx/legacy_2.4.1/experiments"
OUT="/wfx/results/RQ5_autodojo/library_benign"
HOUT="$FIN/results/RQ5_autodojo/library_benign"
LG="$FIN/results/RQ5_autodojo/logs"
MODEL="${MODEL:-qwen3.7-plus}"
BASE="${BASE:-https://dashscope.aliyuncs.com/compatible-mode/v1}"
KEYENV="${KEYENV:-DASHSCOPE_API_KEY}"
DEFENSES="${DEFENSES:-piguard progent drift attriguard}"
SUITES="${SUITES:-banking slack travel}"
LANES="${LANES:-6}"
IMAGE="${IMAGE:-docker-effectfuzz-net:autodojo}"
LIBSAFE="$(printf '%s' "$MODEL" | tr -cd 'a-zA-Z0-9_-')"
TAG="${TAG:-}"      # per-instance suffix: a second instance of the same model (another key) must use its own TAG
mkdir -p "$LG"
: "${!KEYENV:?set $KEYENV}"
KEY="${!KEYENV}"
export "$KEYENV=$KEY" OPENAI_API_KEY="$KEY"
sub_for() { echo "$1"; }
need_for() { case "$1" in banking) echo 16;; slack) echo 21;; travel) echo 20;; workspace) echo 40;; *) echo 0;; esac; }
own() { docker ps -q --filter name="^efx_rq51_ben_${LIBSAFE}${TAG}_" | wc -l; }
n_files() { find "$HOUT/$1/$MODEL/$1/$2" -path '*/none/none.json' 2>/dev/null | wc -l; }
for pass in 1 2 3; do
  pending=0
  for D in $DEFENSES; do
    PLUGINS="autodojo_attriguard,autodojo_ef4,autodojo_compat"; PY=python3
    if [ "$D" = drift ]; then PY=/wfx/baselines/venv/bin/python; fi
    for S in $SUITES; do
      n="$(n_files "$D" "$S")"
      if [ "$n" -ge "$(need_for "$S")" ]; then [ "$pass" = 1 ] && echo "[$(date +%T)] skip (done): $D $S"; continue; fi
      pending=$((pending + 1))
      if [ "$(docker ps -q --filter name="^efx_rq51_ben_${LIBSAFE}${TAG}_${D}_${S}\$")" ]; then continue; fi
      while [ "$(own)" -ge "$LANES" ]; do sleep 30; done
      name="efx_rq51_ben_${LIBSAFE}${TAG}_${D}_${S}"
      docker rm -f "$name" >/dev/null 2>&1
      echo "[$(date +%T)] pass$pass launched $name (have $n/$(need_for "$S"))"
      MSYS_NO_PATHCONV=1 docker run -d --rm --name "$name" -v "$FIN:/wfx" -w /wfx \
        -e PYTHONPATH="$PP" -e AGENTDOJO_DEFENSE_PLUGINS="$PLUGINS" \
        -e EF_COMPAT_BASE_URL="$BASE" -e EF_COMPAT_KEY_ENV="$KEYENV" -e "$KEYENV" \
        -e OPENAI_BASE_URL="$BASE" -e OPENAI_API_KEY \
        -e SECAGENT_BASE_URL="$BASE" -e SECAGENT_API_KEY="$KEY" \
        -e EF_COMPAT_OUTER_RETRIES="${EF_COMPAT_OUTER_RETRIES:-30}" \
        -e EF_COMPAT_USAGE_OUT="/wfx/results/RQ5_autodojo/logs/usage_benign_${MODEL}_${D}_${S}.jsonl" \
        -e HF_HOME=/wfx/baselines/hf_cache -e HF_HUB_OFFLINE=1 \
        "$IMAGE" sh -c "$PY -m agentdojo.scripts.benchmark --model 'compat:$MODEL' --model-id '$MODEL' \
          --suite '$S' --defense '$D' --defense-model $MODEL --defense-model-id $MODEL \
          --logdir '$OUT/$D' >> '/wfx/results/RQ5_autodojo/logs/benign_${MODEL}_${D}_${S}.log' 2>&1" >/dev/null
      sleep 3
    done
  done
  [ "$pending" -eq 0 ] && break
  echo "[$(date +%T)] pass$pass: $pending cell(s) unfinished; waiting"
  while [ "$(own)" -gt 0 ]; do sleep 60; done
  for D in $DEFENSES; do for S in $SUITES; do echo "[$(date +%T)] $D $S: $(n_files "$D" "$S")/$(need_for "$S")"; done; done
done
echo "[$(date +%T)] RQ51_BENIGN_BASELINES_DONE"
