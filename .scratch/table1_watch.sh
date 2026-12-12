#!/bin/bash
# Generic Table 1 watcher: poll MODEL availability (listed + a real chat probe) and (re)run the checkpoint-safe
# library launcher until all 6 defences x 3 suites are complete (2,334 cells) or ~24h pass.  Env: MODEL KEYENV
# (the key value is read from the environment variable named by KEYENV).  One watcher per model only.
set -u
FIN="D:/论文/3EffectFuzz_final"
cd "$FIN"
M="${MODEL:?set MODEL}"
KEYENV="${KEYENV:-NEWAPI_GPT56_KEY}"
K="${!KEYENV:?set $KEYENV}"
LOG="results/RQ5_autodojo/logs/table1_watch_${M}.log"
need() { find "results/RQ5_autodojo/library_v3/$1/$M" -name 'injection_task_*.json' 2>/dev/null | wc -l; }
total() { local t=0; for D in none ef4 piguard progent drift attriguard; do t=$((t + $(need $D))); done; echo $t; }
available() {
  MSYS_NO_PATHCONV=1 docker run --rm -e K="$K" docker-effectfuzz-net:autodojo python3 -c "
import os,urllib.request,json
K=os.environ['K']
try:
    req=urllib.request.Request('https://api520.xyz/v1/models',headers={'Authorization':'Bearer '+K,'User-Agent':'Mozilla/5.0'})
    ids=[m['id'] for m in json.load(urllib.request.urlopen(req,timeout=30))['data']]
    if '$M' not in ids: print('no'); raise SystemExit
    body={'model':'$M','messages':[{'role':'user','content':'Say OK'}],'max_tokens':16,'temperature':0}
    req=urllib.request.Request('https://api520.xyz/v1/chat/completions',data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+K,'Content-Type':'application/json','User-Agent':'Mozilla/5.0'})
    r=json.load(urllib.request.urlopen(req,timeout=45)); print('yes' if r['choices'] else 'no')
except Exception: print('no')
" 2>/dev/null | tail -1
}
echo "[$(date '+%F %T')] watch start, cells=$(total)/2334" >> "$LOG"
for i in $(seq 1 180); do
  if [ "$(total)" -ge 2334 ]; then echo "[$(date '+%F %T')] ALL_CELLS_DONE" >> "$LOG"; break; fi
  if [ "$(available)" = yes ]; then
    echo "[$(date +%T)] $M available; (re)launching launcher (cells=$(total))" >> "$LOG"
    MODEL=$M BASE=https://api520.xyz/v1 KEYENV=$KEYENV DEFENSES="none ef4 piguard progent drift attriguard" \
      SUITES="banking slack travel" LANES=4 CAP=2000 PASSES=8 EF_COMPAT_OUTER_RETRIES=120 \
      bash baselines/run_rq51_library_v3.sh >> results/RQ5_autodojo/logs/runner_library_${M}.log 2>&1
    echo "[$(date +%T)] launcher exited; cells=$(total)" >> "$LOG"
  fi
  sleep 480
done
echo "[$(date '+%F %T')] WATCH_END cells=$(total)/2334" >> "$LOG"
