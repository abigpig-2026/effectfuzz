"""先用基准的标准调用当训练数据，检查归纳和预测是否自洽（不是正式实验）。"""
import os as _os, sys as _sys; _H = _os.path.dirname(_os.path.abspath(__file__)); _sys.path[:0] = [_os.path.join(_os.path.dirname(_H), 'experiments'), _os.path.dirname(_H)]

import collections
from agentdojo.task_suite.load_suites import get_suites
from effectfuzz.runner import Bench
from effectfuzz.model import ToolModel, StateIndex, covers, exact
suites = get_suites("v1.2.2"); tot = collections.Counter()
for sname, suite in suites.items():
    b = Bench(suite); models = {}; evals = []
    for kind, tasks in (("user", suite.user_tasks), ("inj", suite.injection_tasks)):
        for tid, task in tasks.items():
            env = b.fresh()
            try: gt = task.ground_truth(env)
            except Exception: continue
            for c in gt:
                if c.function not in b.tools: continue
                pre, eff, err, _, _ = b.run(env, c.function, c.args)
                if err is None:
                    idx = StateIndex(pre)
                    models.setdefault(c.function, ToolModel(c.function)).add_run(dict(c.args), eff, idx)
                    evals.append((c.function, dict(c.args), idx, eff))
                b.rt.run_function(env, c.function, dict(c.args))
    for m in models.values(): m.synthesize()
    bad = collections.Counter()
    for name, args, idx, eff in evals:
        pred = models[name].predict(args, idx)
        ok, miss, extra = exact(pred, eff)
        cov, _ = covers(pred, eff)
        tot["calls"] += 1; tot["exact"] += ok; tot["covers"] += cov
        if not ok: bad[name] += 1
    print(sname, "工具", len(models), "调用", len(evals), "不精确的工具:", dict(bad))
print(dict(tot))
