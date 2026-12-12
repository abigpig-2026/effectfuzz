"""重新生成根目录的 目录结构.md：列出每个目录和文件，各附一句说明。Python 文件取文档字符串的第一行，其余取下面的说明表。
用法：python3 scripts/生成目录结构.py"""
import ast, os, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
DIRS = {"archive": "合并说明与外部审查证据存档（方法主文档与 PROGRESS/NEXT/CONTEXT 在仓库上层 replan_kimi/ 与 replan_kimi/docs/，只保留一份）", "archive/sources": "外部审查意见与反例包（证据，不冒充当前设计）", "effectfuzz": "方法实现",
        "experiments": "实验，按研究问题命名；lib_* 为共用库", "experiments/prereg": "预注册模板（运行前填写并记哈希）", "tests": "测试（改动 effectfuzz/ 后必须全部通过）",
        "results": "当前的权威结果与日志（只追加，不手改）", "scripts": "运行与维护脚本", "docker": "本地 Docker 环境", "history": "只读的历史证据（被取代的结果、早期脚本）"}
FILES = {"README.md": "项目简介与快速开始", "目录结构.md": "本文件：完整目录与说明（由 scripts/生成目录结构.py 生成）",
         "requirements.txt": "主环境依赖", ".gitignore": "版本控制忽略项", ".dockerignore": "构建镜像时忽略项",
         "docker/Dockerfile": "实验镜像：AgentDojo、τ-bench、三个 MCP 服务器", "docker/docker-compose.yml": "实验容器、网络出口容器、可选的本地模型容器",
         "scripts/run_all.sh": "按顺序重跑全部不要模型的实验", "history/README.md": "说明 history/ 里每样东西是什么、被什么取代",
         "history/pilot/mcp/dbg.py": "早期：MCP 连接调试", "history/pilot/mcp/list_tools.py": "早期：列出 MCP 服务器的工具"}
def desc(p, rel):
    if rel in FILES: return FILES[rel]
    if p.suffix == ".py":
        try: d = ast.get_docstring(ast.parse(p.read_text(encoding="utf-8")))
        except Exception: d = None
        return (d or "").strip().splitlines()[0] if d else "（无说明）"
    if p.name.startswith("results_"): return "结果文件"
    if p.name.startswith("log_"): return "运行日志"
    if p.suffix == ".zip": return "压缩包"
    return ""
lines = ["# 目录结构", "", "> 由 `scripts/生成目录结构.py` 生成；增删文件后重新运行。", "", "```text", "EffectFuzz/"]
def walk(d, depth):
    entries = sorted([x for x in d.iterdir() if x.name not in ("__pycache__", "_待核对", ".git")], key=lambda x: (x.is_file(), x.name))
    for x in entries:
        rel = x.relative_to(ROOT).as_posix(); pad = "    " * depth
        if x.is_dir():
            lines.append(f"{pad}├── {x.name}/" + (f"    # {DIRS[rel]}" if rel in DIRS else "")); walk(x, depth + 1)
        else:
            t = desc(x, rel); lines.append(f"{pad}├── {x.name}" + (f"    # {t}" if t else ""))
walk(ROOT, 0); lines += ["```", ""]
(ROOT / "目录结构.md").write_text("\n".join(lines), encoding="utf-8"); print("写好 目录结构.md，", len(lines) - 7, "行")
