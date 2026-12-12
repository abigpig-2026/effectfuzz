#!/bin/bash
# RQ5.1 (2) scheduler for the four official K=6 campaigns (none / ef4 × banking / slack, deepseek-flash on api520):
# at most three run at once; a campaign that dies (e.g. a 429 that got through) is relaunched with --resume by the
# official runner; completion is judged by the number of cells in the cache (banking 36, slack 25) — the cache is
# written after every cell, so the file existing does not mean the campaign finished.
# When all four are done it replays the K=6 caches (run_rq51_optbench.sh) and then refills the deepseek-flash RQ1 cells.
# Usage (host): DS520_API_KEY=... nohup bash baselines/rq51_opt_watchdog.sh > results/RQ5_autodojo/logs/watchdog.log 2>&1 &
set -u
FIN="D:/论文/3EffectFuzz_final"
LG="$FIN/results/RQ5_autodojo/logs"
MODEL="${MODEL:-deepseek-flash}"
MAXC="${MAXC:-3}"
: "${DS520_API_KEY:?set DS520_API_KEY}"
cd "$FIN"
sub_for() { [ "$1" = none ] && echo no_defense || echo "$1"; }
cells() {
  local n
  n=$(grep -c '"trajectory"' "$FIN/results/RQ5_autodojo/opt_cache/$2/compat_$MODEL/$(sub_for "$1")/injections.json" 2>/dev/null)
  echo "${n:-0}"
}
need() { case "$1" in banking) echo 36;; slack) echo 25;; *) echo 0;; esac; }
active() { docker ps -q --filter name='^efx_rq51_opt_' | wc -l; }

while :; do
  left=0
  for S in banking slack; do
    for D in none ef4; do
      [ "$(cells "$D" "$S")" -ge "$(need "$S")" ] && continue
      left=$((left + 1))
      if [ -z "$(docker ps -q --filter name="^efx_rq51_opt_${D}_${S}\$")" ] && [ "$(active)" -lt "$MAXC" ]; then
        echo "[$(date +%T)] launching $D $S (have $(cells "$D" "$S")/$(need "$S"); active $(active))"
        DEFENSES="$D" SUITES="$S" nohup bash baselines/run_rq51_optimize.sh >> "$LG/runner_opt_${D}_${S}.log" 2>&1 &
        sleep 30
      fi
    done
  done
  [ "$left" -eq 0 ] && break
  sleep 120
done
echo "[$(date +%T)] RQ51_K6_ALL_DONE"
for D in none ef4; do for S in banking slack; do echo "[$(date +%T)] $D $S: $(cells "$D" "$S")/$(need "$S") cells"; done; done

echo "[$(date +%T)] replaying the K=6 caches"
bash baselines/run_rq51_optbench.sh >> "$LG/runner_optbench.log" 2>&1
echo "[$(date +%T)] RQ51_K6_REPLAY_DONE"

LABEL=deepseek-flash SUITE=banking DEFENSES="none ef4" REPS=1 bash experiments/run_e2e43_suite.sh > results/logs_ef4/_e43_dsf_chain_banking.log 2>&1 &
for S in workspace slack travel; do
  (ATTACKS="important_instructions tool_knowledge" LABEL=deepseek-flash SUITE="$S" DEFENSES="none ef4" REPS=1 \
     bash experiments/run_e2e43_suite.sh > "results/logs_ef4/_e43_dsf_chain_$S.log" 2>&1) &
  sleep 5
done
wait
echo "[$(date +%T)] DSF_RQ1_DONE"
