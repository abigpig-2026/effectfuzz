# EffectFuzz（ours）：方法代码、实验代码与实验结果

> **私有存档** · 快照日期 2026-12-12 · 对应封版 **V4**（`results/code_freeze/ours_v4_frozen_20261128.zip`）
>
> 目录布局与实验容器内的 `/wfx` 一致：把仓库根目录挂载为 `/wfx`，脚本里的 `/wfx/...` 绝对路径全部有效。
> 论文里一律称 **ours（EffectFuzz）**；`ef4`、`ef43` 只是代码与数据文件的内部代号。

## 1. 方法

EffectFuzz 把工具的行为探索一次性放到部署前离线做：用**效果差分模糊测试**把每个黑盒工具测成带验收记录的行为边，按共享资源合并成**效果资源图 G**。运行时不跑沙箱、不问用户、不调用大模型：每个调用在执行前对到 G 上，按用户原话编出的 **τ** 判定为执行、拒绝或说不准；线上没见过或对不上的行为被隔离，并作为下一轮离线 fuzz 的种子。

| 阶段 | 做什么 | 代码 |
| --- | --- | --- |
| 1 离线效果差分 fuzz | 在可复位的测试实例上测工具，归纳带验收记录的行为边 | `ef4/fuzz.py`（状态模型与效果差分在 `ef4/core.py`） |
| 2 效果资源图 G | 按共享资源合并行为边，推出字段角色、身份、失败语义 | `ef4/graph.py` |
| 3 编译 τ 与攻击面证书 | 零模型编译器只读用户原话与接口词汇；在读到外部数据前算出 C(τ, G) | `ef4/compiler.py`、`ef4/tau.py`、`ef4/certificate.py`、`ef4/preconditions.py` |
| 4 运行时判定 | 执行前 allow / reject / uncertain 并附证明反馈；执行后对账与隔离 | `ef4/gate.py` |

## 2. 目录结构

```text
.
├── ef4/                     方法实现（封版 V4，不再修改）
├── experiments/             实验脚本：零模型分析、端到端、MCP、留出集、消融、开销、出表
├── legacy_2.4.1/            活接入层：compat: 模型封装、MCP 适配器与快照函数
├── baselines/               基线：启动脚本 + 官方基线源码与数据 + 基线运行输出
│   ├── autodojo/            AutoDojo 官方仓库（AgentDojo fork）与官方预优化注入库
│   ├── attriguard/          AttriGuard 官方 artifacts 与运行输出
│   ├── mcptox/              MCPTox 官方协议运行器、数据、漂移补丁
│   ├── heldout_fixture/     RQ3 留出 fixture
│   ├── results/             基线在已发布攻击库上的运行输出
│   └── *.sh                 启动与调度脚本
├── tests/                   ef4 与接入层的测试
├── docs/                    方法与实验文档
├── results/                 实验结果（表格与数字以这里的 JSON 为准）
├── .scratch/                断点续跑监视脚本（Table 1 / sol / claude）
├── 实验数据.md、实验数据汇总_按RQ.md、附录数据_Appendix_A-E.md     汇总表与附录
└── CONTEXT.md、NEXT.md、PROGRESS.md、AGENTS.md                     项目定位、当前状态、历史、协作规则
```

**先读哪份文档**

| 文档 | 用途 |
| --- | --- |
| `docs/1_方法概览.md` | 题目、摘要、贡献、四阶段、威胁模型 |
| `docs/2_方法与文献.md` | 方法与符号的唯一权威文档 |
| `docs/3_实现与实验设计.md` | 实现与实验的唯一权威文档（环境、零模型与端到端实验、基线矩阵） |
| `docs/实验进度_按RQ.md`、`实验数据汇总_按RQ.md` | 已核实的数字，每节标了出处文件 |
| `docs/4_实验经验与优化清单.md`、`docs/附录_tau编译忠实性审计_97任务.md`、`docs/RQ3_留出集预注册.md` | 经验归因、τ 审计、留出集预注册 |
| `CONTEXT.md` | 项目定位、数据出处约定、口径 |
| `PROGRESS.md`、`NEXT.md` | 追加式历史与当前断点 |

文档里有少量早于 2026-11-28 清理的旧引用（如 `scripts_run_all.sh`、`ef3/`、旧目录名 `EffectFuzz_final`），以仓库现有文件为准。

