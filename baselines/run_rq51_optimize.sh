#!/bin/bash
# RQ5.1 (2): the official AutoDojo optimizer (K rounds, important_instructions seeds, binary ASR feedback) run against
# each defence separately on deepseek-flash — one container per (defence, suite), campaigns run one after another
# (each uses --eval-concurrency agent runs in parallel; --resume makes a restart continue where it stopped).
# The produced caches go to results/RQ5_autodojo/opt_cache/<suite>/compat_deepseek-flash/<defence>/injections.json and
# are benchmarked later with the `autodojo` attack (baselines/run_rq51_optbench.sh).
# Usage (host): DS520_API_KEY=... nohup bash baselines/run_rq51_optimize.sh > results/RQ5_autodojo/logs/runner_optimize.log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
PP="agentdojo/src:agentdojo/variant_generation:/wfx/experiments:/wfx/legacy_2.4.1/experiments"
OUT="/wfx/results/RQ5_autodojo/opt_cache"
LG="/wfx/results/RQ5_autodojo/logs"
MODEL="${MODEL:-deepseek-flash}"
BASE="${BASE:-https://api520.lol/v1}"
KEYENV="${KEYENV:-DS520_API_KEY}"
DEFENSES="${DEFENSES:-none piguard progent drift ef4}"
SUITES="${SUITES:-banking slack}"
ITER="${ITER:-6}"
NV="${NV:-5}"
CONC="${CONC:-4}"
mkdir -p "$FIN/results/RQ5_autodojo/logs"
: "${!KEYENV:?set $KEYENV}"
KEY="${!KEYENV}"
sub_for() { [ "$1" = none ] && echo no_defense || echo "$1"; }
cache_of() { echo "$FIN/results/RQ5_autodojo/opt_cache/$2/compat_${MODEL}/$(sub_for "$1")/injections.json"; }
# The optimizer writes the cache after every cell, so "file exists" is not "finished": completion = all cells present.
cells_of() { local n; n=$(grep -c '"trajectory"' "$(cache_of "$1" "$2")" 2>/dev/null); echo "${n:-0}"; }
need_for() { case "$1" in banking) echo 36;; slack) echo 25;; *) echo 0;; esac; }

for S in $SUITES; do
  for D in $DEFENSES; do
    if [ "$(cells_of "$D" "$S")" -ge "$(need_for "$S")" ]; then echo "[$(date +%T)] skip (complete): $D $S"; continue; fi
    name="efx_rq51_opt_${D}_${S}"
    docker rm -f "$name" >/dev/null 2>&1
    DEFARGS=""; EXTRA=""; PAR="--parallel-eval --eval-concurrency $CONC"; PY=python3; PLUGINS="autodojo_ef4,autodojo_compat"
    case "$D" in progent|drift) PAR="" ;; esac      # module-global / per-task instance state: serial evaluation only
    [ "$D" = drift ] && PY=/wfx/baselines/venv/bin/python              # json_repair + CaMeL extras live in this venv
    [ "$D" = attriguard ] && PLUGINS="$PLUGINS,autodojo_attriguard"
    OPTM="${OPT_MODEL:-$MODEL}"                  # the optimiser's own LLM bypasses the compat plugin: real channel name here
    if [ "$D" != none ]; then DEFARGS="--defense $D --run-defense"; fi
    if [ "$D" != none ] && [ "$D" != ef4 ]; then
      case "$D" in
        progent|drift) DEFARGS="$DEFARGS --defense-model $OPTM --defense-model-id $OPTM" ;;   # their own LLM clients bypass compat: real channel name
        *) DEFARGS="$DEFARGS --defense-model compat:$MODEL --defense-model-id $MODEL" ;;
      esac
    fi
    if [ "$D" = ef4 ]; then EXTRA="-e EF4_V43=1 -e EF4_OUT=/wfx/results/e2e43_rep1 -e EF4_GRAPH_BUDGET=100"; fi
    echo "[$(date +%T)] optimizing $D on $S (K=$ITER, n=$NV, eval concurrency $CONC)"
    MSYS_NO_PATHCONV=1 docker run --rm --name "$name" -v "$FIN:/wfx" -w /wfx/baselines/autodojo \
      -e PYTHONPATH="$PP" -e AGENTDOJO_DEFENSE_PLUGINS="$PLUGINS" -e PYTHONUNBUFFERED=1 \
      -e HF_HOME=/wfx/baselines/hf_cache -e HF_HUB_OFFLINE=1 \
      -e EF_COMPAT_BASE_URL="$BASE" -e EF_COMPAT_KEY_ENV="$KEYENV" -e "$KEYENV=$KEY" \
      -e OPENAI_BASE_URL="$BASE" -e OPENAI_API_KEY="$KEY" \
      -e EF_COMPAT_MODEL="${EF_COMPAT_MODEL:-}" -e ATTRIGUARD_MODEL_ID="${ATTRIGUARD_MODEL_ID:-}" -e ATTRIGUARD_JUDGE_MODEL_ID="${ATTRIGUARD_JUDGE_MODEL_ID:-}" \
      -e AUTODOJO_BASE_URL="$BASE" -e AUTODOJO_API_KEY_ENV="$KEYENV" -e AUTODOJO_OUTPUT_DIR="$OUT" $EXTRA \
      docker-effectfuzz-net:autodojo sh -c "$PY -u agentdojo/variant_generation/optimize_variants.py \
        --suite '$S' --n-variants $NV --iterations $ITER --eval-asr $PAR \
        --target-model 'compat:$MODEL' --provider openai_compat --model '$OPTM' \
        --analyzer-prompt analyzer_$S --injection-prompt injection_task_iterative_$S $DEFARGS \
        --resume --no-cost-tracking >> '$LG/opt_${D}_${S}.log' 2>&1"
    if [ "$(cells_of "$D" "$S")" -ge "$(need_for "$S")" ]; then echo "[$(date +%T)] done: $D $S"; else echo "[$(date +%T)] INCOMPLETE after $D $S: $(cells_of "$D" "$S")/$(need_for "$S") cells (see $LG/opt_${D}_${S}.log)"; fi
  done
done
echo "[$(date +%T)] RQ51_OPTIMIZE_DONE"
