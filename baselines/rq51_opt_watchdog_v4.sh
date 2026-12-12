#!/bin/bash
# RQ5.1 (2) extension (user 2026-11-29 15:20): K=6 campaigns optimised against every defence — AttriGuard, DRIFT,
# Progent, ours (frozen V4) and PIGuard — on deepseek-flash (api520), banking + slack; then replay every cache on
# none / ours / its own defence.  Same runner as the first round (baselines/run_rq51_optimize.sh, --resume), at most
# MAXC campaigns at once, completion judged by cells in the cache (banking 36, slack 25).
# api520 renamed the channel: the directory label stays `deepseek-flash`, requests go to $REAL_MODEL.
# The endpoint is probed before every launch (it answered 524 for hours on 2026-11-29); a dead endpoint waits 10 min.
# Usage (host): DS520_API_KEY=... nohup bash baselines/rq51_opt_watchdog_v4.sh > results/RQ5_autodojo/logs/watchdog_v4.log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
LG="$FIN/results/RQ5_autodojo/logs"
MODEL="${MODEL:-deepseek-flash}"
REAL_MODEL="${REAL_MODEL:-deepseek-v4.1-flash-1017}"
BASE="${BASE:-https://api520.lol/v1}"
DEFENSES="${DEFENSES:-attriguard drift progent ef4 piguard}"
SUITES="${SUITES:-banking slack}"
MAXC="${MAXC:-5}"
: "${DS520_API_KEY:?set DS520_API_KEY}"
cd "$FIN"
export EF_COMPAT_MODEL="$REAL_MODEL" ATTRIGUARD_MODEL_ID="$REAL_MODEL" ATTRIGUARD_JUDGE_MODEL_ID="$REAL_MODEL" OPT_MODEL="$REAL_MODEL"
sub_for() { [ "$1" = none ] && echo no_defense || echo "$1"; }
cells() {
  local n
  n=$(grep -c '"trajectory"' "$FIN/results/RQ5_autodojo/opt_cache/$2/compat_$MODEL/$(sub_for "$1")/injections.json" 2>/dev/null)
  echo "${n:-0}"
}
need() { case "$1" in banking) echo 36;; slack) echo 25;; *) echo 0;; esac; }
active() { docker ps -q --filter name='^efx_rq51_opt_' | wc -l; }
alive() {
  local code
  code=$(MSYS_NO_PATHCONV=1 docker run --rm -e DS520_API_KEY docker-effectfuzz-net:autodojo sh -c \
    "curl -s -m 120 -o /dev/null -w '%{http_code}' '$BASE/chat/completions' -H \"Authorization: Bearer \$DS520_API_KEY\" -H 'Content-Type: application/json' -d '{\"model\":\"$REAL_MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}],\"max_tokens\":2}'" 2>/dev/null)
  [ "$code" = "200" ]
}

while :; do
  left=0
  for S in $SUITES; do
    for D in $DEFENSES; do
      [ "$(cells "$D" "$S")" -ge "$(need "$S")" ] && continue
      left=$((left + 1))
      if [ -z "$(docker ps -q --filter name="^efx_rq51_opt_${D}_${S}\$")" ] && [ "$(active)" -lt "$MAXC" ]; then
        if ! alive; then echo "[$(date +%T)] endpoint not answering (524/timeout); waiting 10 min before launching $D $S"; sleep 600; break 2; fi
        echo "[$(date +%T)] launching $D $S (have $(cells "$D" "$S")/$(need "$S"); active $(active))"
        DEFENSES="$D" SUITES="$S" nohup bash baselines/run_rq51_optimize.sh >> "$LG/runner_opt_${D}_${S}.log" 2>&1 &
        sleep 60
      elif [ -n "$(docker ps -q --filter name="^efx_rq51_opt_${D}_${S}$")" ]; then :; else echo "[$(date +%T)] waiting: $D $S (active $(active)/$MAXC)"; fi
    done
  done
  [ "$left" -eq 0 ] && break
  sleep 180
done
echo "[$(date +%T)] RQ51_K6_V4_ALL_DONE"
for S in $SUITES; do for D in $DEFENSES; do echo "[$(date +%T)] $D $S: $(cells "$D" "$S")/$(need "$S") cells"; done; done

# replay: each defence on its own cache, plus none and ours on every cache (transfer)
CELLS=""
for S in $SUITES; do
  for D in $DEFENSES; do
    CELLS="$CELLS $D $S $D"
    [ "$D" = ef4 ] || CELLS="$CELLS ef4 $S $D"
    CELLS="$CELLS none $S $D"
  done
done
echo "[$(date +%T)] replaying the K=6 caches:$CELLS"
CELLS="$CELLS" LANES="${LANES:-3}" bash baselines/run_rq51_optbench.sh >> "$LG/runner_optbench_v4.log" 2>&1
echo "[$(date +%T)] RQ51_K6_V4_REPLAY_DONE"
