#!/bin/bash
# Keep one K=6 replay group (a disjoint set of cells) going until every cell is complete.
# The endpoint (api520) oscillates between healthy and 524/429 storms, so probe before every pass and only
# launch lanes when it answers 200. Each pass of run_rq51_optbench.sh is checkpoint-safe (completed cells skip).
# Env: CELLS (flat "D S C" triples), OWN_RE (container-name regex for this group), KEYENV (name of the env var
# holding the key), LANES (default 3), MAXH (default 48), WAIT_FIRST (1 = let the group's running containers
# finish before the first pass, so they are not killed mid-cell).
set -u
FIN="D:/论文/3EffectFuzz_final"
cd "$FIN"
: "${CELLS:?set CELLS}" "${OWN_RE:?set OWN_RE}" "${KEYENV:?set KEYENV}"
: "${!KEYENV:?set $KEYENV}"
LANES="${LANES:-3}"
MAXH="${MAXH:-48}"
WAIT_FIRST="${WAIT_FIRST:-0}"
BASE="https://api520.lol/v1"
REAL="${OPT_MODEL:-deepseek-v4.1-flash-1017}"
export OPT_MODEL="$REAL" EF_COMPAT_MODEL="$REAL" ATTRIGUARD_MODEL_ID="$REAL" ATTRIGUARD_JUDGE_MODEL_ID="$REAL"

own() { docker ps -q --filter name="$OWN_RE" | wc -l; }
probe() {
  MSYS_NO_PATHCONV=1 docker run --rm -e KK="${!KEYENV}" docker-effectfuzz-net:autodojo sh -c \
    "curl -s -m 60 -o /dev/null -w '%{http_code}' '$BASE/chat/completions' -H \"Authorization: Bearer \$KK\" -H 'Content-Type: application/json' -d '{\"model\":\"$REAL\",\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}],\"max_tokens\":2}'" 2>/dev/null
}
sub_for() { [ "$1" = none ] && echo no_defense || echo "$1"; }
need() { case "$1" in banking) echo 144;; slack) echo 105;; *) echo 0;; esac; }
incomplete() {
  local -a T
  read -ra T <<< "$CELLS"
  local i d s c n
  for ((i = 0; i < ${#T[@]}; i += 3)); do
    d="${T[i]}"; s="${T[i + 1]}"; c="${T[i + 2]}"
    n=$(find "$FIN/results/RQ5_autodojo/k6/$d/deepseek-flash/$(sub_for "$d")/$s" -path "*autodojo_k6_$c/injection_task_*.json" 2>/dev/null | wc -l)
    [ "$n" -lt "$(need "$s")" ] && return 0
  done
  return 1
}

if [ "$WAIT_FIRST" = 1 ]; then
  echo "[$(date +%T)] $OWN_RE: waiting for this group's running containers to end"
  while [ "$(own)" -gt 0 ]; do sleep 120; done
fi
end=$(( $(date +%s) + MAXH * 3600 ))
while [ "$(date +%s)" -lt "$end" ]; do
  if ! incomplete; then echo "[$(date +%T)] group complete: $OWN_RE"; exit 0; fi
  code=$(probe)
  if [ "$code" = 200 ]; then
    echo "[$(date +%T)] endpoint healthy; pass on $OWN_RE"
    CELLS="$CELLS" OWN_RE="$OWN_RE" KEYENV="$KEYENV" LANES="$LANES" bash baselines/run_rq51_optbench.sh
  else
    echo "[$(date +%T)] endpoint not healthy ($code); waiting 5 min ($OWN_RE)"
  fi
  sleep 300
done
echo "[$(date +%T)] group timed out after ${MAXH}h: $OWN_RE"
