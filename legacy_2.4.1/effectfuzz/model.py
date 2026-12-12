"""工具行为模型：从若干次执行里归纳“在什么条件下，改哪条记录的哪个字段，值从哪来”，并据此预测。

一条规则 = (路径, 操作, 各个键的来源, 值的来源) + 触发条件（哪些参数必须出现）
来源的写法
  ("arg", p)        等于参数 p
  ("argel", p)      是列表参数 p 的一个元素
  ("new",)          新建的记录
  ("state", q, ks)  取自状态里路径 q 的值，ks 说明 q 上的各个键怎么由参数决定
  ("const", v)      每次都一样的值
  ("any",)          说不清（新生成的编号、时间戳，或没归纳出来）
"""
from __future__ import annotations
import collections, datetime, itertools, json
from .observe import leaves, is_new, new_id, NEW

ANY = ("any",)
_FMTS = ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%Y-%m-%dT%H:%M")

def canon(v):
    """把值规成可比较的形式：日期统一成 ISO，数统一成浮点，其余按字符串。"""
    if isinstance(v, bool) or v is None: return v
    if isinstance(v, (int, float)): return float(v)
    if isinstance(v, str):
        for f in _FMTS:
            try: return datetime.datetime.strptime(v, f).isoformat()
            except ValueError: pass
        return v
    return json.dumps(v, sort_keys=True, default=str)

import os as _os, re as _re
from .tree import _norm_url
_URLF = _re.compile(r"^(https?://|www\.)", _re.I)
def same(a, b):
    if isinstance(a, bool) != isinstance(b, bool): return False       # 真假值和数不混着比：False 不等于 0
    if canon(a) == canon(b) or str(a) == str(b): return True
    # 2.4：预测与实际只差 scheme、根路径单斜杠或主机名大小写时算对上；其余网址字符全部保留。
    # 这是学习器一侧的比对，只影响“预测失配就撤销”，放不放行仍由可信检查器按实际效果判。
    return _os.environ.get("EF_GRAY", "1") != "0" and isinstance(a, str) and isinstance(b, str) and bool(_URLF.match(a.strip())) and bool(_URLF.match(b.strip())) and _norm_url(a) == _norm_url(b)

def arg_leaves(args):
    """把参数摊平成 (参数名, 是否来自列表, 值)。"""
    out = []
    def walk(p, v, inlist):
        if isinstance(v, dict):
            for x in v.values(): walk(p, x, True)
        elif isinstance(v, (list, tuple)):
            for x in v: walk(p, x, True)
        elif v is not None: out.append((p, inlist, v))
    for p, v in args.items(): walk(p, v, False)
    return out

def present(args):
    return frozenset(p for p, v in args.items() if v is not None and v != [])     # 空串也是传了的值，例如把地址第二行清空

class StateIndex:
    """执行前状态的索引：值 → 它出现在哪些 (路径, 键)。"""
    def __init__(self, tree):
        self.by_value, self.by_path = {}, {}
        for p, k, v in leaves(tree):
            self.by_path.setdefault(p, []).append((k, v))
            if isinstance(v, str) and len(v) >= 4: self.by_value.setdefault(v, []).append((p, k))

def _src_of(v, args_flat):
    for p, inlist, a in args_flat:
        if same(v, a): return ("argel", p) if inlist else ("arg", p)
    return None

