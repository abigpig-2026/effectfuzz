#!/bin/bash
# Resume sol's Table 1 whenever api520 makes gpt-5.6-sol available again (the key's group config has been flapping:
# luna lost its upstream quota, sol was added then removed).  Poll /v1/models + one real chat probe; when the model
# answers, run the checkpoint-safe launcher once and re-check.  Stop when all 2,334 cells exist or after ~24h.
set -u
FIN="D:/论文/3EffectFuzz_final"
cd "$FIN"
M=gpt-5.6-sol
: "${NEWAPI_GPT56_KEY:?set NEWAPI_GPT56_KEY}"
LOG="results/RQ5_autodojo/logs/sol_watch.log"
need() { find "results/RQ5_autodojo/library_v3/$1/$M" -name 'injection_task_*.json' 2>/dev/null | wc -l; }
total() { local t=0; for D in none ef4 piguard progent drift attriguard; do t=$((t + $(need $D))); done; echo $t; }
available() {
  MSYS_NO_PATHCONV=1 docker run --rm -e K="$NEWAPI_GPT56_KEY" docker-effectfuzz-net:autodojo python3 -c "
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
    if ps -ef | grep "run_rq51_library_v3.sh" | grep -v grep >/dev/null; then
      echo "[$(date +%T)] launcher already running" >> "$LOG"
    else
      echo "[$(date +%T)] sol available; (re)launching launcher (cells=$(total))" >> "$LOG"
      MODEL=$M BASE=https://api520.xyz/v1 KEYENV=NEWAPI_GPT56_KEY DEFENSES="none ef4 piguard progent drift attriguard" \
        SUITES="banking slack travel" LANES=5 CAP=2000 PASSES=8 EF_COMPAT_OUTER_RETRIES=120 \
        bash baselines/run_rq51_library_v3.sh >> results/RQ5_autodojo/logs/runner_library_gpt-5.6-sol.log 2>&1
      echo "[$(date +%T)] launcher exited; cells=$(total)" >> "$LOG"
    fi
  fi
  sleep 480
done
echo "[$(date '+%F %T')] WATCH_END cells=$(total)/2334" >> "$LOG"
