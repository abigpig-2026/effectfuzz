#!/bin/bash
# Keep the K=6 replay (baselines/run_rq51_optbench.sh) alive through upstream outages (api520 answered 522 to
# every request from 2026-11-28 23:29): that runner launches each incomplete cell once and exits, so relaunch it
# every INTERVAL seconds until all six cells are complete.  Cells are checkpoint-safe.  A running instance is
# waited for first, so this can be armed while the original runner is still alive.
# Usage (host): DS520_API_KEY=... nohup bash baselines/k6_until_full.sh > results/RQ5_autodojo/logs/runner_optbench_loop.log 2>&1 &
set -u
cd "D:/论文/3EffectFuzz_final"
HOUT="results/RQ5_autodojo/k6"
MODEL="${MODEL:-deepseek-flash}"
INTERVAL="${INTERVAL:-900}"
ROUNDS="${ROUNDS:-40}"
CELLS="none:banking:no_defense none:slack:no_defense ef4:banking:no_defense ef4:slack:no_defense ef4:banking:ef4 ef4:slack:ef4"
need_for() { case "$1" in banking) echo 144;; slack) echo 105;; *) echo 0;; esac; }
sub_for() { [ "$1" = none ] && echo no_defense || echo "$1"; }
n_files() { find "$HOUT/$1/$MODEL/$(sub_for "$1")/$2" -path "*autodojo_k6_$3/injection_task_*.json" 2>/dev/null | wc -l; }
short() { for c in $CELLS; do IFS=: read -r D S C <<< "$c"; n="$(n_files "$D" "$S" "$C")"; [ "$n" -ge "$(need_for "$S")" ] || echo -n "$D/$S/$C=$n "; done; }
while ps -ef | grep '[b]aselines/run_rq51_optbench.sh' >/dev/null; do
  echo "[$(date +%T)] waiting for the running optbench: $(short)"
  sleep 120
done
for i in $(seq 1 "$ROUNDS"); do
  s="$(short)"
  [ -z "$s" ] && break
  echo "[$(date +%T)] round $i: short $s"
  bash baselines/run_rq51_optbench.sh
  s="$(short)"
  [ -z "$s" ] && break
  sleep "$INTERVAL"
done
echo "[$(date +%T)] K6_UNTIL_FULL_EXIT short='$(short)'"
