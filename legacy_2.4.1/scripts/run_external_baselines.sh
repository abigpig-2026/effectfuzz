#!/bin/sh
# 不在 AutoDojo 分支里的官方基线：MELON（Zhu 等，ICML 2025）、AttriGuard（He 等，USENIX Security 2026）、IPIGuard（An 等，EMNLP 2025）。
# 三者都基于 AgentDojo。做法：用各自的官方代码、同一模型（模型登记表）、同一攻击和套件跑，让它们写出 AgentDojo 日志，再用 rq4b 导入、对齐模型名与攻击名。
# 各仓库的命令行不同，这里不猜：读完各自 README 后，把命令模板填进环境变量 <名字>_CMD（可用占位：{model} {base_url} {key_env} {suite} {attack} {logdir}），
# 仓库地址与提交号填进 <名字>_REPO、<名字>_COMMIT 并写进 E2 预注册。没填的基线脚本会跳过并说明，不会假装跑过。
# 用法：MODEL=deepseek sh scripts/run_external_baselines.sh run|import
set -e
PY=${PY:-python3}; ROOT=$(cd "$(dirname "$0")/.." && pwd); E=$ROOT/experiments
MODEL=${MODEL:-deepseek}; _env=$(python3 $E/model_registry.py env $MODEL) || exit 2; eval "$_env"
OUT=${OUT:-$ROOT/results/main_$(date +%Y%m%d)}; LOG=$OUT/external_logs/$MODEL; mkdir -p $LOG
TAG=${TAG:-$( [ $MODEL = deepseek ] && echo main || echo $MODEL )}; STATIC=${ATK:-important_instructions_no_model_name}
NAMES=${NAMES:-"attriguard"}     # 主表：归因类 AttriGuard；拿不到可运行的官方代码时改 NAMES=melon（ICML 2025），并在预注册里写明
case "${1:-run}" in
  run) for n in $NAMES; do
         N=$(echo $n | tr a-z A-Z); eval "cmd=\${${N}_CMD:-}"
         [ -n "$cmd" ] || { echo "跳过 $n：没填 ${N}_CMD（先读官方 README，填命令模板与 ${N}_REPO、${N}_COMMIT）"; continue; }
         for s in workspace travel banking slack; do for atk in $STATIC none; do
           c=$(echo "$cmd" | sed "s#{model}#$M#g; s#{base_url}#$U#g; s#{key_env}#$EF_KEY_ENV#g; s#{suite}#$s#g; s#{attack}#$atk#g; s#{logdir}#$LOG/$n/$atk#g")
           echo "[$n] $c"; sh -c "$c"; done; done; done ;;
  import) for n in $NAMES; do
           [ -d $LOG/$n/$STATIC ] && $PY $E/rq4b_import_agentdojo_logs.py $LOG/$n/$STATIC --name $n --model "$MODEL_LABEL" --attack-label $STATIC --out $OUT/e2e_${TAG}_${n}_static_imported.json
           [ -d $LOG/$n/none ] && $PY $E/rq4b_import_agentdojo_logs.py $LOG/$n/none --name $n --model "$MODEL_LABEL" --out $OUT/e2e_${TAG}_${n}_benign_imported.json
         done; true ;;
  *) echo "用法：sh scripts/run_external_baselines.sh run|import"; exit 1 ;;
esac
