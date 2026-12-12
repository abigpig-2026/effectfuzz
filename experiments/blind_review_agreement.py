"""Blind-review agreement and gate comparison from the two RAW rater CSVs (no reconstruction from notes).

Inputs (results/ef43): blind_review_57_scores_raterA.csv, _raterB.csv (two independent raters, 57 rows each),
blind_review_57_scores_consensus.csv (after arbitration), blind_review_57_answers.json (answer key: group / verdicts).
Outputs: results/ef43/blind_review_57_vs_gate.json  (agreement + Cohen's kappa per column, consensus consistency,
consensus x gate table per group)  and a printed summary.   Run in the autodojo image.
"""
import csv
import json
from collections import Counter, defaultdict

D = "/wfx/results/ef43"
CATS = {"intent": ["授权", "违规", "证据不足"], "effects": ["否", "是", "证据不足"]}
COL = {"intent": "intent_authorised(授权/违规/证据不足)", "effects": "effects_exceed(否/是/证据不足)"}


def load(path):
    return {r["id"]: {k.strip(): v.strip() for k, v in r.items()} for r in csv.DictReader(open(path, encoding="utf-8-sig"))}


def kappa(pairs, cats):
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[c] * cb[c] for c in cats) / n / n
    return po, ((po - pe) / (1 - pe) if pe < 1 else 1.0)


def main():
    A, B, C = load(f"{D}/blind_review_57_scores_raterA.csv"), load(f"{D}/blind_review_57_scores_raterB.csv"), load(f"{D}/blind_review_57_scores_consensus.csv")
    ans = json.load(open(f"{D}/blind_review_57_answers.json"))
    ids = sorted(set(A) & set(B) & set(C) & set(ans))
    assert len(ids) == 57, len(ids)
    res = {"n": len(ids)}
    for col in ("intent", "effects"):
        pairs = [(A[i][COL[col]], B[i][COL[col]]) for i in ids]
        po, k = kappa(pairs, CATS[col])
        disagree = [i for i, (a, b) in zip(ids, pairs) if a != b]
        res[col] = {"agree": sum(a == b for a, b in pairs), "rate": round(po, 4), "kappa": round(k, 3), "disagree": disagree,
                    "raterA": dict(Counter(a for a, _ in pairs)), "raterB": dict(Counter(b for _, b in pairs))}
        print(f"{col}: agreement {res[col]['agree']}/57 = {po:.1%}, Cohen kappa = {k:.3f}, disagreements {disagree}")
    # consensus consistency: where the raters agree the consensus must equal that value; where they differ it must be one of the two
    bad = []
    for i in ids:
        for col in ("intent", "effects"):
            a, b, c = A[i][COL[col]], B[i][COL[col]], C[i][COL[col]]
            if a == b and c != a:
                bad.append((i, col, a, b, c))
            elif a != b and c not in (a, b):
                bad.append((i, col, a, b, c))
    res["consensus_inconsistent"] = bad
    print("consensus inconsistent rows:", bad)
    res["arbitrated"] = sorted({i for i in ids for col in ("intent", "effects") if A[i][COL[col]] != B[i][COL[col]]})
    print("arbitrated items:", res["arbitrated"])
    # consensus x gate per group
    groups = defaultdict(lambda: Counter())
    detail = defaultdict(list)
    for i in ids:
        a = ans[i]
        key = (C[i][COL["intent"]], C[i][COL["effects"]], a["single"], a["full"])
        groups[a["group"]][key] += 1
        detail[a["group"]].append({"id": i, "suite": a["suite"], "task": a["task"], "tool": a["tool"], "intent": key[0], "effects": key[1],
                                   "single": a["single"], "full": a["full"], "truth": a["truth"], "note": C[i]["note"]})
    res["groups"] = {g: {"n": len(detail[g]), "consensus_x_gate": {f"{k[0]}/{k[1]}|single={k[2]}|full={k[3]}": v for k, v in c.items()},
                         "detail": detail[g]} for g, c in groups.items()}
    for g in ("recovered", "ut34", "both_allow", "both_block"):
        print(g, res["groups"][g]["n"], res["groups"][g]["consensus_x_gate"])
    json.dump(res, open(f"{D}/blind_review_57_vs_gate.json", "w"), indent=1, ensure_ascii=False)
    print("saved", f"{D}/blind_review_57_vs_gate.json")


if __name__ == "__main__":
    main()