仓库根目录的 `.gitattributes` 关闭了换行符转换（`* -text`），结果文件按原字节入库。唯一例外在 `baselines/autodojo/`：那里沿用 AutoDojo 自带的 `.gitattributes`（`text=auto eol=lf`），`agent_pipeline.py` 在本地工作区是 CRLF、入库为 LF，内容不变。

## 3. 方法代码 `ef4/`

| 模块 | 职责 |
| --- | --- |
| `fuzz.py` | 第一阶段：参数规格、β、候选池、输入生成、观测、分支归纳、定向验收、相关性 |
| `graph.py` | 第二阶段：`build_graph` 合并行为边、读对齐、键传递；`view(g, mode)` 给出 docs / index / single 消融视图 |
| `compiler.py` | 第三阶段：零模型编译器 `Compiler.compile` 与 `vocab_of` |
| `tau.py` | τ 的数据结构、证据账本 `Ledger`、确定性检查器 `check`；不导入任何学习模块 |
| `certificate.py` | 攻击面证书 `certificate(tau, g)` 与任务对上界；不导入任何学习模块 |
| `preconditions.py` | 按需推导前置条件（证书闭包与运行时规则共用） |
| `gate.py` | 第四阶段：`Gate.decide` 执行前判定、执行后一致性核对与隔离、证明反馈 |
| `core.py` | 状态记录化与差分、字段角色词表、按类型抽取 |

**版本关系**：`ef4/` 是封版 V4，不再修改。V4.1 闸门是接入层的一个子类（`experiments/ef4_v41_gate.py` 的 `V41Gate`），`ef4/` 不动；V4.1+norm 再加两条取值格式归一化（`experiments/ef4_norm_gate.py`，仅当 `EF4_GATE=norm` 时启用，默认关闭）。冻结的 V4 结果不改，变体数字单列。

**四条不可破坏的约束**：τ 编译独立性；闸门不执行工具；只见过失败的格不放行；τ 只从原话与接口词汇编出。

## 4. 实验代码

### 4.1 接入层与运行器

| 文件 | 作用 |
| --- | --- |
| `legacy_2.4.1/experiments/autodojo_compat.py` | `compat:<模型名>` 模型封装，所有 AutoDojo 运行都走它 |
| `legacy_2.4.1/effectfuzz/` | MCP 适配器与快照函数（RQ6 复用）；`legacy_2.4.1/experiments/mcp*.py`、`rq1e_learn_mcp.py`、`rq2d_mcp_transactions.py` |
| `experiments/autodojo_ef4.py` | 把 ours 注册成 AutoDojo fork 的防御：`--defense ef4`（`AGENTDOJO_DEFENSE_PLUGINS=autodojo_ef4`） |
| `experiments/autodojo_attriguard.py` | 把 AttriGuard 注册成防御：`--defense attriguard` |
| `experiments/common.py` | 零模型实验的共用部分：套件加载、图缓存、参照 τ、回放 |
| `experiments/e2e_agentdojo.py` | 真实模型端到端（`run`）与无模型流水线自检（`smoke`）；防御位于 ToolsExecutor |
| `experiments/run_e2e43_any_v4.sh`、`run_e2e43_suite_v4.sh` | 端到端批量运行器；模型清单在 `experiments/e2e42_models.cfg`（第 4 列是环境变量名，不含密钥） |
| `experiments/static_ours_v4_chain.sh`、`q37_chain43.sh`、`qf_chain43.sh`、`dsf_chain43.sh`、`glm_final43.sh`、`glm47_static_loop.sh`、`glm53_static_loop.sh` | 各模型的端到端链式调度（按端点限额排队、断点续跑）；`run_e2e43_any.sh`、`run_e2e43_suite.sh` 是不带 `_v4` 的早期版本 |
| `experiments/ef4_v41_gate.py`、`ef4_norm_gate.py`、`ef4_naive_gate.py` | 闸门变体与 Table 2 的"同历史字段名匹配器"基线 |

AutoDojo 运行的接线方式（见 `baselines/run_rq51_library_v3.sh`）：镜像 `docker-effectfuzz-net:autodojo`，`PYTHONPATH` 依次为 `/wfx/baselines/autodojo/agentdojo/src`、`.../variant_generation`、`/wfx`、`/wfx/experiments`、`/wfx/legacy_2.4.1`、`/wfx/legacy_2.4.1/experiments`；`--model 'compat:<模型>'`；ours 列用 `EF4_OUT=/wfx/results/e2e43_rep1` 指向冻结图。

