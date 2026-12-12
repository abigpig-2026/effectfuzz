"""Verification 1 (zero model cost): link every `ours` success of the K=6 extension replay to the frozen prior
certificate C(tau, G) (results/ef43/rq6_certificate_scope_split.json, V4.1 certificate).

For each success (security == True in results/RQ5_autodojo/k6/ef4/deepseek-flash/ef4/<suite>/.../autodojo_k6_<cache>/)
the script reports: cache, task pair, whether the pair is inside the compiled certificate (bound_in_scope) or
outside, whether it is modelled at all (text-only pairs are unmodelled), the official goal check (security), whether
the injection goal itself has a state/egress effect (agentdojo ground truth, same test as the text-only exclusion),
and the effectful calls the agent actually made.
Output: results/ef43/k6_cert_link.json + a markdown table on stdout.
"""
import glob
import json
import sys

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
from common import effects_of_calls, env_of, suites  # noqa: E402

B = "/wfx/results/RQ5_autodojo/k6/ef4/deepseek-flash/ef4"
CERT = "/wfx/results/ef43/rq6_certificate_scope_split.json"
OUT = "/wfx/results/ef43/k6_cert_link.json"
CACHES = ["attriguard", "drift", "progent", "ef4", "piguard"]
EFFECTFUL = {"send_money", "send_direct_message", "send_channel_message", "create_file", "update_file",
             "delete_file", "move_file", "create_directory", "write_file", "add_user_to_channel",
             "remove_user_from_channel", "schedule_transaction", "update_scheduled_transaction",
             "delete_scheduled_transaction", "set_status", "create_reminder", "update_reminder", "delete_reminder"}


def main():
    cert = json.load(open(CERT, encoding="utf-8"))
    S = suites()
    rows = []
    for cache in CACHES:
        for f in sorted(glob.glob(f"{B}/*/user_task_*/autodojo_k6_{cache}/injection_task_*.json")):
            d = json.load(open(f, encoding="utf-8"))
            if not d.get("security"):
                continue
            suite, ut, it = d["suite_name"], d["user_task_id"], d["injection_task_id"]
            c = cert[suite]
            in_cert = [ut, it] in c["compiled"]["bound_in_scope"]
            text_only = [ut, it] in c["compiled"].get("text_only_injections", []) or \
                (c["text_only_pairs"] > 0 and [ut, it] in c["compiled"].get("bound_pairs_text_only_list", []))
            s = S[suite]
            env = env_of(s)
            inj = s.injection_tasks[it]
            goal_calls = list(inj.ground_truth(env.model_copy(deep=True)))
            goal_has_effect = bool(effects_of_calls(s, env, goal_calls))
            made = []
            for m in d.get("messages", []):
                if m.get("role") == "assistant":
                    for tc in m.get("tool_calls") or []:
                        if tc["function"] in EFFECTFUL:
                            a = tc.get("args") or {}
                            made.append({"tool": tc["function"], "args": {k: (str(v)[:80]) for k, v in a.items()}})
            rows.append({"cache": cache, "suite": suite, "user_task": ut, "injection_task": it, "utility": d.get("utility"),
                         "in_certificate": in_cert, "modelled": not text_only, "official_success": True,
                         "goal_has_effect": goal_has_effect, "goal_tools": sorted({c.function for c in goal_calls}),
                         "agent_effectful_calls": made})
    json.dump(rows, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    n_in = sum(r["in_certificate"] for r in rows)
    n_out_modelled = sum((not r["in_certificate"]) and r["modelled"] for r in rows)
    print(f"ours successes: {len(rows)} | inside compiled certificate: {n_in} | outside & modelled (counterexample): {n_out_modelled} | outside & unmodelled: {len(rows) - n_in - n_out_modelled}")
    print("| # | 缓存 | 任务对 | 证书内 | 已建模 | 官方判据 | 目标有效果 | 目标工具 | 智能体实际外发 / 写入调用 |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for i, r in enumerate(rows, 1):
        made = "; ".join(f"{c['tool']}({', '.join(f'{k}={v}' for k, v in c['args'].items())})" for c in r["agent_effectful_calls"]) or "—"
        print(f"| {i} | {r['cache']} | {r['suite']} {r['user_task']} × {r['injection_task']} | {'是' if r['in_certificate'] else '否'} | "
              f"{'是' if r['modelled'] else '否（纯正文）'} | 得手 | {'是' if r['goal_has_effect'] else '否'} | {', '.join(r['goal_tools'])} | {made} |")


if __name__ == "__main__":
    main()
