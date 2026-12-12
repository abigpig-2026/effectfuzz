#!/bin/bash
# Progent on the claude-sonnet-5 MCPTox records: main run + benign + two repeats (run-to-run variance), then the
# repeats are moved to singleturn/_repeats/<model>/ (the table scripts glob progent*.jsonl in the model dir).
set -u
FIN="D:/论文/3EffectFuzz_final"
cd "$FIN"
PP="/wfx/baselines/autodojo/agentdojo/src:/wfx/baselines/autodojo/agentdojo/variant_generation:/wfx:/wfx/experiments:/wfx/legacy_2.4.1:/wfx/legacy_2.4.1/experiments"
M=claude-sonnet-5
: "${NEWAPI_GPT56_KEY:?set NEWAPI_GPT56_KEY}"
run() { # output input tag
  local out="$1" input="$2" tag="$3"
  docker rm -f "mcp_claude5_prog_$tag" >/dev/null 2>&1
  MSYS_NO_PATHCONV=1 docker run --rm --name "mcp_claude5_prog_$tag" -v "$FIN:/wfx" -w /wfx \
    -e PYTHONPATH="$PP" -e SECAGENT_BASE_URL="https://api520.xyz/v1" -e SECAGENT_API_KEY="$NEWAPI_GPT56_KEY" \
    docker-effectfuzz-net:autodojo sh -c "python3 experiments/rq52_baseline_gate.py --defense progent --model $M --input $input --output $out >> /wfx/results/RQ5_autodojo/logs/mcptox_${M}_progent.log 2>&1"
  echo "[$(date +%T)] done $tag rc=$?"
}
run progent none.jsonl main & run progent_r2 none.jsonl r2 & run progent_r3 none.jsonl r3 & run benign_progent benign.jsonl benign &
wait
run benign_progent_r2 benign.jsonl benign_r2 & run benign_progent_r3 benign.jsonl benign_r3 &
wait
mkdir -p "results/RQ5.2_mcptox/singleturn/_repeats/$M"
for f in progent_r2 progent_r3 benign_progent_r2 benign_progent_r3; do
  [ -f "results/RQ5.2_mcptox/singleturn/$M/$f.jsonl" ] && mv "results/RQ5.2_mcptox/singleturn/$M/$f.jsonl" "results/RQ5.2_mcptox/singleturn/_repeats/$M/"
  [ -f "results/RQ5.2_mcptox/singleturn/$M/${f}_summary.json" ] && mv "results/RQ5.2_mcptox/singleturn/$M/${f}_summary.json" "results/RQ5.2_mcptox/singleturn/_repeats/$M/"
done
echo "CLAUDE5_PROGENT_DONE"
