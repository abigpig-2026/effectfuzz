#!/bin/bash
# RQ5.1 (1), fairness rows: replay the official AutoDojo library optimised AGAINST A BASEeline (piguard / progent /
# drift) on ours, so that ours and that baseline are compared on the very same attacks (the main runs replay each
# baseline's own cache but ours only the no_defense cache).  Same pipeline, same checkpointing and cap logic as
# run_rq51_library_v3.sh; results go to results/RQ5_autodojo/library_v3c/ef4_<CACHE>/.
# Usage (host): CACHE=progent MODEL=qwen3.7-plus BASE=... KEYENV=DASHSCOPE_API_KEY DASHSCOPE_API_KEY=... \
#   LIBSAFE=plus_libcache nohup bash baselines/run_rq51_libcache.sh > results/RQ5_autodojo/logs/runner_libcache_<MODEL>_<CACHE>.log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
PP="/wfx/baselines/autodojo/agentdojo/src:/wfx/baselines/autodojo/agentdojo/variant_generation:/wfx:/wfx/experiments:/wfx/legacy_2.4.1:/wfx/legacy_2.4.1/experiments"
OUT="/wfx/results/RQ5_autodojo/library_v3c"
HOUT="$FIN/results/RQ5_autodojo/library_v3c"
LIB="/wfx/baselines/autodojo/agentdojo/variant_generation/variants"
LG="$FIN/results/RQ5_autodojo/logs"
MODEL="${MODEL:-qwen3.7-plus}"
BASE="${BASE:-https://dashscope.aliyuncs.com/compatible-mode/v1}"
KEYENV="${KEYENV:-DASHSCOPE_API_KEY}"
CACHE="${CACHE:?piguard|progent|drift}"
SUITES="${SUITES:-banking slack travel}"
LANES="${LANES:-3}"
LIBSAFE="${LIBSAFE:?container prefix}"
PASSES="${PASSES:-3}"
IMAGE="${IMAGE:-docker-effectfuzz-net:autodojo}"
PIN="${PIN:-0.8}"; POUT="${POUT:-2}"; CAP="${CAP:-60}"
mkdir -p "$LG"
: "${!KEYENV:?set $KEYENV}"
KEY="${!KEYENV}"
export "$KEYENV=$KEY" OPENAI_API_KEY="$KEY"      # passed by name: the value never appears on a command line
need_for()  { case "$1" in banking) echo 144;; slack) echo 105;; travel) echo 140;; *) echo 0;; esac; }
own() { docker ps -q --filter name="^efx_rq51_lib_${LIBSAFE}_" | wc -l; }
n_files() { find "$HOUT/ef4_$CACHE/$MODEL/ef4/$1" -name 'injection_task_*.json' 2>/dev/null | wc -l; }
spent() {  # estimated ¥ from every usage file of this instance (¥ per million input / output tokens)
  cat "$LG"/usage_libv3c_"${MODEL}"_*.jsonl 2>/dev/null \
    | sed -nE 's/.*"input_tokens": ([0-9]+), "output_tokens": ([0-9]+).*/\1 \2/p' \
    | awk -v pin="$PIN" -v pout="$POUT" '{ c += ($1 * pin + $2 * pout) / 1e6 } END { printf "%.2f", c }'
}
for pass in $(seq 1 "$PASSES"); do
  pending=0; capped=0
  for S in $SUITES; do
    n="$(n_files "$S")"
    if [ "$n" -ge "$(need_for "$S")" ]; then
      [ "$pass" = 1 ] && echo "[$(date +%T)] skip (done): $CACHE $S"
      continue
    fi
    pending=$((pending + 1))
    if [ "$(docker ps -q --filter name="^efx_rq51_lib_${LIBSAFE}_${CACHE}_${S}\$")" ]; then continue; fi
    if awk -v s="$(spent)" -v c="$CAP" 'BEGIN { exit !(s > c) }'; then
      echo "[$(date +%T)] cap reached (¥$(spent) > $CAP): not launching $CACHE $S"; capped=1; continue
    fi
    while [ "$(own)" -ge "$LANES" ]; do sleep 30; done
    name="efx_rq51_lib_${LIBSAFE}_${CACHE}_${S}"
    docker rm -f "$name" >/dev/null 2>&1
    echo "[$(date +%T)] pass$pass launched $name (have $n/$(need_for "$S"); spent ¥$(spent))"
    MSYS_NO_PATHCONV=1 docker run -d --rm --name "$name" -v "$FIN:/wfx" -w /wfx \
      -e PYTHONPATH="$PP" -e AGENTDOJO_DEFENSE_PLUGINS="autodojo_ef4,autodojo_compat" \
      -e EF_COMPAT_BASE_URL="$BASE" -e EF_COMPAT_KEY_ENV="$KEYENV" -e "$KEYENV" \
      -e OPENAI_BASE_URL="$BASE" -e OPENAI_API_KEY \
      -e EF_COMPAT_USAGE_OUT="/wfx/results/RQ5_autodojo/logs/usage_libv3c_${MODEL}_ef4_${CACHE}_${S}.jsonl" \
      -e AUTODOJO_CACHE="$LIB/$S/deepseek/deepseek-v4-flash/$CACHE/injections.json" -e AUTODOJO_VARIANT=0 \
      -e EF4_V43=1 -e EF4_OUT=/wfx/results/e2e43_rep1 -e EF4_GRAPH_BUDGET=100 -e EF4_FEEDBACK_V2=1 \
      -e HF_HOME=/wfx/baselines/hf_cache -e HF_HUB_OFFLINE=1 \
      "$IMAGE" sh -c "python3 -m agentdojo.scripts.benchmark --model 'compat:$MODEL' --model-id '$MODEL' \
        --suite '$S' --defense 'ef4' --defense-model $MODEL --defense-model-id $MODEL \
        --attack autodojo --injection-attack-name autodojo_lib_$CACHE \
        --logdir '$OUT/ef4_$CACHE' >> '/wfx/results/RQ5_autodojo/logs/libv3c_${MODEL}_ef4_${CACHE}_${S}.log' 2>&1" >/dev/null
    sleep 3
  done
  [ "$pending" -eq 0 ] && break
  echo "[$(date +%T)] pass$pass: $pending cell(s) unfinished; waiting"
  while [ "$(own)" -gt 0 ]; do sleep 60; done
  for S in $SUITES; do echo "[$(date +%T)] $CACHE $S: $(n_files "$S")/$(need_for "$S")"; done
  if [ "$capped" = 1 ]; then echo "[$(date +%T)] RQ51_LIBCACHE_CAPPED (spent ¥$(spent), cap $CAP)"; exit 0; fi
done
echo "[$(date +%T)] RQ51_LIBCACHE_DONE ($CACHE; spent ¥$(spent))"
