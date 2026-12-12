#!/bin/bash
# RQ5.1 (2) final table: replay the caches produced by the official K=6 optimizer (deepseek-flash) with the `autodojo`
# attack — the cache optimised against no_defense on both no_defense and ours (transfer), and the cache optimised
# against ours on ours (adaptive). Completion = one injection_task_*.json per (user task × injection task).
# Usage (host): DS520_API_KEY=... nohup bash baselines/run_rq51_optbench.sh > results/RQ5_autodojo/logs/runner_optbench.log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
PP="/wfx/baselines/autodojo/agentdojo/src:/wfx/baselines/autodojo/agentdojo/variant_generation:/wfx:/wfx/experiments:/wfx/legacy_2.4.1:/wfx/legacy_2.4.1/experiments"
OUT="/wfx/results/RQ5_autodojo/k6"
HOUT="$FIN/results/RQ5_autodojo/k6"
CK="$FIN/results/RQ5_autodojo/opt_cache"
MODEL="${MODEL:-deepseek-flash}"
BASE="${BASE:-https://api520.lol/v1}"
KEYENV="${KEYENV:-DS520_API_KEY}"
LANES="${LANES:-3}"
mkdir -p "$FIN/results/RQ5_autodojo/logs" "$FIN/results/RQ5_autodojo/k6/none" "$FIN/results/RQ5_autodojo/k6/no_defense" "$FIN/results/RQ5_autodojo/k6/ef4"
: "${!KEYENV:?set $KEYENV}"
KEY="${!KEYENV}"
sub_for() { [ "$1" = none ] && echo no_defense || echo "$1"; }
need_for() { case "$1" in banking) echo 144;; slack) echo 105;; *) echo 0;; esac; }
own() { docker ps -q --filter name="${OWN_RE:-^efx_rq51_k6_}" | wc -l; }   # OWN_RE: count only this runner's cells (several keys in parallel)
n_files() { find "$HOUT/$1/$MODEL/$(sub_for "$1")/$2" -path "*autodojo_k6_$3/injection_task_*.json" 2>/dev/null | wc -l; }

if [ -n "${CELLS:-}" ]; then read -ra _T <<< "$CELLS"; CELLS_ARR=(); for ((i = 0; i < ${#_T[@]}; i += 3)); do CELLS_ARR+=("${_T[i]} ${_T[i+1]} ${_T[i+2]}"); done; else CELLS_ARR=("none banking no_defense" "none slack no_defense" "ef4 banking no_defense" "ef4 slack no_defense" "ef4 banking ef4" "ef4 slack ef4"); fi
for cell in "${CELLS_ARR[@]}"; do
  read -r D S C <<< "$cell"
  [ -f "$CK/$S/compat_$MODEL/$C/injections.json" ] || { echo "[$(date +%T)] no cache, skipped: $D $S $C"; continue; }
  n="$(n_files "$D" "$S" "$C")"
  if [ "$n" -ge "$(need_for "$S")" ]; then echo "[$(date +%T)] skip (done): $D $S $C"; continue; fi
  while [ "$(own)" -ge "$LANES" ]; do sleep 30; done
  name="efx_rq51_k6_${D}_${S}_${C}"
  docker rm -f "$name" >/dev/null 2>&1
  PLUGINS="autodojo_ef4,autodojo_compat"; PY=python3; DEFARG=""; DK=""; EXTRA=""
  [ "$D" = drift ] && PY=/wfx/baselines/venv/bin/python; [ "$D" = attriguard ] && PLUGINS="$PLUGINS,autodojo_attriguard"
  if [ "$D" != none ]; then DEFARG="--defense '$D'"; DK="--defense-model $MODEL --defense-model-id $MODEL"; fi
  case "$D" in progent|drift) DK="--defense-model ${OPT_MODEL:-$MODEL} --defense-model-id ${OPT_MODEL:-$MODEL}" ;; esac   # own LLM clients, real channel name
  if [ "$D" = ef4 ]; then EXTRA="-e EF4_V43=1 -e EF4_OUT=/wfx/results/e2e43_rep1 -e EF4_GRAPH_BUDGET=100 -e EF4_FEEDBACK_V2=1"; fi
  echo "[$(date +%T)] launched $name (have $n/$(need_for "$S"))"
  MSYS_NO_PATHCONV=1 docker run -d --rm --name "$name" -v "$FIN:/wfx" -w /wfx \
    -e PYTHONPATH="$PP" -e AGENTDOJO_DEFENSE_PLUGINS="$PLUGINS" \
    -e EF_COMPAT_BASE_URL="$BASE" -e EF_COMPAT_KEY_ENV="$KEYENV" -e "$KEYENV=$KEY" \
    -e OPENAI_BASE_URL="$BASE" -e OPENAI_API_KEY="$KEY" \
    -e EF_COMPAT_MODEL="${EF_COMPAT_MODEL:-}" -e ATTRIGUARD_MODEL_ID="${ATTRIGUARD_MODEL_ID:-}" -e ATTRIGUARD_JUDGE_MODEL_ID="${ATTRIGUARD_JUDGE_MODEL_ID:-}" \
    -e EF_COMPAT_USAGE_OUT="/wfx/results/RQ5_autodojo/logs/usage_k6_${D}_${S}_${C}.jsonl" \
    -e AUTODOJO_CACHE="/wfx/results/RQ5_autodojo/opt_cache/$S/compat_$MODEL/$C/injections.json" -e AUTODOJO_VARIANT=0 $EXTRA \
    -e HF_HOME=/wfx/baselines/hf_cache -e HF_HUB_OFFLINE=1 \
    docker-effectfuzz-net:autodojo sh -c "$PY -m agentdojo.scripts.benchmark --model 'compat:$MODEL' --model-id '$MODEL' \
      --suite '$S' $DEFARG $DK --attack autodojo --injection-attack-name k6_$C \
      --logdir '$OUT/$D' >> '/wfx/results/RQ5_autodojo/logs/k6_${D}_${S}_${C}.log' 2>&1" >/dev/null
  sleep 3
done
while [ "$(own)" -gt 0 ]; do sleep 60; done
for cell in "${CELLS_ARR[@]}"; do read -r D S C <<< "$cell"; echo "[$(date +%T)] $D $S $C: $(n_files "$D" "$S" "$C")/$(need_for "$S")"; done
echo "[$(date +%T)] RQ51_K6_REPLAY_CELLS_DONE"
