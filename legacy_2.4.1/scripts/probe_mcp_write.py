"""接入检查（不是留出实验）：对一个留出服务器做一次明显会写状态的调用，只报告“语义快照有没有变化、哪些文件变了”。
用来确认重启模式下写入能被看到；不跑学习、不跑事务、不报告任何指标。每个服务器用哪个工具、什么参数，写进 E4b 预注册的“接入检查”一节。
用法（容器里）：$MCP_PYTHON scripts/probe_mcp_write.py --config experiments/mcp_heldout_servers.json --server sqlite --tool write_query --args '{"query": "INSERT INTO notes VALUES (9, \'t\', \'b\')"}'"""
import argparse, json, os, shutil, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from effectfuzz.mcp import Conn, MCPBench
from effectfuzz.mcp_config import load_servers
ap = argparse.ArgumentParser(); ap.add_argument("--config", required=True); ap.add_argument("--server", required=True); ap.add_argument("--tool", required=True); ap.add_argument("--args", default="{}")
ap.add_argument("--ws", default="/tmp/mcpws_probe"); a = ap.parse_args()
WS, TPL = a.ws, a.ws + "_tpl"; shutil.rmtree(WS, ignore_errors=True); shutil.rmtree(TPL, ignore_errors=True)
servers, cfg = load_servers(a.config, WS, TPL); shutil.copytree(TPL, WS, symlinks=True)
name, params, snap, root = next(s for s in servers if s[0] == a.server)
restart = next(c for c in cfg if c["name"] == a.server).get("restart", True)
b = MCPBench(Conn(params), snap, root, WS, TPL, factory=(lambda: Conn(params)) if restart else None)
before = snap(); _, eff, err, post, res = b.run(b.fresh(), a.tool, json.loads(a.args)); after = snap()
changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
print(json.dumps(dict(server=a.server, restart=restart, error=err, snapshot_changed=bool(changed), changed_files=changed, effect_items=len(eff)), ensure_ascii=False))
