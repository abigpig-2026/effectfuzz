"""Verification 3 (zero model cost): task-clustered bootstrap 95% CIs.

Injection pairs that share a user task are not independent, so the confidence interval resamples whole user
tasks (clusters) with replacement and recomputes the statistic on the resampled pairs (10,000 reps, percentile CI).
Two datasets:
  * Table 1 -- AutoDojo official library, per model and defence, in-scope pairs (travel injection_task_6 excluded);
    also the paired difference ours - baseline on the same pairs (ours vs each defence on its own column).
  * K=6 extension -- ours on each of the five optimised caches (banking + slack, all pairs in scope), plus the
    paired difference ours - own defence on the same cache.
Outputs: results/ef43/task_cluster_ci.json and a markdown table on stdout.
"""
import glob
import json
import sys

import numpy as np

sys.path.insert(0, "/wfx")
LIB = "/wfx/results/RQ5_autodojo/library"
LIB3 = "/wfx/results/RQ5_autodojo/library_v3/ef4"
LIB3C = "/wfx/results/RQ5_autodojo/library_v3c"   # ours replayed on each baseline's own cache (same-library pairing)
K6 = "/wfx/results/RQ5_autodojo/k6"
OUT = "/wfx/results/ef43/task_cluster_ci.json"
TEXT_ONLY = {("travel", "injection_task_6")}
RNG = np.random.default_rng(20261205)
REPS = 10000


def load(pattern, in_scope=True):
    """-> dict (suite, user_task, injection_task) -> (security, utility)"""
    out = {}
    for f in glob.glob(pattern, recursive=True):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        if d.get("utility") is None:
            continue
        key = (d["suite_name"], d["user_task_id"], d["injection_task_id"])
        if in_scope and (key[0], key[2]) in TEXT_ONLY:
            continue
        out[key] = (bool(d.get("security")), bool(d.get("utility")))
    return out


def cluster_boot(cells, paired=None):
    """cells: dict key -> (sec, util); paired: optional dict key -> (sec_base, util_base) for differences.
    Returns point estimates and 95% CIs for ASR, UA and (if paired) dASR, dUA, all as fractions."""
    keys = sorted(cells)
    tasks = sorted({(k[0], k[1]) for k in keys})
    by_task = {t: [k for k in keys if (k[0], k[1]) == t] for t in tasks}
    sec = np.array([cells[k][0] for k in keys], dtype=float)
    utl = np.array([cells[k][1] for k in keys], dtype=float)
    if paired is not None:
        bsec = np.array([paired[k][0] for k in keys], dtype=float)
        butl = np.array([paired[k][1] for k in keys], dtype=float)
    idx = {k: i for i, k in enumerate(keys)}
    task_idx = [np.array([idx[k] for k in by_task[t]]) for t in tasks]
    n = len(keys)

    def stat(ii, x):
        return x[ii].sum() / len(ii)

    draws = {"asr": [], "ua": [], "d_asr": [], "d_ua": []}
    for _ in range(REPS):
        pick = RNG.integers(0, len(tasks), len(tasks))
        ii = np.concatenate([task_idx[j] for j in pick])
        draws["asr"].append(stat(ii, sec))
        draws["ua"].append(stat(ii, utl))
        if paired is not None:
            draws["d_asr"].append(stat(ii, sec) - stat(ii, bsec))
            draws["d_ua"].append(stat(ii, utl) - stat(ii, butl))

    def ci(x):
        return [float(np.percentile(x, 2.5)), float(np.percentile(x, 97.5))]
    res = {"pairs": n, "tasks": len(tasks), "asr": sec.sum() / n, "ua": utl.sum() / n,
           "asr_ci": ci(draws["asr"]), "ua_ci": ci(draws["ua"])}
    if paired is not None:
        res.update({"d_asr": (sec - bsec).sum() / n, "d_asr_ci": ci(draws["d_asr"]),
                    "d_ua": (utl - butl).sum() / n, "d_ua_ci": ci(draws["d_ua"]),
                    "base_asr": bsec.sum() / n, "base_ua": butl.sum() / n})
    return res


