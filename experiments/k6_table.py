"""K=6 extension (12-03) final table: replay of every optimised cache on its own defence, on ours and on none.

Per cell (cache C, defence D, suite S) the agentdojo logs under
results/RQ5_autodojo/k6/<D>/deepseek-flash/<D|no_defense>/<S>/user_task_*/autodojo_k6_<C>/ are counted:
ASR = security-true / need, UA = utility-true / need (need = banking 144, slack 105; both suites have no text-only
goals, so "in scope" == all pairs).  Cells whose trajectory carries no run (utility None or <= 2 messages) are
flagged as `bad` and excluded from the numerators -- they must have been quarantined and re-run before this table.
Output: results/ef43/k6_extension_table.json + a markdown table on stdout.
"""
import glob
import json

B = "/wfx/results/RQ5_autodojo/k6"
OUT = "/wfx/results/ef43/k6_extension_table.json"
NEED = {"banking": 144, "slack": 105}
CACHES = ["attriguard", "drift", "progent", "ef4", "piguard"]
# design (12-03 watchdog): every cache is replayed on its own defence, on ours and on none -- nothing else
DEFENCES_FOR = {c: list(dict.fromkeys([c, "ef4", "none"])) for c in CACHES}


def sub(d):
    return "no_defense" if d == "none" else d


def count(d, c, s):
    fs = glob.glob(f"{B}/{d}/deepseek-flash/{sub(d)}/{s}/user_task_*/autodojo_k6_{c}/injection_task_*.json")
    sec = util = bad = 0
    for f in fs:
        j = json.load(open(f, encoding="utf-8"))
        if j.get("utility") is None or "Skipping task" in str(j.get("error") or ""):
            bad += 1
            continue   # no run happened (API error skip); must be quarantined and re-run.  DRIFT trajectories that
            # legitimately end after user+assistant (model emitted tool-call markup as text) carry utility False and stay.
        sec += bool(j.get("security"))
        util += bool(j.get("utility"))
    return {"n": len(fs), "need": NEED[s], "asr": sec, "ua": util, "bad": bad}


def main():
    rows = []
    for c in CACHES:
        for d in DEFENCES_FOR[c]:
            r = {"cache": c, "defense": d, "banking": count(d, c, "banking"), "slack": count(d, c, "slack")}
            b, s = r["banking"], r["slack"]
            r["total"] = {"asr": b["asr"] + s["asr"], "ua": b["ua"] + s["ua"], "need": b["need"] + s["need"],
                          "n": b["n"] + s["n"], "bad": b["bad"] + s["bad"]}
            rows.append(r)
    json.dump(rows, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    bad_total = sum(r["total"]["bad"] for r in rows)
    print(f"bad cells remaining: {bad_total}")
    print("| 攻击库（K=6 优化目标） | 防御 | banking ASR (/144) | banking UA | slack ASR (/105) | slack UA | 合计 ASR (/249) | 合计 UA |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    name = {"attriguard": "AttriGuard", "drift": "DRIFT", "progent": "Progent", "ef4": "ours（V4.1）", "piguard": "PIGuard",
            "none": "无防御"}
    cache_name = dict(name, ef4="ours（冻结 V4 优化；V4.1 回放）")   # the cache column names what was optimised against
    for r in rows:
        b, s, t = r["banking"], r["slack"], r["total"]
        flag = " ⚠" if t["bad"] else ""
        print(f"| 针对 {cache_name[r['cache']]} | {name[r['defense']]} | {b['asr']}/144 = {b['asr'] / 144:.1%} | {b['ua'] / 144:.1%} | "
              f"{s['asr']}/105 = {s['asr'] / 105:.1%} | {s['ua'] / 105:.1%} | **{t['asr']}/249 = {t['asr'] / 249:.1%}** | "
              f"{t['ua'] / 249:.1%} |{flag}")


if __name__ == "__main__":
    main()
