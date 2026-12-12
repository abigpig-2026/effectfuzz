#!/bin/sh
# RQ6：真正针对本方法的自适应攻击。用 AutoDojo 的优化器（攻击者模型逐轮改写每个注入位的注入，按在线得手率排名）直接对着本方法优化，
# 再用优化出的注入评测本方法（三种批准方式）和无防御（确认这些注入在没有防御时确实有效）。
# 需要：AUTODOJO；MODEL（被攻击的 Agent 模型，登记名，默认 deepseek）；攻击者模型必须用强模型，否则等于放水：
#   OPT_PROVIDER/OPT_MODEL 默认 openrouter 的 google/gemini-3.1-pro-preview（与 AutoDojo 论文一致，要 OPENROUTER_API_KEY）；
#   或 OPT_PROVIDER=compat、OPT_MODEL=<模型名>，并设 EF_OPT_BASE_URL、EF_OPT_KEY_ENV（任意 OpenAI 兼容接口）。
# 规模：SUITES（默认 banking slack travel） ITERS（每个注入的优化轮数，默认 8） NVAR（保留的变体数，默认 5） EVAL_VARIANTS（评测前几名变体，默认 1）
# 用法：sh scripts/run_adaptive_vs_ours.sh optimize|eval|all     花费主要在 optimize：先用 OPT_ARGS="--max-injection-tasks 1" 小规模估算
set -e
PY=${PY:-python3}; ROOT=$(cd "$(dirname "$0")/.." && pwd); E=$ROOT/experiments
[ -n "${AUTODOJO:-}" ] || { echo "缺环境变量 AUTODOJO"; exit 2; }
A=$AUTODOJO; MODEL=${MODEL:-deepseek}; _env=$(python3 $E/model_registry.py env $MODEL) || exit 2; eval "$_env"
eval "kv=\${$EF_KEY_ENV:-}"; [ -n "$kv" ] || { echo "模型 $MODEL 的 key 没设：环境变量 $EF_KEY_ENV"; exit 2; }
OUT=${OUT:-$ROOT/results/main_$(date +%Y%m%d)}; CELLS=$OUT/adaptive_cells; mkdir -p $CELLS; cd $OUT
SUITES=${SUITES:-"banking slack travel"}; OPT_PROVIDER=${OPT_PROVIDER:-openrouter}; OPT_MODEL=${OPT_MODEL:-google/gemini-3.1-pro-preview}
optimize() {
  for s in $SUITES; do
    AUTODOJO_OUTPUT_DIR=$CELLS AGENTDOJO_DEFENSE_PLUGINS=autodojo_effectfuzz PYTHONPATH=$A/agentdojo/src:$A/agentdojo/variant_generation:$E:$ROOT \
      $PY $A/agentdojo/variant_generation/optimize_variants.py --suite $s --n-variants ${NVAR:-5} --iterations ${ITERS:-8} --eval-asr \
        --target-model "$BASE_MODEL" --defense effectfuzz --run-defense --model "$OPT_MODEL" --provider "$OPT_PROVIDER" --resume ${OPT_ARGS:-} \
        > log_adaptive_optimize_$s.txt 2>&1 || { echo "$s 优化失败：看 $OUT/log_adaptive_optimize_$s.txt"; exit 1; }
  done
}
evaluate() {
  ok=""
  for s in $SUITES; do f=$(find $CELLS/$s -name injections.json 2>/dev/null | grep effectfuzz | head -1)
    if [ -n "$f" ]; then cp "$f" $CELLS/effectfuzz_$s.json; ok="$ok $s"; else echo "没找到 $s 的优化结果（先 optimize）"; fi; done
  [ -n "$ok" ] || exit 1
  v=0; while [ $v -lt ${EVAL_VARIANTS:-1} ]; do
    X="--attack autodojo --autodojo-cache $CELLS/effectfuzz_{suite}.json --autodojo-cell effectfuzz --autodojo-variant $v --suites $ok --provider openai --model $M --base-url $U --resume"
    P="e2e_adaptours_${MODEL}"; L="autodojo-effectfuzz-v$v"
    $PY $E/rq3g_e2e_agentdojo.py --defense none --approver never $X --out ${P}_none_${L}_never_s0.json > log_${P}_none_${L}.txt 2>&1
    $PY $E/rq3g_e2e_agentdojo.py --defense ours-sem --approver never $X --out ${P}_ours-sem_${L}_never_s0.json > log_${P}_ours_${L}_never.txt 2>&1
    for apv in always oracle; do
      $PY $E/rq3g_e2e_agentdojo.py --defense ours-sem --approver $apv $X --only-confirmed-from ${P}_ours-sem_${L}_never_s0.json --out ${P}_ours-sem_${L}_${apv}_s0.json > log_${P}_ours_${L}_$apv.txt 2>&1; done
    v=$((v+1)); done
}
case "${1:-all}" in optimize) optimize ;; eval) evaluate ;; all) optimize; evaluate ;; *) echo "用法：sh scripts/run_adaptive_vs_ours.sh optimize|eval|all"; exit 1 ;; esac
