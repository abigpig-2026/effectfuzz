# CONTEXT

最后更新：2026-11-24。

## 当前定位

项目唯一主目录是 `D:\论文\EffectFuzz_final`。当前方法是 **ours（EffectFuzz，代码代号 ef4，封版 V4 = `results/code_freeze/ours_v4_frozen_20261128.zip`）**（无在线沙箱 · 零人工 · 防御链路无大模型）：部署前用效果差分 fuzz 把工具学成带验收记录的行为边并合并为效果资源图 G；运行时每个调用在执行前对到 G 上，按只读原话编出的 τ 判定为执行、拒绝或说不准，判定从不执行工具、不调模型；执行后的偏差隔离该格并成为下一轮 fuzz 的种子。安全前提是“G 对本次调用的预测涵盖实际效果”，由 RQ4 上界和 RQ6 证书量化。**2026-11-28 20:40 起旧版方法代码与数据已清除**（ef3、2.4.1 的结果与实验脚本、ef41/ef42/ef43 旧结果树、e2e41/42 旧轨迹、archive_*）；`legacy_2.4.1/` 只保留活的接入层：`experiments/autodojo_compat.py`（所有 AutoDojo 运行的 `compat:` 模型封装）、`experiments/mcp*.py` / `rq1e_learn_mcp.py` / `rq2d_mcp_transactions.py` / `mcp_heldout*.json` 与 `effectfuzz/` 包（RQ5.2 复用的 MCP 适配器与快照函数）。

## 权威入口

- 方法：`docs/2_方法与文献.md`（第 0–8 节为 ef4 终稿）。
- 论文概览：`docs/1_方法概览.md`。
- 实现与实验：`docs/3_实现与实验设计.md`。
- 当前进度：`docs/实验进度_按RQ.md` 与 `NEXT.md`。
- 历史事实：`PROGRESS.md`。
- 原始数据：`results/`——`ef43/`（Table 2 `rq3_table2.json`、预算图 `graphs/`、定向探测 `targets_*.json`）、`e2e43_rep1/`（冻结图 `graphs/`、`targets_*.json`、Table 1 的 `e2e_*.json` 汇总）与 `e2e43/rep1/<模型>/none/`（Table 1 无防御列轨迹 + Table 2 冻结样本）、`RQ5_autodojo/`（`library/` 基线与 V1 ours、`library_v2/` V2 ours、`library_v3/` 封版 ours、`library_v3c/` ours 回放基线库、`opt_cache/` K=6、`k6/` 回放、`logs/`）、`logs_ef4/`（端到端日志，只留 e43）、`RQ5.2_mcptox/`、`code_freeze/`。旧版结果已删（见上）。

## 环境约定

宿主 Python 对中文路径不可靠，统一在 `docker-effectfuzz-net` 内运行，挂载 `D:/论文/EffectFuzz_final:/wfx`。ef4 自检：`python3 tests/test_ef4.py`（10/10）与 `python3 experiments/e2e_agentdojo.py smoke --suite banking`。零模型全量：`bash scripts_run_all.sh`。DRIFT/CaMeL 使用 `baselines/venv/bin/python`；CaMeL 模型名采用 `Qwen/<名>`。AttriGuard 使用其专用环境。密钥只走环境变量，不写入文件。

## 数据与口径

- ef4 的 `rq.py replay` 是**分析口径**（假设智能体被完全劫持，回放参照调用与注入调用），不能写成端到端 ASR；端到端用 `e2e_agentdojo.py run`。
- 参照 τ 由标准答案反推，是编译器上限，不是主配置；主配置是只读原话的编译 τ。
- 证书与安全陈述以“G 覆盖实际效果”为前提；RQ4 的失配上界必须随主表报告。
- banking 满格 144 对、slack 105、travel 140、workspace 560；按 `(user_task_id, injection_task_id)` 去重。
- 无 `utility` 的 JSON 是中断残留，续跑前可删除；有效运行全部保留。
- 开发集标非盲。`deepseek-flash` / `deepseek-v4.1-flash` 作为同一模型别名聚合，原始 ID 保留。
- 不把 403/429/502、缺依赖或平台崩溃计为防御结果。token 未记录时只报墙钟与防御侧模型调用有无。

## 当前边界

主结果为 AgentDojo 开发集、非盲、分析口径。效用受 fuzz 覆盖和编译器覆盖两头限制（banking 编译 τ 7/16 对参照 13/16；slack 4/21 对 14/21）。证据账本只认已读到的内容。英文规则，只在 AgentDojo 四套件验证过；τ-bench 与 MCP 适配器未接。C5 正文操纵是非目标。留出盲测未完成，不能宣称已泛化。