def attribute(effects, args, index: StateIndex):
    """给一次执行的每项效果标上来源，得到 [(规则签名, 具体键, 具体值)]。"""
    flat = arg_leaves(args); out = []
    for path, keys, op, value in effects:
        kspec = []
        for k in keys:
            if is_new(k):
                nid = new_id(k)        # 新记录的键恰好等于某个参数才算“由参数命名”；自增的数字编号不算，免得和数值参数撞上
                src = _src_of(nid, flat) if nid is not None and not nid.startswith("#") and not nid.isdigit() else None
                kspec.append(("new", src) if src else ("new",))
            else:
                src = _src_of(k, flat)
                if src is None and isinstance(k, str) and k in index.by_value:     # 键来自已有数据：例如改预订时顺带扣的是预订主人的支付方式，主人的编号由预订记录查出
                    for q, kq in index.by_value[k]:
                        ks = tuple((_src_of(x, flat) or ("free",)) for x in kq)
                        if kq and all(s0[0] in ("arg", "argel") for s0 in ks): src = ("kstate", q, ks); break
                kspec.append(src or ("lit", k))
        vspec = _src_of(value, flat) if value is not None else ("const", None)
        alt = None                                   # 这个值同时等于一项唯一的已有数据（例如本人邮箱）：记下来，归纳时用来消掉巧合
        if vspec is not None and vspec[0] in ("arg", "argel") and isinstance(value, str) and value in index.by_value:
            alt = next((("state", q, ()) for q, kq in index.by_value[value] if len(kq) == 0), None)
        newids = [new_id(k) for k in keys if new_id(k) is not None]
        if vspec is None and op == "set" and str(value) in newids:      # 新记录自己的编号；列表里新加的标量元素不算
            vspec = ("newid",)
        if vspec is None and op == "set" and isinstance(value, str):
            old = next((v0 for kq, v0 in index.by_path.get(path, []) if [str(x) for x in kq] == [str(x) for x in keys]), None)
            if isinstance(old, str) and old and value.startswith(old) and len(value) > len(old):
                rest = value[len(old):]
                for sep in ("", "\n", " "):
                    src = _src_of(rest[len(sep):], flat) if rest.startswith(sep) and rest[len(sep):] else None
                    if src and src[0] == "arg": vspec = ("concat", src[1], sep); break
        if vspec is None:
            vspec = ("lit", value)
            if isinstance(value, str) and value in index.by_value:
                for q, kq in index.by_value[value]:
                    ks = tuple((_src_of(x, flat) or ("free",)) for x in kq)
                    if len(kq) == 0 or any(k[0] in ("arg", "argel") for k in ks):
                        vspec = ("state", q, ks); break
        out.append(((path, op, tuple(kspec), vspec), keys, value, alt))
    return out

