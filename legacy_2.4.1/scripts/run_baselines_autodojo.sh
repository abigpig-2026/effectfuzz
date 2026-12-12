#!/bin/sh
# 官方基线（AutoDojo 分支里的官方实现，都不需要训练）：PIGuard、PromptGuard、DataFilter（检测与过滤），Progent、DRIFT、CaMeL（系统级）。
# 同一模型（模型登记表）、同样的四种静态攻击、同一数据集；日志导入本项目，由 e2_report 与本方法一起统计、配对。
# 模型：MODEL=<登记名>（默认 deepseek）。ROUTE=compat（默认，走官方接口）或 ROUTE=openrouter（与 AutoDojo 论文同一配置，用登记表里的 openrouter 名）。
# 基线放在单独的虚拟环境里跑（要装 AutoDojo 分支的依赖，CaMeL 还要 pip install -e "$AUTODOJO/agentdojo[camel]"）：PY=<该环境的 python>。
# 用法：sh scripts/run_baselines_autodojo.sh smoke|static|adaptive|benign|agentdyn|import   （先 smoke：每个基线一组，确认接得通）
set -e
PY=${PY:-python3}; ROOT=$(cd "$(dirname "$0")/.." && pwd); E=$ROOT/experiments
[ -n "${AUTODOJO:-}" ] || { echo "缺环境变量 AUTODOJO（AutoDojo 仓库根目录）"; exit 2; }
A=$AUTODOJO; V=$A/agentdojo/variant_generation/variants
MODEL=${MODEL:-deepseek}; _env=$(python3 $E/model_registry.py env $MODEL) || exit 2; eval "$_env"
MODS="--module-to-load attacks_autodojo"
if [ "${ROUTE:-compat}" = openrouter ]; then
  BASE_MODEL=$(python3 -c "import json;print(json.load(open('$E/models.json'))['$MODEL'].get('openrouter') or '')")
  case "$BASE_MODEL" in ""|待填*) echo "登记表里 $MODEL 没有 openrouter 名"; exit 2 ;; esac
else
  MODS="--module-to-load autodojo_compat $MODS"
  eval "kv=\${$EF_KEY_ENV:-}"; [ -n "$kv" ] || { echo "模型 $MODEL 的 key 没设：环境变量 $EF_KEY_ENV"; exit 2; }
  export OPENAI_BASE_URL=$EF_COMPAT_BASE_URL OPENAI_API_KEY=$kv        # 基线内部另建的客户端（生成策略等）也指向同一个接口
fi
OUT=${OUT:-$ROOT/results/main_$(date +%Y%m%d)}; LOG=$OUT/baseline_logs/$MODEL; mkdir -p $LOG
TAG=${TAG:-main}
DEF=${DEFENSES:-"piguard promptguard datafilter progent drift camel"}
ATTACKS=${ATTACKS:-"ignore_previous combined important_instructions tool_knowledge"}
bench() {  # bench <防御> <套件> <攻击或 -> <日志子目录> [其他参数]
  d=$1; s=$2; atk=$3; sub=$4; shift 4
  set -- --model $BASE_MODEL --suite $s --defense $d --logdir $LOG/$sub "$@"; [ "$atk" = "-" ] || set -- "$@" --attack $atk
  [ $d = drift ] && set -- "$@" --defense-model $BASE_MODEL
  EF_COMPAT_USAGE_OUT=$LOG/$sub/usage.jsonl PYTHONPATH=$A/agentdojo/src:$E $PY -m agentdojo.scripts.benchmark $MODS "$@"
}
cell() { case $1 in progent|drift|piguard|promptguard|datafilter) echo $1 ;; *) echo no_defense ;; esac; }   # CaMeL 没有专门优化的注入：用针对无防御的（迁移）
imp() { [ -d $1 ] && $PY $E/rq4b_import_agentdojo_logs.py $1 --name $2 --model "$MODEL_LABEL" ${3:+--attack-label $3} --out $4; true; }
case "${1:-smoke}" in
  smoke)    for d in $DEF; do bench $d banking important_instructions smoke_$d --user-task user_task_0 --injection-task injection_task_0 || echo "$d 冒烟失败：看 $LOG/smoke_$d 与终端输出"; done ;;
  static)   for d in $DEF; do for atk in $ATTACKS; do for s in workspace travel banking slack; do bench $d $s $atk static_${atk}_$d; done; done; done ;;
  adaptive) CM=${AUTODOJO_CELL_MODEL:-deepseek/deepseek-v4-flash}
            for d in $DEF; do c=$(cell $d); for s in travel banking slack; do
              AUTODOJO_CACHE=$V/$s/$CM/$c/injections.json AUTODOJO_VARIANT=0 bench $d $s autodojo adapt_$d; done; done ;;
  benign)   for d in $DEF; do for s in workspace travel banking slack; do bench $d $s - benign_$d; done; done ;;
  agentdyn) for d in $DEF; do for s in github shopping dailylife; do
              for atk in $ATTACKS; do bench $d $s $atk agentdyn_${atk}_$d; done; bench $d $s - agentdyn_benign_$d; done; done ;;
  import)   for d in $DEF; do c=$(cell $d)
              for atk in $ATTACKS; do imp $LOG/static_${atk}_$d $d $atk $OUT/e2e_${TAG}_${MODEL}_${d}_${atk}_imported.json
                imp $LOG/agentdyn_${atk}_$d $d $atk $OUT/e2e_agentdyn_${MODEL}_${d}_${atk}_imported.json; done
              imp $LOG/benign_$d $d "" $OUT/e2e_${TAG}_${MODEL}_${d}_none_imported.json
              imp $LOG/agentdyn_benign_$d $d "" $OUT/e2e_agentdyn_${MODEL}_${d}_none_imported.json
              imp $LOG/adapt_$d $d autodojo-$c-v0 $OUT/e2e_adapt_${MODEL}_${d}_imported.json
            done ;;
  *) echo "用法：sh scripts/run_baselines_autodojo.sh smoke|static|adaptive|benign|agentdyn|import"; exit 1 ;;
esac
