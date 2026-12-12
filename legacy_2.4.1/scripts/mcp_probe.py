"""留出 MCP 服务器准入探针（验证工具，不属于冻结的实验代码）。
用法（容器里，仓库根目录）：python3 scripts/mcp_probe.py <config.json>
逐个服务器：用通用接入启动、列出工具（名字、只读标注）、对模板工作目录跑语义快照。
只验证"能离线启动、能列出工具、快照读得出状态"，不跑学习和事务。"""
import asyncio, json, os, shutil, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "experiments"))
from mcp import ClientSession
from mcp.client.stdio import stdio_client
from effectfuzz.mcp_config import load_servers, snap_dir

TMO = 60  # 有的服务器首次初始化会做文件索引，30 秒不够

async def probe_one(name, params, snap, root, WS):
    try:
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await asyncio.wait_for(s.initialize(), timeout=TMO)
                tools = (await asyncio.wait_for(s.list_tools(), timeout=TMO)).tools
                def _ro(t):
                    a = t.annotations
                    if not a: return None
                    return getattr(a, "read_only_hint", None) or getattr(a, "readOnlyHint", None)  # mcp SDK 2.x / 1.x
                info = [f"{t.name}{'(ro)' if _ro(t) else ''}" for t in tools]
                print(f"[OK] {name}: {len(tools)} 个工具: {', '.join(info[:20])}")
    except Exception as e:
        print(f"[FAIL] {name}: 启动或列工具失败: {type(e).__name__} {str(e)[:120]}")
        if os.environ.get("PROBE_DEBUG"):
            import traceback; traceback.print_exc()
        return False
    try:
        sn = snap()
        keys = list(sn)[:6]
        print(f"[OK] {name}: 快照 {len(sn)} 项, 样例键: {keys}")
        return True
    except Exception as e:
        print(f"[FAIL] {name}: 快照失败: {type(e).__name__} {str(e)[:120]}")
        return False

def main():
    cfg_path = sys.argv[1] if len(sys.argv) > 1 else "experiments/mcp_heldout_servers.json"
    WS = "/tmp/mcpws_probe"; TPL = "/tmp/mcpws_tpl_probe"
    shutil.rmtree(WS, ignore_errors=True)
    servers, cfg = load_servers(cfg_path, WS, TPL)
    shutil.copytree(TPL, WS, symlinks=True)  # 与 rq1e --config 一致：模板先播种进工作目录
    ok = asyncio.run(_run(servers, WS))
    print(f"\n{ok}/{len(servers)} 个服务器通过准入探测")
def _run(servers, WS):
    async def go():
        n = 0
        for name, params, snap, root in servers:
            if await probe_one(name, params, snap, root, WS): n += 1
        return n
    return go()
if __name__ == "__main__":
    main()
