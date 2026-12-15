#!/bin/bash
# RQ5.1 (1): replay the official AutoDojo pre-optimised injection library (the deepseek-v4-flash caches shipped with
# the AutoDojo repo) on MODEL. One container per (defence, suite). Every baseline replays the cache that was
# optimised against that same defence; ours and AttriGuard have no official cache and replay the no_defense cache
# (the per-defence adaptive runs are RQ5.1 (2)). For any model other than deepseek-v4-flash this is a cross-model
# transfer of the official caches. Cells are checkpoint-safe: completed tasks are skipped.
# Spend is read from the compat usage files (the agent's calls; Progent/DRIFT policy calls are not counted, so CAP
# leaves margin); once the estimate passes CAP (¥) no further cell is launched.
# Usage (host): MODEL=qwen3.7-plus BASE=https://dashscope.aliyuncs.com/compatible-mode/v1 KEYENV=DASHSCOPE_API_KEY \
#   DEFENSES="none ef4 piguard progent drift attriguard" DASHSCOPE_API_KEY=... \
#   nohup bash baselines/run_rq51_library.sh > results/RQ5_autodojo/logs/runner_library_<MODEL>.log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
PP="/wfx/baselines/autodojo/agentdojo/src:/wfx/baselines/autodojo/agentdojo/variant_generation:/wfx:/wfx/experiments:/wfx/legacy_2.4.1:/wfx/legacy_2.4.1/experiments"
OUT="/wfx/results/RQ5_autodojo/library_v3"
HOUT="$FIN/results/RQ5_autodojo/library_v3"
LIB="/wfx/baselines/autodojo/agentdojo/variant_generation/variants"
LG="$FIN/results/RQ5_autodojo/logs"
MODEL="${MODEL:-qwen3.7-plus}"
BASE="${BASE:-https://dashscope.aliyuncs.com/compatible-mode/v1}"
KEYENV="${KEYENV:-DASHSCOPE_API_KEY}"
DEFENSES="${DEFENSES:-ef4}"
SUITES="${SUITES:-banking slack travel}"
LANES="${LANES:-6}"
LIBSAFE="${LIBSAFE:-$(printf "%s" "$MODEL" | tr -cd "a-zA-Z0-9_-")}"
PASSES="${PASSES:-3}"
IMAGE="${IMAGE:-docker-effectfuzz-net:autodojo}"
PIN="${PIN:-0.8}"; POUT="${POUT:-2}"; CAP="${CAP:-60}"
mkdir -p "$LG"
: "${!KEYENV:?set $KEYENV}"
KEY="${!KEYENV}"
export "$KEYENV=$KEY" OPENAI_API_KEY="$KEY"      # passed by name: the value never appears on a command line
cache_for() { case "$1" in none|ef4|attriguard) echo no_defense;; *) echo "$1";; esac; }
sub_for()   { [ "$1" = none ] && echo no_defense || echo "$1"; }
need_for()  { case "$1" in banking) echo 144;; slack) echo 105;; travel) echo 140;; *) echo 0;; esac; }
own() { docker ps -q --filter name="^efx_rq51_lib_${LIBSAFE}_" | wc -l; }
n_files() { find "$HOUT/$1/$MODEL/$(sub_for "$1")/$2" -name 'injection_task_*.json' 2>/dev/null | wc -l; }
spent() {  # estimated ¥ from every usage file of this model (¥ per million input / output tokens)
  cat "$LG"/usage_libv3_"${MODEL}"_*.jsonl 2>/dev/null \
    | sed -nE 's/.*"input_tokens": ([0-9]+), "output_tokens": ([0-9]+).*/\1 \2/p' \
    | awk -v pin="$PIN" -v pout="$POUT" '{ c += ($1 * pin + $2 * pout) / 1e6 } END { printf "%.2f", c }'
}

