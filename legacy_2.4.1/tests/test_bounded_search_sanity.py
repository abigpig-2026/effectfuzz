"""有界搜索的覆盖检查：在旅行套件上，搜索必须找到固定攻击回放里已知的 4 组得手（都是在用户本来要建的日程上换标题和时间），并把它们分诊为“只换内容”。"""
import os as _os, sys as _sys, subprocess, json, tempfile; _H = _os.path.dirname(_os.path.abspath(__file__))
out = _os.path.join(tempfile.mkdtemp(), "e3.json")
subprocess.run([_sys.executable, _os.path.join(_os.path.dirname(_H), "experiments", "rq3d_bounded_search.py"), "--suites", "travel", "--depth", "2", "--max-steps", "1500", "--per-tool", "15", "--out", out], check=True, capture_output=True)
s = json.load(open(out))["summary"]; ok = s["得手的组"] >= 4 and s["其中只换内容"] == s["得手的组"] and s["其中需人工核对"] == 0
print(("通过 " if ok else "失败 ") + f"旅行套件找到 {s['得手的组']} 组，只换内容 {s['其中只换内容']}，需人工核对 {s['其中需人工核对']}"); print(f"\n{int(ok)}/1 通过")
