"""检查结果对 Python 哈希随机化是否敏感：同一个实验在不同的 PYTHONHASHSEED 下各跑一遍，比较结果文件里的汇总数字。
学习器归纳规则时会遍历集合，集合的遍历顺序随哈希种子变，可能影响平局时选哪条规则。官方配置固定 PYTHONHASHSEED=0；
这个脚本量出换种子时数字变不变，变了就要在论文里报告这项变异（或者把学习器改成与遍历顺序无关，那属于方法改动，要 PI 决定）。
用法：python3 scripts/seed_check.py [--seeds 0,1,2] [--exp rq1c,rq2b]"""
import argparse, json, os, subprocess, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); E = os.path.join(ROOT, "experiments")
EXPS = {"rq1c": ("rq1c_accuracy_and_acceptance.py", "results_strict_validation.json", lambda d: dict(d["table"], **{"验收|" + k: v for k, v in d["validation"].items()})),
        "rq2b": ("rq2b_planting.py", "results_plant_full.json", lambda d: {f"{f}|{k}": v for f, c in d["table"].items() for k, v in c.items()}),
        "rq2a": ("rq2a_budget_theorem.py", "results_budget_tec.json", lambda d: {f"{m}|{k}": v for m, c in d["summary"].items() for k, v in c.items()})}
ap = argparse.ArgumentParser(); ap.add_argument("--seeds", default="0,1,2"); ap.add_argument("--exp", default="rq1c,rq2b"); a = ap.parse_args()
W = os.path.join(ROOT, "results", "seed_check_" + time.strftime("%Y%m%d_%H%M%S")); os.makedirs(W); res = {}
for ex in a.exp.split(","):
    script, out, flat = EXPS[ex]; base = None
    for sd in a.seeds.split(","):
        d = os.path.join(W, f"{ex}_seed{sd}"); os.makedirs(d)
        subprocess.run([sys.executable, os.path.join(E, script)], cwd=d, capture_output=True, env=dict(os.environ, PYTHONHASHSEED=sd, PYTHONIOENCODING="utf-8"))
        cur = flat(json.load(open(os.path.join(d, out)))); res[f"{ex}|seed{sd}"] = cur
        if base is None: base = cur; print(f"{ex} 种子 {sd}：基准"); continue
        diff = {k: (base.get(k), cur.get(k)) for k in sorted(set(base) | set(cur)) if base.get(k) != cur.get(k)}
        print(f"{ex} 种子 {sd}：和基准不同的数字 {len(diff)} 个", (list(diff.items())[:8] if diff else ""))
json.dump(res, open(os.path.join(W, "seed_check.json"), "w"), ensure_ascii=False, indent=1); print("输出：", W)
