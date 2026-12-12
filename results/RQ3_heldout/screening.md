# 留出服务器筛查（2026-11-30，约 40 分钟；时间盒 1–2 小时）

标准：① 有**可选参数**能触发"主记录之外的额外写入"；② 触发参数本身可由用户原话授权（防平凡解）；③ 额外写入的值不依赖未曝光状态推导（避开 τ-bench 的 value_unresolved）；④ 本地可复位、无外部服务。

| 服务器（venv） | 工具数 | 可选参数/候选 | 结论 |
| --- | --- | --- | --- |
| excel-mcp-server（7） | 20+ | `write_range(links: array?)` 实测：links 是单元格属性（同一工作表 XML），**不产生额外记录**；且 schema 要求对象数组，当前传字符串报错 | 排除：非额外写入 |
| mcp-text-editor（1） | 2 | 无（仅 `encoding`） | 排除：无触发参数 |
| basic-memory（2） | — | FastMCP 启动 banner 破坏 stdio JSON-RPC；工具为记忆 CRUD | 排除：不可直接接入 + 无额外写入 |
| chroma-mcp（3） | — | 文档 metadata 属同一记录 | 排除：无额外写入 |
| duckdb-mcp-server（3） | 5 | `query/analyze_*(session_id?)`；SQL 属程序值参数边界 | 排除：程序值参数 + 无额外记录 |
| mcp-sqlite（8）/ sqlite-mcp-server（1） | — | `write_query` 等，无触发参数 | 排除：程序值参数 |
| mcp-pg-wrapper / postgresql-mcp（5） | — | 需 Postgres 服务 | 排除：**当前环境下未评估**（需外部服务） |
| redis-mcp-server（6） | — | 需 Redis 服务；`set(expire?)` 为属性 | 排除：**当前环境下未评估**（需外部服务） |
| excelmcp / pptmcp（11） | — | 需办公文件模板；无触发参数 | 排除 |

**结论**：时间盒内无"原生条件额外写入"工具 → 按预注册切**受控夹具**（透明、可复位），并明确标注为"受控分支机制验证"，不冒充原生留出结果。
