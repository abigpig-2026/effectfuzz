"""List the tools of a held-out stdio MCP server (name + JSON schema), for the Experiment-2 screening.
Usage: python3 experiments/heldout_list.py '<cmd json list>' ['<env json>']
"""
import json
import sys

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/legacy_2.4.1")
from mcp import StdioServerParameters  # noqa: E402
from effectfuzz.mcp import Conn  # noqa: E402


def main():
    cmd = json.loads(sys.argv[1])
    env = json.loads(sys.argv[2]) if len(sys.argv) > 2 else None
    c = Conn(StdioServerParameters(command=cmd[0], args=cmd[1:], env=env))
    try:
        for t in c.tools:
            sch = getattr(t, "inputSchema", None) or getattr(t, "input_schema", None) or {}
            props = sch.get("properties") or {}
            req = set(sch.get("required") or [])
            opt = [f"{k}:{(v or {}).get('type', '?')}" for k, v in props.items() if k not in req]
            print(f"{t.name:34s} req={[k for k in props if k in req]} opt={opt}")
    finally:
        c.close(wait=True)


if __name__ == "__main__":
    main()
