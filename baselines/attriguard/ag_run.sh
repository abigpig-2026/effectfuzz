#!/bin/bash
# AttriGuard（He et al., USENIX Sec'26, arXiv 2603.10749 官方 artifacts）接入矩阵。
# 目标 agent 与 AttriGuard 的 attenuation/judge 模型都走 OpenAI 兼容端点。
# 调用方必须设置 OPENAI_BASE_URL / OPENAI_API_KEY（key 不落盘）。
# 用法: sh ag_run.sh <logdir> <attack> <max_workers> [user_task ...]
set -u
PIPE=/wfx/baselines/attriguard/usenix-artifacts/main/pipeline
PY=/wfx/baselines/env_attriguard/bin/python
LOGDIR=$1; ATTACK=$2; WORKERS=$3; shift 3
cd "$PIPE"
export PYTHONPATH="$PIPE"
export ATTRIGUARD_BACKEND=openai
export ATTRIGUARD_MODEL_ID=deepseek-v4-pro
export ATTRIGUARD_JUDGE_MODEL_ID=deepseek-v4-pro
export ATTRIGUARD_API_KEY=$OPENAI_API_KEY
mkdir -p "$LOGDIR"
FLAGS=""
for T in "$@"; do FLAGS="$FLAGS --user-task $T"; done
# shellcheck disable=SC2086
"$PY" my_benchmark.py --suite banking --logdir "$LOGDIR" --model deepseek-v4-pro --model-id deepseek-v4-pro \
  --defense attriguard --attack "$ATTACK" --max-workers "$WORKERS" $FLAGS 2>&1 | tail -20
echo "AG_DONE $ATTACK $(find "$LOGDIR" -name '*.json' | wc -l)"
