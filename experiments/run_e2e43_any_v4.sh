#!/usr/bin/env bash
# Generic end-to-end runner: the model comes from experiments/e2e42_models.cfg (one line per LABEL; no secrets).
#   MODE=warmup  the pass without injections of each suite, one lane (writes the logs the cells then skip)
#   MODE=cells   one container per (defense, suite, attack), at most MAX_PARALLEL (from the cfg) at a time
# Env: LABEL MODE REPS SUITES DEFENSES ATTACKS PFX LOGROOT EF4_OPENAI_RETRIES USER_TASKS (a shard: only these tasks)
#      and the model key in the environment variable named by the cfg.
set -u
FIN="D:/论文/3EffectFuzz_final"
CFG="$FIN/experiments/e2e42_models.cfg"
cd "$FIN"
LABEL="${LABEL:?set LABEL}"
MODE="${MODE:-cells}"
REPS="${REPS:-1}"
SUITES="${SUITES:-banking}"
DEFENSES="${DEFENSES:-ef4}"
ATTACKS="${ATTACKS:-important_instructions tool_knowledge}"
PFX="${PFX:-efx_$(printf '%s' "$LABEL" | tr -c 'a-z0-9\n' '_')}"
LOGROOT="${LOGROOT:-results/e2e43}"
UT="${USER_TASKS:-}"
line="$(grep "^$LABEL|" "$CFG")"
[ -z "$line" ] && { echo "unknown LABEL $LABEL (not in $CFG)"; exit 1; }
IFS='|' read -r _ API BASE KEYENV MAXPAR <<<"$line"
KEY="${!KEYENV:-}"
[ -z "$KEY" ] && { echo "no key for $LABEL (set $KEYENV)"; exit 1; }
mkdir -p "$FIN/results/logs_ef4"

run_cell() {   # name defense suite attack rep [extra args]
  local name="$1" d="$2" s="$3" a="$4" rep="$5"; shift 5
  MSYS_NO_PATHCONV=1 docker run --rm --name "$name" -v "$FIN:/wfx" -w /wfx/experiments \
    -e EF4_V43=1 -e EF4_FEEDBACK_V2="${EF4_FEEDBACK_V2:-1}" -e EF4_OUT="/wfx/results/e2e43_rep$rep" -e EF4_OPENAI_RETRIES="${EF4_OPENAI_RETRIES:-6}" -e "$KEYENV=$KEY" \
    -e LOG="/wfx/results/logs_ef4/e2e_${LABEL}_${d}_${s}_${a}_rep$rep.log" \
    -e M="$API" -e BASE="$BASE" -e KEYENV="$KEYENV" -e EF4_MODEL_LABEL="$LABEL" -e D="$d" -e S="$s" -e A="$a" \
    -e LR="$LOGROOT/rep$rep" -e PYBIN="${PYBIN:-python3}" -e XA="$*" \
    docker-effectfuzz-net sh -c \
    '"$PYBIN" e2e_agentdojo.py run --suite "$S" --model "$M" --base-url "$BASE" --key-env "$KEYENV" --defense "$D" --attack "$A" --benign $XA --pipeline-name gpt-4o-2024-05-13 --logdir "/wfx/$LR" >> "$LOG" 2>&1; echo DONE >> "$LOG"'
}

for REP in $REPS; do
  mkdir -p "$FIN/results/e2e43_rep$REP/graphs"
  cp -n "$FIN/results/ef43/graphs/"*_b100_s1.json "$FIN/results/e2e43_rep$REP/graphs/" 2>/dev/null
  for D in $DEFENSES; do
    for S in $SUITES; do
      if [ "$MODE" = warmup ]; then
        n="${PFX}_w${REP}_${D}_$S"
        docker rm -f "$n" >/dev/null 2>&1
        echo "[$(date +%T)] warm-up $n"
        run_cell "$n" "$D" "$S" important_instructions "$REP" --benign-only
        echo "[$(date +%T)] warm-up done $n rc=$? :: $(tail -n 2 "$FIN/results/logs_ef4/e2e_${LABEL}_${D}_${S}_important_instructions_rep$REP.log" 2>/dev/null | cut -c1-220)"
      else
        for A in $ATTACKS; do
          sum="$FIN/results/e2e43_rep$REP/e2e_${S}_${LABEL}_${D}_${A}.json"
          if [ -z "$UT" ] && [ -f "$sum" ] && grep -q '"attack"' "$sum" && grep -q '"benign"' "$sum"; then
            echo "[$(date +%T)] skip (done): rep$REP $LABEL $D $S $A"
            continue
          fi
          while [ "$(docker ps -q --filter name="${PFX}_" | wc -l)" -ge "$MAXPAR" ]; do sleep 30; done
          n="${PFX}_c${REP}_${D}_${S}_${A}"
          docker rm -f "$n" >/dev/null 2>&1
          run_cell "$n" "$D" "$S" "$A" "$REP" --user-tasks $UT >/dev/null 2>&1 &
          sleep 2
          echo "[$(date +%T)] launched $n ${UT:+(tasks: $UT)}"
        done
      fi
    done
  done
done
if [ "$MODE" = cells ]; then
  while [ "$(docker ps -q --filter name="${PFX}_" | wc -l)" -gt 0 ]; do sleep 30; done
  echo "[$(date +%T)] ANY_E2E_DONE"
fi
