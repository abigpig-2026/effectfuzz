# EffectFuzz（ours）方法代码与实验存档

论文方法的私有备份仓库：方法参考实现 + 实验接入代码 + 实验结果数据。
方法在文档与表格中统一称 **ours（EffectFuzz）**；`ef4` / `ef43` 只是代码与数据文件的内部代号。

## 目录结构

| 目录 | 内容 |
|------|------|
| `ef4/` | 方法参考实现。**V4 已封版（2026-11-28）**，封版快照见 `results/code_freeze/` |
| `experiments/` | 实验接入脚本（AutoDojo / AgentDojo / MCPTox 等 RQ，均按官方攻击与官方数据集设置） |
| `tests/` | 单元与集成测试 |
| `docs/` | 方法概览、方法与文献对照、实现与实验设计、实验经验清单、τ 编译忠实性审计附录、RQ3 留出集预注册 |
| `results/` | 实验结果数据，**表格与论文数字以本目录 JSON 为准** |

## results/ 说明

| 子目录 | 内容 |
|--------|------|
| `ef43/` | RQ1–RQ4 主结果 JSON（论文数字的支撑数据） |
| `e2e43/` | 端到端实验（仅保留 `graphs/`） |
| `e2e43_rep1/` | e2e4.3 rep1 汇总 |
| `RQ3_heldout/` | RQ3 留出集结果（预注册口径） |
| `RQ5_autodojo/` | **未入库**（本地保留，数 GB 原始记录） |
| `RQ5.2_mcptox/` | MCPTox 单轮实验结果（`singleturn/` 为各模型结果 JSONL；构建日志未入库） |
| `code_freeze/` | ours V4 封版快照 zip |
| `graphs/` `tables/` | 论文图表 |
| `logs_ef4/` | 方法运行日志 |

> 原始逐任务记录（`results/e2e43/rep1` 约 390M、`results/RQ5_autodojo` 数 GB、MCPTox 构建日志）体积过大未入库，完整保留在本地工作区 `D:\论文\3EffectFuzz_final\results\`。
