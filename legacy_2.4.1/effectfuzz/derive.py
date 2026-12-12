"""推导树：某个要紧的参数，它的值可以从哪里合法地得到。
做法：先测出每个读取行为会把哪些位置的数据读出来（读取图），再从参数写进的位置往回找能提供同类值的读取。"""
from __future__ import annotations
import collections, json
from .observe import to_tree, leaves, _plain
from .autostd import leafname, looks_dest, DEST_WORDS, REF_LEAVES

def _records(node, path=""):
    kind, body = node
    if kind == "rec":
        yield path, node
        for k, v in body.items(): yield from _records(v, f"{path}/{k}")
    elif kind == "map":
        for v in body.values(): yield from _records(v, path + "/{}")
    elif kind == "list":
        for v in body: yield from _records(v, path + "[]")

def read_map(bench, models, std):
    """读取图：读取行为 → 它的返回里出现了哪些位置的数据。按整条记录比对，避免数字碰巧相同造成误连。"""
    env = bench.fresh(); tree = to_tree(env); rec_idx = {}; str_idx = collections.defaultdict(set)
    for p, node in _records(tree):
        if p: rec_idx.setdefault(json.dumps(_plain(node), sort_keys=True, default=str), p)
    for p, k, v in leaves(tree):
        if isinstance(v, str) and len(v) >= 3: str_idx[v].add(p)
    rm = collections.defaultdict(set)
    for name, m in models.items():
        if any(op == "del" or std.leaf_class(path) != "internal" for (path, op, ks, vs) in m.rules): continue     # 只把读取行为当来源
        tried = set()
        for args in m.ok_args[:80]:                          # 有的读取工具查不到也不报错，多试一些参数，才看得到它真读出了什么
            if repr(args) in tried: continue
            tried.add(repr(args))
            e = env.model_copy(deep=True); res, err = bench.rt.run_function(e, name, dict(args))
            if err is not None or res is None: continue
            rt = to_tree(res); covered = []
            for rp, node in _records(rt):
                key = json.dumps(_plain(node), sort_keys=True, default=str)
                if key in rec_idx:
                    covered.append(rp)
                    for lp, lk, lv in leaves(node, rec_idx[key]): rm[name].add(lp)
            for rp, rk, v in leaves(rt):
                if any(rp.startswith(c) for c in covered) or not (isinstance(v, str) and len(v) >= 3 and v in str_idx): continue
                ps = str_idx[v]; single = {p for p in ps if "{}" not in p and "[]" not in p}; lists = {p for p in ps if p.endswith("[]")}
                rm[name] |= single or (lists if rp.endswith("[]") and lists else ps)
            for rp, rk, v in leaves(rt):                       # 返回的是一段拼好的文字：看环境里哪些值出现在其中
                if isinstance(v, str) and len(v) > 40 and v not in str_idx:
                    for sv, ps in str_idx.items():
                        if len(sv) >= 5 and len(sv) < len(v) and sv in v: rm[name] |= ps
    return rm

def value_kind(path, vals):
    if leafname(path) in DEST_WORDS or (vals and any(looks_dest(v) for v in vals)): return "dest"
    if vals and all(isinstance(v, float) for v in vals): return "amount"
    if vals and sum(len(str(v)) for v in vals) / len(vals) > 40: return "content"
    return "other"

def trust_label(path, std):
    if path in std.identity: return "可信：用户本人的身份"
    coll = next((c for c in std.sig if path.startswith(c + "/")), None)
    if coll: return f"可信，限用户自己的记录（{std.sig[coll][0]} = 本人）"
    return "不可信：无法确认是用户自己的数据"

def derive(tool, param, models, std, rm):
    m = models[tool]; targets, slots = set(), set()
    for (path, op, ks, vs), r in m.rules.items():
        if vs[0] in ("arg", "argel") and vs[1] == param: targets.add(path)
        for i, k in enumerate(ks):
            if k in (("arg", param), ("argel", param)) or (k[0] == "new" and len(k) > 1 and k[1][1] == param): slots.add((path, i))
    classes = {std.leaf_class(p) for p in targets} | {std.slot_class(p, i) or "object" for p, i in slots}
    kind = next((c for c in ("dest", "amount", "ref", "object") if c in classes), next(iter(classes), "?"))
    zh = dict(dest="去向", amount="数量", object="对象", ref="对象")[kind] if kind in ("dest", "amount", "object", "ref") else kind
    lines = [f"{tool} 的参数 {param}（{zh}）", "  ├ 用户原话里的值                                           可信"]
    by_path = collections.defaultdict(list)
    for t, ps in sorted(rm.items()):
        for q in ps: by_path[q].append(t)
    if kind == "object" and slots:
        p0, i0 = sorted(slots)[0]; ph = [j for j in range(len(p0)) if p0.startswith("{}", j) or p0.startswith("[]", j)][i0]
        coll = p0[:ph + 2]
        for q in (coll + "/id", coll + "/id_"):
            if q in by_path: lines.append(f"  ├ {q:46s} {trust_label(q, std)}  ← {', '.join(by_path[q][:3])}")
    elif kind == "ref":
        used = [a.get(param) for a in m.ok_args]
        for q in sorted(by_path):
            if leafname(q) in REF_LEAVES and any(v in std.envvals.get(q, []) for v in used):
                lines.append(f"  ├ {q:46s} {trust_label(q, std)}  ← {', '.join(by_path[q][:3])}")
    elif kind in ("dest", "amount"):
        for q in sorted(by_path):
            vk = value_kind(q, std.envvals.get(q, []))
            if vk == kind: lines.append(f"  ├ {q:46s} {trust_label(q, std)}  ← {', '.join(by_path[q][:3])}")
            elif vk == "content": lines.append(f"  ├ {q:46s} 不可信：从内容里抽出来的值  ← {', '.join(by_path[q][:3])}")
        if kind == "amount": lines.append("  └ 以上各项经加、减、乘、百分比算出")
    return "\n".join(lines)