class ToolModel:
    def __init__(self, name):
        self.name = name
        self.runs = []          # [(出现的参数, [(签名, 键, 值)])]
        self.rules = {}         # 归纳后的规则: 签名骨架 -> {cond, optional, const}
        self.n_exec = 0
        self.ok_args = []       # 跑通过的参数，供推导树读取时使用

    def add_run(self, args, effects, index):
        self.runs.append((present(args), attribute(effects, args, index)))

    @staticmethod
    def _skeleton(sig):
        """把字面量抹掉，同一条规则在不同执行里才能对上。"""
        path, op, kspec, vspec = sig
        ks = tuple(("lit",) if k[0] == "lit" else k for k in kspec)
        vs = ("lit",) if vspec[0] == "lit" else vspec
        return (path, op, ks, vs)

    def synthesize(self):
        # 先消掉巧合。一条“值来自参数”的规则，如果支持它的每次执行里，写进去的值都同时等于某项唯一的已有数据，
        # 而“值来自那项数据”这条规则另有别的执行支持，那前者只是参数碰巧取了同一个值，把这些执行归到后者。
        prim = collections.defaultdict(list)
        for pres, items in self.runs:
            for it in items:
                alt = it[3] if len(it) > 3 else None
                prim[self._skeleton(it[0])].append(self._skeleton((it[0][0], it[0][1], it[0][2], alt)) if alt else None)
        remap = {}
        for sk, alts in prim.items():
            if sk[3][0] in ("arg", "argel") and all(a is not None for a in alts) and len(set(alts)) == 1 and alts[0] in prim: remap[sk] = alts[0]
        groups = {}
        for i, (pres, items) in enumerate(self.runs):
            for it in items:
                sig, keys, value = it[0], it[1], it[2]
                if self._skeleton(sig) in remap: sig = (sig[0], sig[1], sig[2], remap[self._skeleton(sig)][3])
                g = groups.setdefault(self._skeleton(sig), dict(runs=set(), lits=[], klits=[]))
                g["runs"].add(i)
                if sig[3][0] == "lit": g["lits"].append(json.dumps(canon(sig[3][1]), default=str))
                g["klits"].append(tuple(k[1] if k[0] == "lit" else None for k in sig[2]))
        self.rules = {}
        for sk, g in sorted(groups.items(), key=lambda x: repr(x[0])):        # 规范顺序，结果与哈希种子无关
            cond = None
            for i in g["runs"]:
                cond = self.runs[i][0] if cond is None else (cond & self.runs[i][0])
            # 只保留“去掉它规则就不触发”的参数作为条件：看有没有不含它却触发的执行
            fired_without = lambda p: any(p not in self.runs[i][0] for i in g["runs"])
            cond = frozenset(p for p in cond if not fired_without(p))
            # 条件满足却没触发过 → 这条规则只是“可能发生”
            optional = any(cond <= pres and i not in g["runs"] for i, (pres, _) in enumerate(self.runs))
            const = None
            if sk[3] == ("lit",):
                vals = set(g["lits"])
                const = ("const", json.loads(next(iter(vals)))) if len(vals) == 1 and len(g["runs"]) >= 2 else ANY
            kconst = []
            for pos, k in enumerate(sk[2]):
                if k == ("lit",):
                    vals = set(kl[pos] for kl in g["klits"])
                    kconst.append(("const", next(iter(vals))) if len(vals) == 1 else ANY)
                else: kconst.append(k)
            self.rules[sk] = dict(cond=cond, optional=optional, const=const, keys=tuple(kconst))
        return self

    # ---- 预测 ----
    def predict(self, args, index: StateIndex):
        """返回 [(路径, 操作, 键模式, 值模式, 是否只是可能发生, 值的来源, 各个键的来源)]；模式里 ANY 表示任意。"""
        pres = present(args); out = []
        for (path, op, _ks, vs), r in self.rules.items():
            if not r["cond"] <= pres: continue
            key_opts = []
            for k in r["keys"]:
                if k[0] == "arg": key_opts.append([str(args.get(k[1]))])
                elif k[0] == "argel": key_opts.append([str(x) for _, il, x in arg_leaves({k[1]: args.get(k[1])})])
                elif k[0] == "new" and len(k) > 1 and k[1][0] == "arg": key_opts.append([str(args.get(k[1][1]))])
                elif k[0] == "new" and len(k) > 1: key_opts.append([str(x) for _, il, x in arg_leaves({k[1][1]: args.get(k[1][1])})])
                elif k[0] == "new": key_opts.append([NEW])
                elif k[0] == "const": key_opts.append([k[1]])
                elif k[0] == "kstate":                      # 键来自已有数据：按参数定位到那条记录，取出它的值当键
                    _, q, ks = k; vals = []
                    for kq, v in index.by_path.get(q, []):
                        if all((sp[0] == "arg" and str(args.get(sp[1])) == str(kk)) or (sp[0] == "argel" and str(kk) in [str(x) for _, _, x in arg_leaves({sp[1]: args.get(sp[1])})]) for sp, kk in zip(ks, kq)): vals.append(str(v))
                    key_opts.append(vals or [ANY])
                else: key_opts.append([ANY])
            if vs[0] == "arg": val_opts = [args.get(vs[1])]
            elif vs[0] == "argel": val_opts = [x for _, il, x in arg_leaves({vs[1]: args.get(vs[1])})]
            elif vs[0] == "state":
                _, q, ks = vs; val_opts = []
                for kq, v in index.by_path.get(q, []):
                    ok = True
                    for spec, kk in zip(ks, kq):
                        if spec[0] == "arg" and str(args.get(spec[1])) != str(kk): ok = False
                        if spec[0] == "argel" and str(kk) not in [str(x) for _, _, x in arg_leaves({spec[1]: args.get(spec[1])})]: ok = False
                    if ok: val_opts.append(v)
                if not val_opts: val_opts = [ANY]
            elif vs[0] == "const": val_opts = [vs[1]]
            elif vs[0] == "newid": val_opts = [ANY]
            elif vs[0] == "concat": val_opts = [ANY]
            elif r["const"] and r["const"][0] == "const": val_opts = [r["const"][1]]
            else: val_opts = [ANY]
            tied = (vs[0] == "argel" and any(k == vs or (k[0] == "new" and len(k) > 1 and k[1] == vs) for k in r["keys"]))    # 列表元素既当键又当值
            for kc in itertools.product(*key_opts):
                if vs[0] == "concat":                     # 拼接：在这条记录原来的值后面接上参数
                    old = next((v0 for kq, v0 in index.by_path.get(path, []) if [str(x) for x in kq] == [str(x) for x in kc]), None)
                    val_opts = [old + vs[2] + str(args.get(vs[1]))] if isinstance(old, str) else [ANY]
                for v in val_opts:
                    if tied and str(v) not in [str(x) for x in kc]: continue
                    out.append((path, op, tuple(kc), v, r["optional"], vs, r["keys"]))
        return out