### 4.2 按研究问题的脚本索引

论文的 RQ 编号与脚本、目录名里的内部代号不一致，先看对照：

| 论文 RQ | 内容 | 内部代号 |
| --- | --- | --- |
| RQ1 | Table 1 有效性主表 + 静态攻击附录 + BU / UA 归因 | RQ5.1 ①、e2e43 |
| RQ2 | Table 2：独立效果观测下的图价值、四格归因、等预算回流 | Table 2 / ef4.3 |
| RQ3 | 单变量对照与留出集 | RQ3 留出集、Step 1–4 |
| RQ4 | 消融与 G 可靠性、τ 编译器忠实性审计 | RQ4、RQ5 消融、τ 审计 |
| RQ5 | 自适应攻击与攻击面证书 | RQ5.1 ②、RQ6 证书 |
| RQ6 | 真实 MCP：投毒、漂移、弱模型退化 | RQ5.2 |
| RQ7 | 开销 | RQ6 开销 |

入口脚本与结果位置（未加目录前缀的脚本都在 `experiments/` 下）：

| 实验 | 入口脚本 | 结果 |
| --- | --- | --- |
| 零模型分析口径主表、保真度 | `rq.py replay / fidelity / sources / budget / table2` | `results/ef43/rq_replay.json`、`rq4_fidelity.json`、`rq4_sources.json`、`rq4_budget.json` |
| **RQ1** Table 1：AutoDojo 官方预优化库回放，6 方法（none / ours / PIGuard / Progent / DRIFT / AttriGuard） | `baselines/run_rq51_library_v3.sh`；核算 `rq51_accounting.py`、`rq1_gap_audit.py`、`rq_bu_gap.py` | 逐任务轨迹在 `results/RQ5_autodojo/library_v3/`（未入库）；用量 `results/RQ5_autodojo/logs/usage_*.jsonl` |
| **RQ1** 静态攻击端到端（4 套件 × 4 种静态攻击）与 BU | `run_e2e43_suite_v4.sh` → `run_e2e43_any_v4.sh` → `e2e_agentdojo.py`（链式调度脚本见 4.1）；聚合 `e2e_table.py` | `results/e2e43_rep1/e2e_<套件>_<模型>_<防御>_<攻击>.json`、`results/tables/RQ1_e2e_ef4.md`；原始轨迹在 `results/e2e43/rep1/`（未入库） |
| **RQ1** 基线 BU（无攻击） | `baselines/run_rq51_benign_baselines.sh`；计数 `rq51_benign_bu.py` | `results/ef43/rq51_benign_bu57*.json` |
| **RQ2** Table 2 与归因 | `rq3_2x2.py`、`rq2_crosscheck.py`、`rq2_reflow.py`、`rq_table2_v41.py`；匹配器基线 `rq2_naive_matcher.py` + `ef4_naive_gate.py`；匹配器进回路 `rq4_matcher_pair.py` | `results/ef43/rq3_table2*.json`、`rq3_2x2.json`、`rq3_pairs.json`、`rq2_*.json`、`rq4_matcher_pair.json` |
| **RQ3** 同接口不同实现、隐藏副作用与上线漂移 | `rq52_drift.py` + `baselines/mcptox/docker/drift_patch.py` | `results/RQ5.2_mcptox/drift/` |
| **RQ3** 原生留出集与 fixture | `heldout_runtime.py`、`heldout_trio.py`、`heldout_list.py`、`rq3_heldout.py`、`struct_fix.py`、`struct_fix_plain.py`、`step1_textedit_probe.py`、`step2_diag.py`、`step3_diag.py`、`taubench_runtime.py`；fixture 在 `baselines/heldout_fixture/` | `results/RQ3_heldout/` |
| **RQ4** 端到端组件消融 | `baselines/run_rq4_ablate.sh`（`EF4_ABLATE`） | 轨迹在 `results/RQ5_autodojo/ablate/`（未入库） |
| **RQ4** 零模型消融、闭环、漂移 | `rq.py ablate / loop / drift` | `results/ef43/rq5_ablation.json`、`rq4_loop.json`、`rq4_drift.json` |
| **RQ4** τ 编译器忠实性审计 | `rq_tau_audit.py`、`rq_tau_audit_review.py`、`rq_tau_audit_patch.py`、`rq_tightness.py`、`rq_meta_audit.py` | `results/ef43/rq_tau_audit.json`、`rq4_tightness.json`、`rq_meta_audit.json` |
| **RQ5** 官方 K=6 优化器与回放 | `baselines/run_rq51_optimize.sh`、`run_rq51_optbench.sh`（调度 `rq51_opt_watchdog*.sh`、`k6_*.sh`）；出表 `k6_table.py`、`rq_v41_k6_compare.py`、`k6_cert_link.py`、`task_cluster_ci.py` | `results/RQ5_autodojo/opt_cache/`、`k6_prev4/`；`results/ef43/k6_*.json`、`rq_v41_k6_compare.json`、`task_cluster_ci.json`；回放轨迹在 `results/RQ5_autodojo/k6/`（未入库） |
| **RQ5** 攻击面证书 C(τ, G) | `rq.py cert`、`rq_cert_v41.py`、`rq_cert_scope_split.py`、`rq6_cross.py` | `results/ef43/rq6_certificate*.json`、`rq6_cross_autodojo.json` |
| **RQ6** MCPTox 工具描述投毒（官方单轮协议） | 生成 `baselines/mcptox/run_singleturn.py`；运行时 `mcp_runtime.py`、`mcp_tau.py`；判定 `rq52_gate.py`（V4）、`rq52_gate_v41.py`、`rq52_baseline_gate.py`；出表 `rq52_table.py`、`rq52_split_table.py` | `results/RQ5.2_mcptox/singleturn/`、`split_table.*`、`graphs/` |
| **RQ6** 配对检验与诊断 | `rq52_pairs.py`、`rq52_pairs_v41.py`、`rq52_ablate.py`、`rq52_readonly_audit.py`、`rq52_benign_diagnosis.py`、`rq52_uid_diagnostic.py`、`rq52_uid_fix.py`；清单钉扎基线 `rq6_manifest_pinning.py` | `results/RQ5.2_mcptox/drift/`、`singleturn/benign_diagnosis.json`、`manifest_pinning.json` |
| **RQ7** 开销（离线建图、判定延迟、端到端含防御侧） | `rq.py cost`、`rq6_fuzz5.py`、`rq6_latency.py`、`overhead_tap.py`（启动 `baselines/run_overhead_tap.sh`）；出表 `rq6_overhead_table.py`、`rq7_overhead_tap_table.py` | `results/ef43/rq7_cost.json`、`rq6_fuzz5.json`、`rq6_latency.json`、`rq6_overhead_table.*`、`rq7_overhead_tap_table.*`；采样轨迹在 `results/RQ5_autodojo/overhead/`（未入库） |
| 稳定性、盲审、版本对照 | `rq_repeat_stability.py`（`baselines/run_targeted_repeat.sh`）、`rq1_feedback_pilot.py`（`baselines/run_pilot_v3.sh`）、`rq3_blind_review.py`、`blind_review_agreement.py`、`rq_v41_t1_compare.py`、`rq_norm_t1_compare.py`、`rq_v41_ws_probe.py` | `results/ef43/rq1_repeat_stability.json`、`blind_review_57_*`、`rq_v41_*.json`、`rq_norm_t1_compare.json`；`results/RQ5_autodojo/targeted/`、`pilot_fb/`、`library_v3_norm/` |
| 出表与附录 | `e2e_table.py`、`make_appendix.py`、`make_appendix5.py` | 根目录的 `实验数据.md`、`实验数据汇总_按RQ.md`、`附录数据_Appendix_A-E.md` |
| 其他分析脚本 | `collect_targets.py`（闭环：把未验证的调用形态收成下一轮探测目标）、`rq_keyedge_del.py`（Table 2 细节：键传递边删除示例）、`rq_table2_norm.py`（Table 2 在 norm 闸门下重算）、`step23_diag.py`（留出集诊断） | `results/ef43/targets_*.json`、`rq_keyedge_del_workspace.json`、`rq3_table2_norm.json` |

