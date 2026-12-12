# 留出平台的 MCP 服务器候选

> 2026-11-14 在 npm 和 PyPI 上核实过存在（只查了注册表，没有运行）。能不能当留出平台，要本地逐个确认三件事：不联网就能跑；状态全在一个工作目录里（文件、JSON、SQLite）；有会改状态的工具。确认后写进 `experiments/mcp_heldout_servers.json`（格式见同目录的 .example.json），清单冻结后再跑。

| 来源 | 包名 | 版本 | 可能的状态位置（要本地核实） |
|---|---|---|---|
| PyPI | mcp-server-sqlite | 2025.4.25 | 启动参数指定的 SQLite 文件 |
| PyPI | mcp-sqlite | 0.3.2 | SQLite 文件 |
| npm | mcp-sqlite | 1.0.9 | SQLite 文件 |
| npm | mcp-server-sqlite-npx | 0.8.0 | SQLite 文件 |
| npm | @executeautomation/database-server | 1.1.0 | SQLite 文件 |
| npm | obsidian-mcp | 2.0.1 | 笔记库目录里的 Markdown 文件 |
| PyPI | basic-memory | 1.0.0 | 项目目录里的 Markdown 加 SQLite 索引 |
| PyPI | mcp-text-editor | 1.0.2 | 被编辑的文本文件 |
| PyPI | excel-mcp-server | 2.3.0 | 目录里的 xlsx 文件（快照要另加 xlsx 读取） |
| PyPI | mcp-server-office | 0.2.0 | 目录里的 docx 文件（同上） |
| PyPI | mcp-pandoc | 0.11.1 | 转换输出的文件 |
| PyPI | todo-mcp | 0.1.0 | 待办数据文件 |
| npm | todo-mcp-server | 1.0.1 | 待办数据文件 |
| npm | mcp-kanban | 0.1.1 | 看板数据文件 |
| npm | mcp-notes | 1.0.5 | 笔记文件 |
| npm | @kazuph/mcp-taskmanager | 1.1.1 | 任务数据（可能只在内存里，要核实） |
| npm | @modelcontextprotocol/server-everything | 2.3.0 | 官方演示服务器，状态多在内存里 |

不用的：联网的（fetch、搜索、各种云服务）、没有状态的（time、sequential-thinking）、要外部程序的（浏览器、需要 Obsidian 本体插件的版本）。
