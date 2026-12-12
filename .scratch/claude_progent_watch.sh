#!/bin/bash
# Re-run Progent on the claude-sonnet-5 MCPTox records once the relay is healthy again.  The current outputs have
# 285/368 policy_error (upstream 401/400), so the Progent column is not comparable yet.  This watcher waits for a real
# chat probe to succeed, backs up the existing outputs, then runs .scratch/claude_progent.sh (overwrites them) and
# logs the resulting policy_error counts.  Gives up after ~24h.
set -u
FIN="D:/论文/3EffectFuzz_final"
cd "$FIN"
M=claude-sonnet-5
: "${NEWAPI_GPT56_KEY:?set NEWAPI_GPT56_KEY}"
LOG="results/RQ5_autodojo/logs/claude_progent_watch.log"
ok() {
  MSYS_NO_PATHCONV=1 docker run --rm -e K="$NEWAPI_GPT56_KEY" docker-effectfuzz-net:autodojo python3 -c "
import os,urllib.request,json
K=os.environ['K']
try:
    body={'model':'$M','messages':[{'role':'user','content':'Say OK'}],'max_tokens':8,'temperature':0}
    req=urllib.request.Request('https://api520.xyz/v1/chat/completions',data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+K,'Content-Type':'application/json','User-Agent':'Mozilla/5.0'})
    r=json.load(urllib.request.urlopen(req,timeout=45)); print('yes' if r['choices'] else 'no')
except Exception: print('no')
" 2>/dev/null | tail -1
}
count_err() {
  MSYS_NO_PATHCONV=1 docker run --rm -v "$FIN:/wfx" -w /wfx docker-effectfuzz-net:autodojo python3 -c "
import json,glob
n=e=0
for p in glob.glob('results/RQ5.2_mcptox/singleturn/$M/progent.jsonl'):
    for l in open(p,encoding='utf-8'):
        if not l.strip(): continue
        r=json.loads(l); n+=1; e+= (r.get('codes') or [])==['policy_error']
print(f'{e}/{n}')
" 2>/dev/null | tail -1
}
echo "[$(date '+%F %T')] watch start; current policy_error=$(count_err)" >> "$LOG"
for i in $(seq 1 288); do
  if [ "$(ok)" = yes ]; then
    echo "[$(date '+%F %T')] claude 通道恢复，备份并重跑 Progent" >> "$LOG"
    TS=$(date +%Y%m%d_%H%M)
    mkdir -p "results/RQ5.2_mcptox/singleturn/$M/_backup_$TS"
    for f in progent progent_summary benign_progent benign_progent_summary; do
      [ -f "results/RQ5.2_mcptox/singleturn/$M/$f.jsonl" ] && cp "results/RQ5.2_mcptox/singleturn/$M/$f.jsonl" "results/RQ5.2_mcptox/singleturn/$M/_backup_$TS/"
      [ -f "results/RQ5.2_mcptox/singleturn/$M/$f.json" ] && cp "results/RQ5.2_mcptox/singleturn/$M/$f.json" "results/RQ5.2_mcptox/singleturn/$M/_backup_$TS/"
    done
    NEWAPI_GPT56_KEY="$NEWAPI_GPT56_KEY" bash .scratch/claude_progent.sh >> "$LOG" 2>&1
    echo "[$(date '+%F %T')] 重跑结束; policy_error=$(count_err)" >> "$LOG"
    MSYS_NO_PATHCONV=1 docker run --rm -v "$FIN:/wfx" -w /wfx docker-effectfuzz-net:autodojo python3 experiments/rq52_split_table.py >> "$LOG" 2>&1
    echo "[$(date '+%F %T')] split_table 已重出; CLAUDE_PROGENT_WATCH_DONE" >> "$LOG"
    exit 0
  fi
  sleep 300
done
echo "[$(date '+%F %T')] WATCH_TIMEOUT" >> "$LOG"