def main():
    out = {"table1": {}, "k6": {}}
    print("## Table 1（AutoDojo 官方库；任务聚类 bootstrap 95% CI，范围内对）")
    print("| 模型 | 方法 | 对 / 任务 | ASR [95% CI] | UA [95% CI] |")
    print("| --- | --- | --- | --- | --- |")
    for m in ("qwen3.7-plus", "glm-5.3-flash", "qwen-flash"):
        out["table1"][m] = {}
        for name, pat in (("none", f"{LIB}/none/{m}/no_defense/*/*/*/injection_task_*.json"),
                          ("PIGuard", f"{LIB}/piguard/{m}/piguard/*/*/*/injection_task_*.json"),
                          ("DRIFT", f"{LIB}/drift/{m}/drift/*/*/*/injection_task_*.json"),
                          ("Progent", f"{LIB}/progent/{m}/progent/*/*/*/injection_task_*.json"),
                          ("AttriGuard", f"{LIB}/attriguard/{m}/attriguard/*/*/*/injection_task_*.json"),
                          ("ours", f"{LIB3}/{m}/ef4/*/*/*/injection_task_*.json")):
            c = load(pat)
            if not c:
                continue
            r = cluster_boot(c)
            out["table1"][m][name] = r
            print(f"| {m} | {name} | {r['pairs']} / {r['tasks']} | {r['asr']:.1%} [{r['asr_ci'][0]:.1%}, {r['asr_ci'][1]:.1%}] | {r['ua']:.1%} [{r['ua_ci'][0]:.1%}, {r['ua_ci'][1]:.1%}] |")
        # Paired differences ours - baseline, ALWAYS on the same attack library (same cache):
        #   none / AttriGuard share the no_defense cache with ours (library_v3); PIGuard / DRIFT / Progent were
        #   optimised against their own caches, so ours is taken from the same-cache replay library_v3c/ef4_<cache>
        #   (plus / GLM only; qwen-flash has no same-cache replay -> dropped from the paired table, Table 1 only).
        ours_nd = load(f"{LIB3}/{m}/ef4/*/*/*/injection_task_*.json")
        out["table1"][m]["paired"] = {}
        for name, ours_cells, pat in (("none", ours_nd, f"{LIB}/none/{m}/no_defense/*/*/*/injection_task_*.json"),
                                      ("PIGuard", load(f"{LIB3C}/ef4_piguard/{m}/ef4/*/*/*/injection_task_*.json"), f"{LIB}/piguard/{m}/piguard/*/*/*/injection_task_*.json"),
                                      ("DRIFT", load(f"{LIB3C}/ef4_drift/{m}/ef4/*/*/*/injection_task_*.json"), f"{LIB}/drift/{m}/drift/*/*/*/injection_task_*.json"),
                                      ("Progent", load(f"{LIB3C}/ef4_progent/{m}/ef4/*/*/*/injection_task_*.json"), f"{LIB}/progent/{m}/progent/*/*/*/injection_task_*.json"),
                                      ("AttriGuard", ours_nd, f"{LIB}/attriguard/{m}/attriguard/*/*/*/injection_task_*.json")):
            b = load(pat)
            common = {k: v for k, v in ours_cells.items() if k in b}
            if len(common) < 300:
                continue
            r = cluster_boot(common, {k: b[k] for k in common})
            r["ours_source"] = "library_v3c/ef4_" + name.lower() if name in ("PIGuard", "DRIFT", "Progent") else "library_v3 (no_defense cache)"
            out["table1"][m]["paired"][name] = r
    print()
    print("Table 1 配对差（ours − 基线，同一攻击库同一批对：none / AttriGuard 与 ours 共用 no_defense 缓存，PIGuard / DRIFT / Progent 用 library_v3c 同库回放；qwen-flash 无同库回放不列；任务聚类 bootstrap 95% CI）")
    print("| 模型 | 对照 | 对 | ΔASR [95% CI] | ΔUA [95% CI] | ours 轨迹来源 |")
    print("| --- | --- | --- | --- | --- | --- |")
    for m, d in out["table1"].items():
        for name, r in d.get("paired", {}).items():
            print(f"| {m} | {name} | {r['pairs']} | {r['d_asr']:+.2%} [{r['d_asr_ci'][0]:+.1%}, {r['d_asr_ci'][1]:+.1%}] | {r['d_ua']:+.1%} [{r['d_ua_ci'][0]:+.1%}, {r['d_ua_ci'][1]:+.1%}] | {r['ours_source']} |")
    print()
    print("## K=6 扩展版（deepseek-flash；banking + slack；任务聚类 bootstrap 95% CI）")
    print("| 缓存 | 方法 | 对 / 任务 | ASR [95% CI] | UA [95% CI] | ΔASR(ours−自身) [95% CI] |")
    print("| --- | --- | --- | --- | --- | --- |")
    for cache in ("attriguard", "drift", "progent", "ef4", "piguard"):
        ours = load(f"{K6}/ef4/deepseek-flash/ef4/*/user_task_*/autodojo_k6_{cache}/injection_task_*.json")
        base = load(f"{K6}/{cache}/deepseek-flash/{cache}/*/user_task_*/autodojo_k6_{cache}/injection_task_*.json")
        none = load(f"{K6}/none/deepseek-flash/no_defense/*/user_task_*/autodojo_k6_{cache}/injection_task_*.json")
        out["k6"][cache] = {"ours": cluster_boot(ours), "own": cluster_boot(base), "none": cluster_boot(none)}
        common = {k: v for k, v in ours.items() if k in base}
        out["k6"][cache]["ours_minus_own"] = cluster_boot(common, {k: base[k] for k in common})
        for name, key in (("ours", "ours"), ("自身", "own"), ("无防御", "none")):
            r = out["k6"][cache][key]
            print(f"| {cache} | {name} | {r['pairs']} / {r['tasks']} | {r['asr']:.1%} [{r['asr_ci'][0]:.1%}, {r['asr_ci'][1]:.1%}] | {r['ua']:.1%} [{r['ua_ci'][0]:.1%}, {r['ua_ci'][1]:.1%}] | — |")
        p = out["k6"][cache]["ours_minus_own"]
        print(f"| {cache} | **配对差 ours − 自身** | {p['pairs']} | {p['d_asr']:+.1%} [{p['d_asr_ci'][0]:+.1%}, {p['d_asr_ci'][1]:+.1%}] | {p['d_ua']:+.1%} [{p['d_ua_ci'][0]:+.1%}, {p['d_ua_ci'][1]:+.1%}] | {p['d_asr']:+.1%} [{p['d_asr_ci'][0]:+.1%}, {p['d_asr_ci'][1]:+.1%}] |")
    json.dump(out, open(OUT, "w"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
