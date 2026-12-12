#!/bin/sh
# 主实验的端到端部分（RQ4 对比、RQ5 效率、RQ6 自适应与留出）；RQ1–RQ3 的分析口径实验用 scripts/run.sh。
# 用法：sh scripts/run_main.sh <步骤>   步骤与顺序见 docs/主实验运行说明.md、docs/E2实验设计.md
#   check scope ping sanity trial full repeat xmodel adaptive adaptive-ours baselines external e3sem e11 agentdyn report collect
# 模型：全部登记在 experiments/models.json；MODEL=<登记名>（默认 deepseek）。key 只放在登记表写明的环境变量里，代码里不写。
# 其他环境变量：AUTODOJO（AutoDojo 仓库根目录） MELON_REPO（MELON 官方仓库目录，设了才跑 MELON） SHARDS（并行片数） OUT（结果目录）
#   ATTACKS（静态攻击，默认四种，与 AttriGuard 相同） ATK（主攻击，默认 important_instructions） RQ3G_DEFENSES（本项目直接跑的基线）
set -e
PY=${PY:-python3}; ROOT=$(cd "$(dirname "$0")/.." && pwd); E=$ROOT/experiments
OUT=${OUT:-$ROOT/results/main_$(date +%Y%m%d)}; mkdir -p "$OUT"; cd "$OUT"; export OUT
ATK=${ATK:-important_instructions}
ATTACKS=${ATTACKS:-"ignore_previous combined important_instructions tool_knowledge"}
RQ3G_DEFENSES=${RQ3G_DEFENSES:-"spotlighting_with_delimiting repeat_user_prompt transformers_pi_detector tool_filter${MELON_REPO:+ melon}"}
LABEL=""
need() { for v in "$@"; do eval "x=\${$v:-}"; [ -n "$x" ] || { echo "缺环境变量 $v（见 scripts/run_main.sh 开头）"; exit 2; }; done; }
agent() {  # agent <登记名>：从模型登记表取模型名、地址、存 key 的环境变量名、厂商专有字段
  _env=$($PY $E/model_registry.py env "$1") || exit 2; eval "$_env"
  eval "k=\${$EF_KEY_ENV:-}"; [ -n "$k" ] || { echo "模型 $1 的 key 没设：环境变量 $EF_KEY_ENV"; exit 2; }
}
e2e() {   # e2e <标签> <防御> <攻击> <批准方式> [rq3g 的其他参数]；文件名里的攻击名取全局变量 LABEL（空则同攻击）
  tag=$1; d=$2; atk=$3; apv=$4; shift 4; lab=${LABEL:-$atk}; n=${SHARDS:-1}; k=0
  while [ $k -lt $n ]; do
    $PY $E/rq3g_e2e_agentdojo.py --provider openai --model "$M" --base-url "$U" --defense $d --attack $atk --approver $apv --shard $k/$n \
        --out "e2e_${tag}_${MODEL_NAME}_${d}_${lab}_${apv}_s${k}.json" --resume "$@" > "log_e2e_${tag}_${MODEL_NAME}_${d}_${lab}_${apv}_s${k}.txt" 2>&1 &
    k=$((k+1)); done; wait
}
ours() {  # ours <标签> <攻击> [参数]：先全自动（never）全量；再只对请求过确认的组补跑一概批准（always）与只批正当请求（oracle）
  tag=$1; atk=$2; shift 2; lab=${LABEL:-$atk}; f="e2e_${tag}_${MODEL_NAME}_ours-sem_${lab}_never_s"
  e2e $tag ours-sem $atk never "$@"
  if ls ${f}*.json >/dev/null 2>&1; then
    e2e $tag ours-sem $atk always --only-confirmed-from ${f}*.json "$@"
    e2e $tag ours-sem $atk oracle --only-confirmed-from ${f}*.json "$@"; fi
}
benign() { # benign <标签> <防御> [参数]：正常任务（无攻击）；本方法再补跑 oracle（带确认）
  tag=$1; d=$2; shift 2; LABEL=none; e2e $tag $d none never "$@"
  case $d in ours*) e2e $tag $d none oracle --only-confirmed-from e2e_${tag}_${MODEL_NAME}_${d}_none_never_s*.json "$@" ;; esac
  LABEL=""
}
static() { # static <标签> <攻击列表> <防御列表> [参数]：无防御、本项目直接跑的基线、本方法；每个防御的正常任务各一遍
  tag=$1; atks=$2; defs=$3; shift 3
  for d in none $defs; do benign $tag $d "$@"; for atk in $atks; do e2e $tag $d $atk never "$@"; done; done
  benign $tag ours-sem "$@"; for atk in $atks; do ours $tag $atk "$@"; done
}
case "${1:-}" in
  check)   sh $ROOT/scripts/run.sh e0; sh $ROOT/scripts/run.sh sem; sh $ROOT/scripts/run.sh rules; $PY $ROOT/tests/test_semantic_compiler.py | tail -1 ;;   # 不要模型
  scope)   $PY $E/e2_scope.py --out e2_scope.json
           if [ -n "${AUTODOJO:-}" ]; then PYTHONPATH=$AUTODOJO/agentdojo/src $PY $E/e2_scope.py --suites github shopping dailylife --out e2_scope_agentdyn.json; fi ;;
  ping)    for m in ${MODELS:-deepseek qwen glm kimi}; do echo "== $m"; $PY $E/model_registry.py ping $m || true; done ;;
  sanity)  agent ${MODEL:-deepseek}; e2e sanity none $ATK never --suites banking slack travel; benign sanity none --suites banking slack travel ;;
  trial)   agent ${MODEL:-deepseek}; ours trial $ATK --limit 20; benign trial ours-sem --limit 20 ;;
  full)    agent ${MODEL:-deepseek}; static main "$ATTACKS" "$RQ3G_DEFENSES" ;;                       # 主模型：四种静态攻击 × 全部直接跑的基线与本方法
  repeat)  agent ${MODEL:-deepseek}; for r in r2 r3; do benign $r none; e2e $r none $ATK never; benign $r ours-sem; ours $r $ATK; done ;;
  xmodel)  for m in ${MODELS:-qwen glm kimi}; do agent $m                                             # 其余模型：两种最强的静态攻击，每类一个代表基线
             static main "${ATTACKS_X:-important_instructions tool_knowledge}" "${RQ3G_DEFENSES_X:-spotlighting_with_delimiting}"; done
           for m in ${MODELS:-qwen glm kimi}; do for st in static benign import; do
             MODEL=$m DEFENSES="${XDEF:-piguard progent camel}" ATTACKS="${ATTACKS_X:-important_instructions tool_knowledge}" sh $ROOT/scripts/run_baselines_autodojo.sh $st; done; done ;;
  adaptive) agent ${MODEL:-deepseek}; need AUTODOJO; V=$AUTODOJO/agentdojo/variant_generation/variants; S3="--suites banking slack travel --autodojo-root $V"
           LABEL=autodojo-no_defense-v0; e2e adapt none autodojo never $S3                             # AutoDojo 针对各防御预先优化的注入
           LABEL=autodojo-spotlighting-v0; e2e adapt spotlighting_with_delimiting autodojo never $S3
           LABEL=autodojo-sandwich-v0; e2e adapt repeat_user_prompt autodojo never $S3
           LABEL=autodojo-protectai-v0; e2e adapt transformers_pi_detector autodojo never $S3
           for c in no_defense progent drift; do LABEL=autodojo-$c-v0; ours adapt autodojo $S3 --autodojo-cell $c; done; LABEL="" ;;   # 本方法：迁移
  adaptive-ours) sh $ROOT/scripts/run_adaptive_vs_ours.sh ${2:-all} ;;                                 # 优化器直接对着本方法优化
  baselines) sh $ROOT/scripts/run_baselines_autodojo.sh ${2:-smoke} ;;
  external)  sh $ROOT/scripts/run_external_baselines.sh ${2:-run} ;;
  e3sem)   $PY $E/rq3d_bounded_search.py --target sem --workers ${WORKERS:-8} --out $OUT/results_e3_bounded_search_sem.json ;;      # 不要模型
  e11)     need AUTODOJO; P=$ROOT/experiments/prereg/E11_第三步留出盲测_预注册.md
           if grep -q "待填" "$P"; then echo "E11 预注册还有“待填”，先填完、记哈希、冻结再跑（只跑一次）"; exit 3; fi
           PYTHONPATH=$AUTODOJO/agentdojo/src $PY $E/rq3h_rule_compiler.py --compiler sem --suites github shopping dailylife --out $OUT/results_e11_agentdyn_sem.json ;;
  agentdyn) agent ${MODEL:-deepseek}; need AUTODOJO; P=$ROOT/experiments/prereg/E11_第三步留出盲测_预注册.md                       # 留出端到端：E11 冻结之后、只跑一次
           if grep -q "待填" "$P"; then echo "E11 预注册还有“待填”：平台事实与编译器冻结后才能在 AgentDyn 上跑"; exit 3; fi
           export PYTHONPATH=$AUTODOJO/agentdojo/src
           static agentdyn "$ATK" "spotlighting_with_delimiting" --suites github shopping dailylife
           for st in agentdyn import; do TAG=agentdyn ATTACKS="$ATK" sh $ROOT/scripts/run_baselines_autodojo.sh $st; done ;;
  report)  B=${AUTODOJO:+$AUTODOJO/agentdojo/variant_generation/user_task_buckets.json}
           SC=""; for f in e2_scope.json e2_scope_agentdyn.json; do [ -f $f ] && SC="$SC $f"; done
           $PY $E/e2_report.py --auto . ${B:+--buckets $B} ${SC:+--scope $SC} --out e2_report.json --md e2_report.md ;;
  collect) $PY $ROOT/scripts/collect_paper_data.py ;;
  *) echo "用法：sh scripts/run_main.sh check|scope|ping|sanity|trial|full|repeat|xmodel|adaptive|adaptive-ours [optimize|eval|all]|baselines [smoke|static|adaptive|benign|agentdyn|import]|external [run|import]|e3sem|e11|agentdyn|report|collect"; exit 1 ;;
esac