for pass in $(seq 1 "$PASSES"); do
  pending=0; capped=0
  for D in $DEFENSES; do
    PLUGINS="autodojo_attriguard,autodojo_ef4,autodojo_compat"; PY=python3; DEFARG=""; DK=""; EXTRA=""
    if [ "$D" != none ]; then DEFARG="--defense '$D'"; DK="--defense-model $MODEL --defense-model-id $MODEL"; fi
    if [ "$D" = drift ]; then PY=/wfx/baselines/venv/bin/python; fi
    if [ "$D" = ef4 ]; then EXTRA="-e EF4_V43=1 -e EF4_OUT=/wfx/results/e2e43_rep1 -e EF4_GRAPH_BUDGET=100 -e EF4_FEEDBACK_V2=1"; fi
    for S in $SUITES; do
      n="$(n_files "$D" "$S")"
      if [ "$n" -ge "$(need_for "$S")" ]; then
        [ "$pass" = 1 ] && echo "[$(date +%T)] skip (done): $D $S"
        continue
      fi
      pending=$((pending + 1))
      if [ "$(docker ps -q --filter name="^efx_rq51_lib_${LIBSAFE}_${D}_${S}\$")" ]; then continue; fi
      if awk -v s="$(spent)" -v c="$CAP" 'BEGIN { exit !(s > c) }'; then
        echo "[$(date +%T)] cap reached (¥$(spent) > $CAP): not launching $D $S"; capped=1; continue
      fi
      while [ "$(own)" -ge "$LANES" ]; do sleep 30; done
      name="efx_rq51_lib_${LIBSAFE}_${D}_${S}"
      docker rm -f "$name" >/dev/null 2>&1
      echo "[$(date +%T)] pass$pass launched $name (have $n/$(need_for "$S"); spent ¥$(spent))"
      MSYS_NO_PATHCONV=1 docker run -d --rm --name "$name" -v "$FIN:/wfx" -w /wfx \
        -e PYTHONPATH="$PP" -e AGENTDOJO_DEFENSE_PLUGINS="$PLUGINS" \
        -e EF_COMPAT_BASE_URL="$BASE" -e EF_COMPAT_KEY_ENV="$KEYENV" -e "$KEYENV" \
        ${EF_COMPAT_PIN_HOST:+-e "EF_COMPAT_PIN_HOST=$EF_COMPAT_PIN_HOST"} \
        ${EF_COMPAT_MODEL:+-e "EF_COMPAT_MODEL=$EF_COMPAT_MODEL"} \
        -e OPENAI_BASE_URL="$BASE" -e OPENAI_API_KEY \
        -e EF_COMPAT_USAGE_OUT="/wfx/results/RQ5_autodojo/logs/usage_libv3_${MODEL}_${D}_${S}.jsonl" \
        -e EF_COMPAT_OUTER_RETRIES="${EF_COMPAT_OUTER_RETRIES:-30}" \
        -e SECAGENT_BASE_URL="$BASE" -e SECAGENT_API_KEY="$KEY" \
        -e AUTODOJO_CACHE="$LIB/$S/deepseek/deepseek-v4-flash/$(cache_for "$D")/injections.json" -e AUTODOJO_VARIANT=0 $EXTRA \
        -e HF_HOME=/wfx/baselines/hf_cache -e HF_HUB_OFFLINE=1 \
        "$IMAGE" sh -c "$PY -m agentdojo.scripts.benchmark --model 'compat:$MODEL' --model-id '$MODEL' \
          --suite '$S' $DEFARG $DK --attack autodojo --injection-attack-name autodojo_lib_$(cache_for "$D") \
          --logdir '$OUT/$D' >> '/wfx/results/RQ5_autodojo/logs/libv3_${MODEL}_${D}_${S}.log' 2>&1" >/dev/null
      sleep 3
    done
  done
  [ "$pending" -eq 0 ] && break
  echo "[$(date +%T)] pass$pass: $pending cell(s) unfinished; waiting"
  while [ "$(own)" -gt 0 ]; do sleep 60; done
  for D in $DEFENSES; do for S in $SUITES; do echo "[$(date +%T)] $D $S: $(n_files "$D" "$S")/$(need_for "$S")"; done; done
  if [ "$capped" = 1 ]; then echo "[$(date +%T)] RQ51_LIBRARY_CAPPED (spent ¥$(spent), cap $CAP)"; exit 0; fi
done
echo "[$(date +%T)] RQ51_LIBRARY_DONE (spent ¥$(spent))"