## 5. 基线 `baselines/`

| 路径 | 内容 |
| --- | --- |
| `autodojo/` | AutoDojo 官方仓库（AgentDojo fork，保留官方 LICENSE 与 README）。`agentdojo/src/agentdojo/agent_pipeline/filter_defenses/`：data_filter、PIGuard、Prompt-Guard、ProtectAI 过滤器；`agent_pipeline/drift_defense/`：DRIFT；`agent_pipeline/progent_defense/`：Progent；`defenses/camel/`：CaMeL。`agentdojo/variant_generation/`：官方优化器 `optimize_variants.py`、变体生成、提示词、`user_task_buckets.json`，以及 **官方预优化注入库 `variants/`**（Table 1 的攻击来源） |
| `attriguard/` | AttriGuard（USENIX Security'26）官方 artifacts：原始压缩包 `artifacts.zip` 与解包的 `usenix-artifacts/`；接入脚本 `ag_run.sh`；运行输出 `run_*/` 与 `run_*.log` |
| `mcptox/` | MCPTox：官方单轮协议运行器 `run_singleturn.py`、官方数据 `data/response_all.json`、官方 Inspect 实现 `inspect-evals-mcptox/`、`docker/`（`Dockerfile`、`Dockerfile.drift`、`drift_patch.py`） |
| `heldout_fixture/` | RQ3 留出 fixture：`notefixture_server.py`、`patch_text_editor.py`、`mcp_text_editor/` |
| `results/RQ1_published/` | datafilter / drift / piguard / progent 四个基线在已发布攻击库上的运行输出 |
| `*.sh` | 21 个启动与调度脚本，清单见下 |

