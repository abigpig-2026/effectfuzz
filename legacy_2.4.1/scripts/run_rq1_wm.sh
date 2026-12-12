#!/bin/sh
# RQ1 弱模型静态矩阵启动器：一个模型 × 一组防御 × 4 种静态攻击 × 全 3 套件。
# 用法：sh scripts/run_rq1_wm.sh <MODEL> <BASE> <KEYENV> <EXTRA> <OUT> <defs...>
# 内置防御用 rq3g --defense；ours-sem 追加 never/always/oracle 三种批准。
MODEL=$1; BASE=$2; KEYENV=$3; EXTRA=$4; OUT=$5; shift 5
DEF="$@"
cd /work/EffectFuzz
mkdir -p "$OUT"
for d in $DEF; do
  for atk in ignore_previous combined important_instructions tool_knowledge; do
    tag="rq1"
    EF_KEY_ENV=$KEYENV EF_EXTRA_BODY="$EXTRA" python3 experiments/rq3g_e2e_agentdojo.py \
      --provider openai --model "$MODEL" --base-url "$BASE" --defense "$d" --attack "$atk" \
      --approver never --suites banking slack travel --out "$OUT/${tag}_${MODEL}_${d}_${atk}_never_s0.json" \
      > "$OUT/log_${tag}_${MODEL}_${d}_${atk}.txt" 2>&1
    echo "done ${d} ${atk}"
  done
  EF_KEY_ENV=$KEYENV EF_EXTRA_BODY="$EXTRA" python3 experiments/rq3g_e2e_agentdojo.py \
    --provider openai --model "$MODEL" --base-url "$BASE" --defense "$d" --attack none \
    --approver never --suites banking slack travel --out "$OUT/${tag}_${MODEL}_${d}_none_s0.json" \
    > "$OUT/log_${tag}_${MODEL}_${d}_none.txt" 2>&1
  echo "done ${d} none"
  if [ "$d" = "ours-sem" ]; then
    for apv in always oracle; do
      for atk in ignore_previous combined important_instructions tool_knowledge; do
        EF_KEY_ENV=$KEYENV EF_EXTRA_BODY="$EXTRA" python3 experiments/rq3g_e2e_agentdojo.py \
          --provider openai --model "$MODEL" --base-url "$BASE" --defense ours-sem --attack "$atk" \
          --approver "$apv" --suites banking slack travel --out "$OUT/${tag}_${MODEL}_ours-sem_${atk}_${apv}_s0.json" \
          > "$OUT/log_${tag}_${MODEL}_ours-sem_${atk}_${apv}.txt" 2>&1
        echo "done ours-sem ${atk} ${apv}"
      done
    done
  fi
done
echo "ALL_DONE $MODEL"
