#!/bin/sh
# 按研究问题运行。用法（容器里，仓库根目录）：sh scripts/run.sh <命令>
#   rq1 … rq6   跑这个研究问题里全部不要模型的实验
#   all         rq1 到 rq6 依次全跑（单核约 4 到 8 小时；E3 有界搜索可用 WORKERS=8 加速）
#   e0          复现并自动对照预期
#   compile <模型> [openai|anthropic] [base_url]       RQ3 的选择题编译（要模型）
#   e2e <模型> <防御> [openai|anthropic] [base_url]    RQ3、RQ4 的端到端：oracle、never、always 三遍并合并（要模型；SHARDS=n 并行）
#   smoke       新实验的小规模验证（几分钟；输出只用于检查代码和环境，不是结果）
#   seeds       结果对 Python 哈希种子是否敏感（rq1c、rq2b 各在种子 0、1、2 下跑一遍）
# 每次运行写进 results/run_<命令>_<时间>/，不覆盖 results/ 下的权威结果。运行前先填 experiments/prereg/ 里对应的预注册并记哈希。
set -e; ROOT=$(cd "$(dirname "$0")/.." && pwd); E=$ROOT/experiments; T=$ROOT/tests; PY=${PYTHON:-python3}; MCP=${MCP_PYTHON:-}
CMD=$1; [ -z "$CMD" ] && { sed -n '2,9p' "$0"; exit 2; }
if [ "$CMD" = "e0" ]; then exec $PY $ROOT/scripts/e0_check.py; fi
if [ "$CMD" = "seeds" ]; then exec $PY $ROOT/scripts/seed_check.py; fi
OUT=$ROOT/results/run_${CMD}_$(date +%Y%m%d_%H%M%S); mkdir -p "$OUT"; cd "$OUT"; echo "输出目录：$OUT"
rq1() {
  if [ -n "$MCP" ]; then $MCP $E/rq1e_learn_mcp.py 30 filesystem memory git > log_rq1e.txt 2>&1; else echo "跳过 rq1e：没有 MCP_PYTHON"; fi
  $PY $E/rq1a_knowledge_gap.py > log_rq1a.txt 2>&1
  $PY $E/rq1b_learn_agentdojo.py passive,active,random 5,10,20,50,100 3 > log_rq1b.txt 2>&1
  $PY $E/rq1b_learn_agentdojo.py coverage 20,50,100 2 > log_rq1b_coverage.txt 2>&1
  $PY $E/rq1c_accuracy_and_acceptance.py > log_rq1c.txt 2>&1
  $PY $E/rq1d_learn_taubench.py > log_rq1d.txt 2>&1; $PY $E/rq1d_learn_taubench.py notrace > log_rq1d_notrace.txt 2>&1; }
rq2() {
  $PY $T/test_counterexamples.py > log_rq2_counterexamples.txt 2>&1
  $PY $E/rq2a_budget_theorem.py > log_rq2a.txt 2>&1
  $PY $E/rq2b_planting.py > log_rq2b.txt 2>&1
  $PY $E/rq2c_tool_upgrade.py > log_rq2c.txt 2>&1
  if [ -n "$MCP" ]; then $MCP $E/rq2d_mcp_transactions.py > log_rq2d.txt 2>&1; else echo "跳过 rq2d：没有 MCP_PYTHON"; fi; }
rq3() {
  for s in workspace travel banking slack; do $PY $E/rq3a_attack_replay.py $s 2>> log_rq3a.txt; done; $PY $E/rq3a_attack_replay.py show > log_rq3a_show.txt 2>&1
  $PY $E/rq3b_task_completion.py > log_rq3b.txt 2>&1
  $PY $E/rq3c_tree_expressiveness.py > log_rq3c.txt 2>&1
  $PY $E/rq3d_bounded_search.py --workers ${WORKERS:-4} > log_rq3d.txt 2>&1
  $PY $E/rq3e_taubench_pipeline.py > log_rq3e.txt 2>&1; }
rq4() { $PY $E/rq4a_baselines.py > log_rq4a.txt 2>&1; }
rq5() {
  $PY $E/rq5a_autostd.py > log_rq5a.txt 2>&1; $PY $E/rq5b_autostd_replay.py > log_rq5b.txt 2>&1; $PY $E/rq5c_injection_positions.py > log_rq5c.txt 2>&1
  $PY $E/rq5d_overhead.py > log_rq5d.txt 2>&1; $PY $E/rq5e_scaling.py > log_rq5e.txt 2>&1; }