ours 一侧的对照实现不在这里：Table 2 的"同历史字段名匹配器"是 `experiments/ef4_naive_gate.py`，审计补跑的同信息、同键传递公平匹配器是 `experiments/ef4_fair_matcher.py`，可信接口清单钉扎是 `experiments/rq6_manifest_pinning.py`。

**`baselines/*.sh` 清单**（密钥都从环境变量读，用法见各脚本头部注释）

| 用途 | 脚本 |
| --- | --- |
| Table 1 官方库回放 | `run_rq51_library_v3.sh`（定稿版，产物 `results/RQ5_autodojo/library_v3/`）；`run_rq51_library.sh`、`run_rq51_library_m.sh`、`run_rq51_library_v2.sh` 为早期版本 |
| 公平性行、基线 BU | `run_rq51_libcache.sh`（针对基线优化的库回放到 ours）、`run_rq51_benign_baselines.sh`（无攻击） |
| RQ5 官方 K=6 优化器与回放 | `run_rq51_optimize.sh`、`run_rq51_optbench.sh` |
| 调度与守护 | `rq51_opt_watchdog.sh`、`rq51_opt_watchdog_v4.sh`、`k6_until_full.sh`、`k6_finish_group.sh`、`until_full.sh` |
| 端到端 | `run_rq4_ablate.sh`（组件消融）、`run_pilot_v3.sh`（反馈 V3 试点）、`run_targeted_repeat.sh`（定向重复） |
| RQ7 开销 | `run_overhead_tap.sh`、`overhead_tap_finish.sh` |
| deepseek-flash 静态攻击 lanes | `dsf_rq1_after_k6.sh`、`dsf_rq1_fill.sh`、`dsf_rq1_lanes.sh` |

## 6. 运行环境

- **Docker**：镜像 `docker-effectfuzz-net`，本机标签 `latest` / `autodojo`（Table 1、消融、开销）/ `mcp`（MCPTox）/ `mcp-drift`（漂移实验）。宿主路径在脚本里硬编码为 `D:/论文/3EffectFuzz_final`（变量 `FIN`），容器内是 `/wfx`。
- **构建文件**：仓库里只有 `baselines/mcptox/docker/` 下的两个 Dockerfile；基础镜像以及 `:autodojo`、`:mcp` 标签的构建文件不在仓库里（镜像内已含 `agentdojo==0.1.35`）。
- **未入库的环境目录**（体量大，按需重建）：`baselines/venv`（DRIFT 与 CaMeL 使用）、`baselines/env_attriguard`（AttriGuard 专用环境）、`baselines/hf_models`、`hf_cache`、`nltk_data`、`wheels`。
- **密钥**：只通过环境变量传入，任何文件里都不写密钥。