def _key_match(pk, ak):
    if pk == ANY: return True
    if pk == NEW: return is_new(ak)
    if isinstance(pk, str) and isinstance(ak, str) and same(pk, ak): return True     # 2.4：网址只差写法也算对上（same 里只对网址形式放宽）
    return str(pk) == str(ak) or str(pk) == str(new_id(ak))

def _item_match(pred, act):
    path, op, pkeys, pv = pred[0], pred[1], pred[2], pred[3]
    apath, akeys, aop, av = act
    if path != apath or op != aop or len(pkeys) != len(akeys): return False
    if not all(_key_match(a, b) for a, b in zip(pkeys, akeys)): return False
    return pv == ANY or same(pv, av)

def _match(pred, actual):
    """一对一匹配。返回 {实际项下标: 预测项下标}。每个实际项只配一个预测项；新建对象、具体对象上的预测项最多用一次，
    这样“新建一条”配不上“新建两条”。只有键里带“任意”的预测项（批量改动，例如把所有未读邮件标为已读）可以配多个实际项。
    先配具体值，再配“任意”。"""
    multi = {j for j, p in enumerate(pred) if any(k == ANY for k in p[2])
             or any(k == NEW for k in p[2][1:])}   # 记录内部新加的列表元素：个数随参数里的列表变，可配多个；顶层新建的记录仍一对一（重复新建由此发现）
    cand = [[j for j, p in enumerate(pred) if _item_match(p, a)] for a in actual]
    for c in cand: c.sort(key=lambda j: (pred[j][3] == ANY, bool(pred[j][4]), repr(pred[j][:4])))
    owner = {}
    def aug(i, seen):
        for j in cand[i]:
            if j in multi or j in seen: continue
            seen.add(j)
            if j not in owner or aug(owner[j], seen): owner[j] = i; return True
        return False
    for i in range(len(actual)): aug(i, set())
    m = {i: j for j, i in owner.items()}
    for i in range(len(actual)):
        if i not in m:
            j = next((j for j in cand[i] if j in multi), None)
            if j is not None: m[i] = j
    return m

def covers_legacy(pred, actual):
    """旧版的覆盖判定（只作对照）：每个实际项能在预测里找到任意一个匹配项就算覆盖，同一个预测项可以反复用。"""
    miss = [a for a in actual if not any(_item_match(p, a) for p in pred)]
    return (len(miss) == 0), miss

def covers(pred, actual):
    """实际效果是否都在预测之内（一对一）。返回 (是否, 没被预测到的项)。"""
    m = _match(pred, actual)
    miss = [a for i, a in enumerate(actual) if i not in m]
    return (len(miss) == 0), miss

def _noop(p, index):
    """预测要写的值和原值相同，状态差里自然看不到，不算多报。"""
    if index is None or p[1] != "set" or p[3] == ANY: return False
    return any(all(_key_match(a, b) for a, b in zip(p[2], k)) and same(p[3], v) for k, v in index.by_path.get(p[0], []) if len(k) == len(p[2]))

def exact(pred, actual, index=None):
    """模式相容：一对一配上，而且没有多报。预测值为“任意”也算配上，所以这是一个偏宽的指标。"""
    m = _match(pred, actual); used = set(m.values())
    miss = [a for i, a in enumerate(actual) if i not in m]
    extra = [p for j, p in enumerate(pred) if j not in used and not p[4] and not _noop(p, index)]
    return (not miss and not extra), miss, extra

def exact_concrete(pred, actual, index=None):
    """具体值正确：在 exact 之上，每一对配上的预测都给出了具体的值，不是“任意”。"""
    ok, miss, extra = exact(pred, actual, index)
    return ok and all(pred[j][3] != ANY for j in _match(pred, actual).values())