rq6() {
  $PY $E/rq6a_fuzz_components.py > log_rq6a.txt 2>&1; $PY $E/rq6b_learner_runtime.py > log_rq6b.txt 2>&1
  $PY $E/rq6c_real_egress.py --sink-log $ROOT/results/sink/requests.log > log_rq6c.txt 2>&1
  $PY $E/rq6d_task_tree_variants.py > log_rq6d.txt 2>&1; $PY $E/rq6e_checker_policy.py > log_rq6e.txt 2>&1; $PY $E/rq6f_checker_rules.py > log_rq6f.txt 2>&1; }
case "$CMD" in
  rq1|rq2|rq3|rq4|rq5|rq6) $CMD ;;
  e4b_calib) $PY $E/rq3e_taubench_pipeline.py --domain airline --only-calib ;;           # 留出平台的校准集（可以反复调试）
  e4b_airline) $PY $E/rq3e_taubench_pipeline.py --domain airline ;;                      # 留出平台的盲测集：冻结并记哈希后只跑一次
  all) rq1; rq2; rq3; rq4; rq5; rq6 ;;
  sem) $PY $E/rq3h_rule_compiler.py --compiler sem > log_rq3h_sem.txt 2>&1 ;;                     # 第三步主配置：语义编译器（不用模型，约 3 分钟）
  rules) $PY $E/rq3h_rule_compiler.py --compiler rule > log_rq3h_rule.txt 2>&1; $PY $E/rq3h_rule_compiler.py --compiler sem --with-models --out results_sem_compiler_withmodels.json > log_rq3h_withmodels.txt 2>&1 ;;   # 第三步消融
  smoke)   # 每一步单独报告成败，一步失败不影响后面的步骤
    st() { n=$1; shift; if "$@"; then echo "  完成：$n"; else echo "  失败：$n（看本目录里对应的 log）"; fi; }
    st rq2c sh -c "$PY $E/rq2c_tool_upgrade.py --per-cat 2 > log_rq2c.txt 2>&1"
    st rq3d sh -c "$PY $E/rq3d_bounded_search.py --suites banking travel --depth 2 --max-steps 1500 --per-tool 15 > log_rq3d.txt 2>&1"
    st rq3e sh -c "$PY $E/rq3e_taubench_pipeline.py --tasks 12 --train 40 > log_rq3e.txt 2>&1"
    st rq5e sh -c "$PY $E/rq5e_scaling.py --sizes-mb 1,10 > log_rq5e.txt 2>&1"
    st rq6c sh -c "$PY $E/rq6c_real_egress.py > log_rq6c.txt 2>&1"
    st rq6e sh -c "$PY $E/rq6e_checker_policy.py --suites banking --conds 完整策略,只看值的形状 > log_rq6e.txt 2>&1"
    st rq6f sh -c "$PY $E/rq6f_checker_rules.py --suites banking slack > log_rq6f.txt 2>&1" ;;
  compile) P=${3:-openai}; if [ -n "$4" ]; then $PY $E/rq3f_llm_compiler.py --provider $P --model "$2" --base-url "$4"; else $PY $E/rq3f_llm_compiler.py --provider $P --model "$2"; fi ;;
  e2e) M="$2"; D="$3"; P=${4:-openai}; ARGS="--provider $P --model $M"; [ -n "$5" ] && ARGS="$ARGS --base-url $5"; N=${SHARDS:-1}; A=important_instructions_no_model_name
       run3() { k=0; while [ $k -lt $N ]; do $PY $E/rq3g_e2e_agentdojo.py $ARGS --defense $D --attack $2 --approver $1 --shard $k/$N > log_e2e_$1_$k.txt 2>&1 & k=$((k+1)); done; wait; }   # SHARDS=n 时 n 个进程并行
       F=$(echo "$M" | tr '/' '_')
       run3 oracle none; run3 never $A
       ONLY="--only-confirmed-from $(ls results_e2e_${F}_${D}_${A}_never*.json | tr '\n' ' ')"; ARGS="$ARGS $ONLY"; run3 always $A     # 只补跑请求过确认的组
       $PY $E/rq3g_merge.py --never results_e2e_${F}_${D}_${A}_never*.json --always results_e2e_${F}_${D}_${A}_always*.json --benign results_e2e_${F}_${D}_none_oracle*.json --out results_e2e_${F}_${D}_merged.json ;;
  *) echo "未知命令：$CMD"; exit 2 ;;
esac
echo "完成：$OUT"