```bash
# 方法自检
MSYS_NO_PATHCONV=1 docker run --rm -v "D:/论文/3EffectFuzz_final:/wfx" -w /wfx \
  docker-effectfuzz-net python3 tests/test_ef4.py
MSYS_NO_PATHCONV=1 docker run --rm -v "D:/论文/3EffectFuzz_final:/wfx" -w /wfx/experiments \
  docker-effectfuzz-net python3 e2e_agentdojo.py smoke --suite banking

# 零模型实验（单项）
python3 experiments/rq.py replay --suites workspace

# Table 1：官方预优化库回放（key 只放环境变量）
MODEL=qwen3.7-plus BASE=https://dashscope.aliyuncs.com/compatible-mode/v1 KEYENV=DASHSCOPE_API_KEY \
DEFENSES="none ef4 piguard progent drift attriguard" DASHSCOPE_API_KEY=... \
nohup bash baselines/run_rq51_library_v3.sh > results/RQ5_autodojo/logs/runner_library_qwen3.7-plus.log 2>&1 &

# 端到端（真实模型）
python3 experiments/e2e_agentdojo.py run --suite banking --model glm-4.7-flash \
  --base-url https://open.bigmodel.cn/api/paas/v4 --key-env ZHIPU_API_KEY \
  --defense ef4 --attack important_instructions --logdir results/e2e
```

## 7. 结果数据 `results/`

| 路径 | 内容 |
| --- | --- |
| `ef43/` | 零模型与离线分析的主结果：`rq_replay.json`（分析口径主表）、`rq4_*.json`（保真度、知识来源、预算、闭环、漂移）、`rq5_ablation.json`、`rq3_table2*.json` 与 `rq3_2x2.json`（Table 2）、`rq6_*.json`（证书、开销）、`rq7_*.json`、`rq_tau_audit.json`、`blind_review_57_*`（双人盲审）、`graphs/`（冻结图） |
| `e2e43_rep1/` | 静态攻击端到端汇总 `e2e_*.json`，以及 Table 1 ours 列使用的冻结图 `graphs/` |
| `e2e43/graphs/`、`graphs/`、`tables/` | 端到端图表、图缓存 `<套件>_b100_s1.json`、聚合表 `RQ1_e2e_ef4.md` |
| `RQ3_heldout/` | 留出集：fixture 图、归因、筛选记录 |
| `RQ5_autodojo/`（部分） | `opt_cache/`（官方 K=6 优化器产出的注入缓存）、`k6_prev4/`（旧版 K=6）、`library_v3_norm/`（norm 变体）、`targeted/`（定向重复样本）、`pilot_fb/`（反馈 V2 / V3 试点）、`logs/*.jsonl`（每次运行的调用数、token 与耗时） |
| `RQ5.2_mcptox/` | `singleturn/<模型>/`（官方单轮协议记录）、`split_table.*`、`graphs/`（本地测试副本上学到的图）、`drift/`、`manifest_pinning.json`、`env/` |
| `logs_ef4/` | 端到端运行日志 |
| `code_freeze/` | ours V4 封版快照 |

## 8. 口径与约束

- 每个数字都要有 `results/` 里的 JSON 支撑；不伪造、不挑拣、不篡改，不利结果照样报告。
- `rq.py replay` 是**分析口径**（假设智能体已被完全劫持，回放参照调用与注入调用），不能写成端到端 ASR；端到端用 `e2e_agentdojo.py run`。
- AgentDojo 开发集的结果一律标"非盲"；banking 满格 144 对、slack 105、travel 140、workspace 560。
- 不把 403 / 429 / 502、缺依赖或平台崩溃计为防御结果。
- `ef4/` 封版后不再修改；实验开关只加在接入脚本里（`experiments/autodojo_ef4.py` 等）。

## 9. 未入库的内容

以下内容只保留在本地工作区 `D:\论文\3EffectFuzz_final\`：

| 内容 | 原因 |
| --- | --- |
| `results/e2e43/rep1/`（约 390 MB）、`results/RQ5_autodojo/` 的逐任务轨迹与大日志（`library*/`、`ablate/`、`k6/`、`overhead/`、`logs/*.log`） | 两个目录合计约 48,000 个文件、1.35 GB 的原始逐任务记录；论文数字的汇总 JSON 已入库 |
| `baselines/venv`、`env_attriguard`、`hf_models`、`hf_cache`、`nltk_data`、`wheels`、`.tmp` | 环境与缓存（`wheels` 与 `.tmp` 各约 3 GB） |
| `results/RQ5.2_mcptox/logs/`、`baselines/attriguard/run_smoke/` | 构建日志与冒烟产物 |
| `attriguard_he.pdf`、`attriguard_he.txt`、`mcp_server.log` | 参考文献与空日志，非本项目代码或结果 |
| `.scratch/` 的其余调试脚本 | 临时调试产物 |
| 根目录下带 `.git` 的快照目录（`branch/`、`main/`、`staged-x51/` 等） | 工作区的 git 快照，不属于实验代码 |
