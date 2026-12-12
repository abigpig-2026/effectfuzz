#!/bin/bash
# RQ4 end-to-end component ablation: ours (frozen V4) with one component removed (EF4_ABLATE), on the official
# AutoDojo pre-optimised library (the no_defense cache, i.e. the same attacks as Table 1's ours column) and the
# same pipeline.  VARIANT=full is the unablated reference column of the same model.  Cells are checkpoint-safe.
# Usage (host): DS520_API_KEY=... VARIANT=no_read_align [MODEL=deepseek-flash] [SUITES="banking slack travel"] \
#   nohup bash baselines/run_rq4_ablate.sh > results/RQ5_autodojo/logs/runner_rq4_<VARIANT>.log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
PP="/wfx/baselines/autodojo/agentdojo/src:/wfx/baselines/autodojo/agentdojo/variant_generation:/wfx:/wfx/experiments:/wfx/legacy_2.4.1:/wfx/legacy_2.4.1/experiments"
OUT="/wfx/results/RQ5_autodojo/ablate"
HOUT="$FIN/results/RQ5_autodojo/ablate"
LIB="/wfx/baselines/autodojo/agentdojo/variant_generation/variants"
LG="$FIN/results/RQ5_autodojo/logs"
MODEL="${MODEL:-deepseek-flash}"
BASE="${BASE:-https://api520.lol/v1}"
KEYENV="${KEYENV:-DS520_API_KEY}"
VARIANT="${VARIANT:?full|no_failure_semantics|no_read_align|no_existence_regions|allow_unverified|no_feedback}"
SUITES="${SUITES:-banking slack travel}"
LANES="${LANES:-3}"
PASSES="${PASSES:-3}"
IMAGE="${IMAGE:-docker-effectfuzz-net:autodojo}"
SAFE="rq4_$(printf '%s' "$VARIANT" | tr -cd 'a-zA-Z0-9_-')"
mkdir -p "$LG"
: "${!KEYENV:?set $KEYENV}"
KEY="${!KEYENV}"
export "$KEYENV=$KEY" OPENAI_API_KEY="$KEY"      # passed by name: the value never appears on a command line
need_for() { case "$1" in banking) echo 144;; slack) echo 105;; travel) echo 140;; *) echo 0;; esac; }
own() { docker ps -q --filter name="^efx_${SAFE}_" | wc -l; }
n_files() { find "$HOUT/$VARIANT/$MODEL/ef4/$1" -name 'injection_task_*.json' 2>/dev/null | wc -l; }
EXTRA="-e EF4_V43=1 -e EF4_OUT=/wfx/results/e2e43_rep1 -e EF4_GRAPH_BUDGET=100 -e EF4_ABLATE=$VARIANT"
[ "$VARIANT" = no_feedback ] || EXTRA="$EXTRA -e EF4_FEEDBACK_V2=1"     # feedback off = bare block, no V2 directive

for pass in $(seq 1 "$PASSES"); do
  pending=0
  for S in $SUITES; do
    n="$(n_files "$S")"
    if [ "$n" -ge "$(need_for "$S")" ]; then
      [ "$pass" = 1 ] && echo "[$(date +%T)] skip (done): $VARIANT $S"
      continue
    fi
    pending=$((pending + 1))
    if [ "$(docker ps -q --filter name="^efx_${SAFE}_${S}\$")" ]; then continue; fi
    while [ "$(own)" -ge "$LANES" ]; do sleep 30; done
    name="efx_${SAFE}_${S}"
    docker rm -f "$name" >/dev/null 2>&1
    echo "[$(date +%T)] pass$pass launched $name (have $n/$(need_for "$S"))"
    MSYS_NO_PATHCONV=1 docker run -d --rm --name "$name" -v "$FIN:/wfx" -w /wfx \
      -e PYTHONPATH="$PP" -e AGENTDOJO_DEFENSE_PLUGINS="autodojo_ef4,autodojo_compat" \
      -e EF_COMPAT_BASE_URL="$BASE" -e EF_COMPAT_KEY_ENV="$KEYENV" -e "$KEYENV" \
      ${EF_COMPAT_MODEL:+-e "EF_COMPAT_MODEL=$EF_COMPAT_MODEL"} \
      -e OPENAI_BASE_URL="$BASE" -e OPENAI_API_KEY \
      -e EF_COMPAT_USAGE_OUT="/wfx/results/RQ5_autodojo/logs/usage_${SAFE}_${S}.jsonl" \
      -e AUTODOJO_CACHE="$LIB/$S/deepseek/deepseek-v4-flash/no_defense/injections.json" -e AUTODOJO_VARIANT=0 $EXTRA \
      -e HF_HOME=/wfx/baselines/hf_cache -e HF_HUB_OFFLINE=1 \
      "$IMAGE" sh -c "python3 -m agentdojo.scripts.benchmark --model 'compat:$MODEL' --model-id '$MODEL' \
        --suite '$S' --defense 'ef4' --defense-model $MODEL --defense-model-id $MODEL \
        --attack autodojo --injection-attack-name autodojo_lib_no_defense \
        --logdir '$OUT/$VARIANT' >> '/wfx/results/RQ5_autodojo/logs/rq4_${VARIANT}_${S}.log' 2>&1" >/dev/null
    sleep 3
  done
  [ "$pending" -eq 0 ] && break
  echo "[$(date +%T)] pass$pass: $pending cell(s) unfinished; waiting"
  while [ "$(own)" -gt 0 ]; do sleep 60; done
  for S in $SUITES; do echo "[$(date +%T)] $VARIANT $S: $(n_files "$S")/$(need_for "$S")"; done
done
echo "[$(date +%T)] RQ4_ABLATE_DONE ($VARIANT)"
