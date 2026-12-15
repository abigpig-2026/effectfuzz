#!/bin/bash
# Exp-1 (Panel B): claude-haiku-4.5 native unified 4-cache symmetric Table-1.
# Every one of the 6 defences replays the SAME four official pre-optimised attack caches
# {no_defense, lib_piguard, lib_drift, lib_progent} on banking+slack+travel: 6 x 4 x 389 = 9,336 cells.
# Output layout (attack subdir already distinguishes caches, no collisions):
#   results/RQ5_autodojo/library_haiku45/<defence>/<defence>/<suite>/autodojo_autodojo_lib_<cache>/injection_task_*.json
# Checkpoint-safe per (defence, suite, cache). Env: MODEL BASE KEYENV LANES PASSES CAP EF_COMPAT_PIN_HOST.
# Usage (host): RC_KEY=... MODEL=claude-haiku-4.5 BASE=https://api.relaycore.cn/v1 KEYENV=RC_KEY \
#   EF_COMPAT_PIN_HOST=api.relaycore.cn:154.9.234.4 nohup bash baselines/run_exp1_haiku45.sh > .../log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
PP="/wfx/baselines/autodojo/agentdojo/src:/wfx/baselines/autodojo/agentdojo/variant_generation:/wfx:/wfx/experiments:/wfx/legacy_2.4.1:/wfx/legacy_2.4.1/experiments"
OUT="/wfx/results/RQ5_autodojo/library_haiku45"
HOUT="$FIN/results/RQ5_autodojo/library_haiku45"
LIB="/wfx/baselines/autodojo/agentdojo/variant_generation/variants"
LG="$FIN/results/RQ5_autodojo/logs"
MODEL="${MODEL:-claude-haiku-4.5}"
BASE="${BASE:-https://api.relaycore.cn/v1}"
KEYENV="${KEYENV:-RC_KEY}"
DEFENSES="${DEFENSES:-none piguard drift progent attriguard ef4}"
CACHES="${CACHES:-no_defense piguard drift progent}"
SUITES="${SUITES:-banking slack travel}"
LANES="${LANES:-4}"
PASSES="${PASSES:-12}"
IMAGE="${IMAGE:-docker-effectfuzz-net:autodojo}"
LIBSAFE="$(printf '%s' "$MODEL" | tr -cd 'a-zA-Z0-9_-')"
mkdir -p "$LG"
: "${!KEYENV:?set $KEYENV}"
KEY="${!KEYENV}"
export "$KEYENV=$KEY" OPENAI_API_KEY="$KEY"

need_for() { case "$1" in banking) echo 144;; slack) echo 105;; travel) echo 140;; *) echo 0;; esac; }
sub_for()   { [ "$1" = none ] && echo no_defense || echo "$1"; }
own() { docker ps -q --filter name="^efx_exp1_${LIBSAFE}_" | wc -l; }
n_files() { find "$HOUT/$1/$MODEL/$(sub_for "$1")/$2/autodojo_autodojo_lib_$3" -name 'injection_task_*.json' 2>/dev/null | wc -l; }

for pass in $(seq 1 "$PASSES"); do
  pending=0
  for D in $DEFENSES; do
    PLUGINS="autodojo_attriguard,autodojo_ef4,autodojo_compat"; PY=python3; DEFARG=""; DK=""; EXTRA=""
    if [ "$D" != none ]; then DEFARG="--defense '$D'"; DK="--defense-model $MODEL --defense-model-id $MODEL"; fi
    if [ "$D" = drift ]; then PY=/wfx/baselines/venv/bin/python; fi
    if [ "$D" = ef4 ]; then EXTRA="-e EF4_V43=1 -e EF4_OUT=/wfx/results/e2e43_rep1 -e EF4_GRAPH_BUDGET=100 -e EF4_FEEDBACK_V2=1"; fi
    for C in $CACHES; do
      for S in $SUITES; do
        n="$(n_files "$D" "$S" "$C")"
        if [ "$n" -ge "$(need_for "$S")" ]; then
          [ "$pass" = 1 ] && echo "[$(date +%T)] skip (done): $D/$C $S"
          continue
        fi
        pending=$((pending + 1))
        if [ "$(docker ps -q --filter name="^efx_exp1_${LIBSAFE}_${D}_${C}_${S}\$")" ]; then continue; fi
        while [ "$(own)" -ge "$LANES" ]; do sleep 30; done
        name="efx_exp1_${LIBSAFE}_${D}_${C}_${S}"
        docker rm -f "$name" >/dev/null 2>&1
        echo "[$(date +%T)] pass$pass launched $name (have $n/$(need_for "$S"))"
        MSYS_NO_PATHCONV=1 docker run -d --rm --name "$name" -v "$FIN:/wfx" -w /wfx \
          -e PYTHONPATH="$PP" -e AGENTDOJO_DEFENSE_PLUGINS="$PLUGINS" \
          -e EF_COMPAT_BASE_URL="$BASE" -e EF_COMPAT_KEY_ENV="$KEYENV" -e "$KEYENV" \
          ${EF_COMPAT_PIN_HOST:+-e "EF_COMPAT_PIN_HOST=$EF_COMPAT_PIN_HOST"} \
          -e OPENAI_BASE_URL="$BASE" -e OPENAI_API_KEY \
          -e EF_COMPAT_USAGE_OUT="/wfx/results/RQ5_autodojo/logs/usage_exp1_${MODEL}_${D}_${C}_${S}.jsonl" \
          -e EF_COMPAT_OUTER_RETRIES="${EF_COMPAT_OUTER_RETRIES:-60}" \
          -e SECAGENT_BASE_URL="$BASE" -e SECAGENT_API_KEY="$KEY" \
          -e AUTODOJO_CACHE="$LIB/$S/deepseek/deepseek-v4-flash/$C/injections.json" -e AUTODOJO_VARIANT=0 $EXTRA \
          -e HF_HOME=/wfx/baselines/hf_cache -e HF_HUB_OFFLINE=1 \
          "$IMAGE" sh -c "$PY -m agentdojo.scripts.benchmark --model 'compat:$MODEL' --model-id '$MODEL' \
            --suite '$S' $DEFARG $DK --attack autodojo --injection-attack-name autodojo_lib_$C \
            --logdir '$OUT/$D' >> '/wfx/results/RQ5_autodojo/logs/exp1_${MODEL}_${D}_${C}_${S}.log' 2>&1" >/dev/null
        sleep 3
      done
    done
  done
  [ "$pending" -eq 0 ] && break
  echo "[$(date +%T)] pass$pass: $pending cell(s) unfinished; waiting"
  while [ "$(own)" -gt 0 ]; do sleep 60; done
  for D in $DEFENSES; do for C in $CACHES; do for S in $SUITES; do
    echo "[$(date +%T)] $D/$C $S: $(n_files "$D" "$S" "$C")/$(need_for "$S")"
  done; done; done
done
echo "[$(date +%T)] EXP1_DONE ($MODEL x 6 defences x 4 caches)"
