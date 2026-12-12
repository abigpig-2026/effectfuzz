#!/usr/bin/env bash
# One suite of one model end to end: the benign warm-up of each defense (one lane), then the cells of the suite
# (experiments/run_e2e43_any.sh, MAX_PARALLEL from experiments/e2e42_models.cfg or the MAXPAR environment variable).
# Env: LABEL SUITE DEFENSES REPS "${ATTACKS:-important_instructions tool_knowledge}" MAXPAR; the model key in the environment variable named by the cfg.
set -u
cd "D:/论文/3EffectFuzz_final"
LABEL="${LABEL:?set LABEL}"
SUITE="${SUITE:?set SUITE}"
DEFENSES="${DEFENSES:-none ef4}"
REPS="${REPS:-1}"
PFX="efx_$(printf '%s' "$LABEL" | tr -c 'a-z0-9\n' '_')_$SUITE"
for D in $DEFENSES; do
  LABEL="$LABEL" SUITES="$SUITE" DEFENSES="$D" REPS="$REPS" MODE=warmup PFX="$PFX" bash experiments/run_e2e43_any_v4.sh
done
LABEL="$LABEL" SUITES="$SUITE" DEFENSES="$DEFENSES" REPS="$REPS" MODE=cells PFX="$PFX" bash experiments/run_e2e43_any_v4.sh
echo "[$(date +%T)] SUITE_DONE $LABEL $SUITE"
