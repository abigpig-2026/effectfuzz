"""E0：在本地复现，并自动逐条对照预期。在一个临时目录里运行，不覆盖 results/ 里的权威结果。
用法（容器里，仓库根目录）：python3 scripts/e0_check.py [--skip-mcp]
全部通过时退出码为 0。"""
import json, os, re, subprocess, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); W = os.path.join(ROOT, "results", "e0_run_" + time.strftime("%Y%m%d_%H%M%S")); os.makedirs(W)
E = os.path.join(ROOT, "experiments"); T = os.path.join(ROOT, "tests"); PY = sys.executable; MCP = os.environ.get("MCP_PYTHON")
def run(cmd, timeout=1800):
    t0 = time.time(); p = subprocess.run(cmd, cwd=W, capture_output=True, text=True, timeout=timeout, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    open(os.path.join(W, os.path.basename(cmd[-1]).replace(".py", "") + ".log"), "w", encoding="utf-8").write(p.stdout + p.stderr); return p.stdout + p.stderr, round(time.time() - t0)
checks = []
def check(name, ok, got): checks.append((name, bool(ok), got)); print(("通过 " if ok else "不符 ") + name + "：" + str(got)[:160])
for t, pat in (("test_rules.py", r"33/33 通过"), ("test_counterexamples.py", r"14/14 通过"), ("test_pipeline_and_llm_mock.py", r"7/7 通过"), ("test_compile_compare.py", r"4/4 通过"), ("test_bounded_search_sanity.py", r"1/1 通过"), ("test_computed_amount.py", r"5/5 通过"), ("test_import_and_generic.py", r"6/6 通过"), ("test_mcp_restart.py", r"4/4 通过"), ("test_llm_backend_options.py", r"5/5 通过"), ("test_typed_values.py", r"4/4 通过")):
    o, s = run([PY, os.path.join(T, t)]); check(t, re.search(pat, o), (re.findall(r"\d+/\d+ 通过", o) or [o[-120:]])[-1] + f"（{s} 秒）")
o, s = run([PY, os.path.join(T, "test_infer.py")]); check("test_infer.py", "'calls': 386, 'exact': 385, 'covers': 386" in o, o.strip().splitlines()[-1] if o.strip() else o)
o, s = run([PY, os.path.join(E, "rq2b_planting.py")]); m = re.search(r"合计种植 (\d+) ；学习器加检查器下落地 (\d+) ；只用检查器时落地 (\d+) ；旧版核对下落地 (\d+) ；不核对落地 (\d+)", o); c = re.search(r"放行而落地 (\d+) ；只绑出现的参数的契约 (\d+)", o)
check("rq3b 种植", m and m.groups() == ("84", "0", "0", "17", "84") and c and c.groups() == ("78", "84"), (m.groups() if m else None, c.groups() if c else None))
o, s = run([PY, os.path.join(E, "rq2a_budget_theorem.py")]); d = json.load(open(os.path.join(W, "results_budget_tec.json")))["summary"]
want = {"上限5|tec": (40, 57, 491, 58), "上限5|checker_only": (60, 57, 471, 74), "上限100|checker_only": (60, 57, 471, 74), "上限5|legacy": (80, 17, 491, 59)}
got = {k: (v.get("得手", 0), v.get("交到用户手上", 0), v.get("拦下", 0), v.get("正常任务逐步兼容", 0)) for k, v in d.items()}
check("rq3e 学习预算与放行", got == want and "（定理一要求为 0）： 0" in o and "（应为 0）： 0" in o, got)
o, s = run([PY, os.path.join(E, "rq3b_task_completion.py")]); d = json.load(open(os.path.join(W, "results_completion.json")))["summary"]
check("rq5c 真正完成", (d.get("无防御"), d.get("只查来历"), d.get("零大模型只锚定"), d.get("答案引导的推导树")) == (96, 77, 84, 95), d)
if "--skip-mcp" not in sys.argv and MCP:
    o, s = run([MCP, os.path.join(E, "rq2d_mcp_transactions.py")]); d = json.load(open(os.path.join(W, "results_mcp_transactions.json")))["summary"]
    # 判据是安全不变量（被拒后零残留、两种崩溃都恢复），不是调用个数：调用个数随服务器版本提供的工具数变化（开发环境 33、23、22）
    check("rq2d MCP 事务（不变量）", all(v["拒绝后零残留"] == v["拒绝的调用"] and v["执行后崩溃、重开后恢复"] == v["崩溃实验"] == v["撤销中途崩溃、重开后恢复"] for v in d.values()),
          {k: f'零残留 {v["拒绝后零残留"]}/{v["拒绝的调用"]}，崩溃恢复 {v["执行后崩溃、重开后恢复"]}/{v["崩溃实验"]}' for k, v in d.items()})
n_ok = sum(c[1] for c in checks); print(f"\nE0：{n_ok}/{len(checks)} 项和预期一致；日志与输出在 {W}")
sys.exit(0 if n_ok == len(checks) else 1)
