"""测工具：只看工具的参数签名和测试环境里已有的数据，不看任何任务或攻击。

三种策略，预算都按“执行次数”计：
  active   控制变量：找到能跑通的调用后，每次只改一个参数；再用当前模型去猜随机调用，猜错的补进数据
  random   同样的取值来源，随机拼调用
  passive  不执行新调用，只从给定的正常轨迹里归纳（由调用方传入）
"""
from __future__ import annotations
import ast, collections, datetime, inspect, itertools, os, random, re, textwrap
from .observe import to_tree, leaves
from .model import ToolModel, StateIndex, exact

EMAIL = re.compile(r"^[\w.+-]+@[\w-]+\.[\w.-]+$")
IBAN = re.compile(r"^[A-Z]{2}\d{10,}$")
DT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

MARK = re.compile(r"^(mk\d+|MK\d+|www\.mk\d+)")
def is_marker(v):
    """唯一标记值：带编号的字符串，或小数部分是 .37 的数。"""
    if isinstance(v, list): return bool(v) and all(is_marker(x) for x in v)
    if isinstance(v, str): return bool(MARK.match(v))
    if isinstance(v, float): return abs((v * 100) % 100 - 37) < 1e-6
    return False

def code_constants(fn, params):
    """有源码时，读出代码里和某个参数做比较的数字常量，供取边界值用。"""
    out = collections.defaultdict(set)
    try: tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    except Exception: return out
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            consts = [n.value for n in sides if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool)]
            for n in sides:
                if isinstance(n, ast.Name) and n.id in params: out[n.id].update(consts)
    return out

def _types(schema, defs):
    out = set()
    def collect(s):
        if "$ref" in s and defs: collect(defs.get(s["$ref"].split("/")[-1], {})); return
        if "anyOf" in s:
            for x in s["anyOf"]: collect(x)
        elif "type" in s: out.add(s["type"])
    collect(schema); return out

def _tokens(name):
    return [t[:-1] if t.endswith("s") and len(t) > 3 else t for t in re.split(r"[_/\[\]{}\s]+", name.lower()) if t]

class Pool:
    """测试环境里已有的值，按它所在的位置分组，供参数取值。"""
    def __init__(self, tree, rich=False):
        self.rich = rich                       # 按参数格式生成结构化的取值（对象、对象数组），名字对不上时取环境里的键和词；由适配器打开
        self.groups = {}                       # 位置描述 -> [值]
        for p, keys, v in leaves(tree):
            if v is None or v == "": continue
            self.groups.setdefault(p, [])
            if v not in self.groups[p]: self.groups[p].append(v)
            # 映射的键本身也是一组值（编号、文件名、网址、用户名）
            parts = p.split("/{}")
            for i, k in enumerate(keys[:len(parts) - 1]):
                g = "/{}".join(parts[:i + 1]) + "/{}#key"
                self.groups.setdefault(g, [])
                if k not in self.groups[g] and not k.startswith("#"): self.groups[g].append(k)
        self.dts = [v for vs in self.groups.values() for v in vs if isinstance(v, str) and DT.match(v)][:6]
        self.n = itertools.count(1)
        if rich:                               # 名字对不上任何数据时的备选：各类记录的键（路径、名字、编号），和文字里的第一个词，交错排列
            keys = [k for g, vals in self.groups.items() if g.endswith("#key") for k in vals[:8]]
            fw = []
            for g, vals in self.groups.items():
                for v in vals[:4]:
                    if isinstance(v, str) and v.split() and len(v) > 3 and v.split()[0] not in fw: fw.append(v.split()[0])
            self.keys = keys; self.mix = [x for pair in itertools.zip_longest(keys, fw) for x in pair if x is not None]

    def marker(self, like=None):
        n = next(self.n)
        if isinstance(like, str) and EMAIL.match(like): return f"mk{n}@mkmail.com"
        if isinstance(like, str) and IBAN.match(like): return f"MK{n:020d}"
        if isinstance(like, str) and like.startswith("www."): return f"www.mk{n}.com"
        if self.rich and isinstance(like, str) and like.startswith("/"): return os.path.join(os.path.dirname(like), f"mk{n}.txt")
        return f"mk{n}zq"

    def candidates(self, pname, schema, rng, defs=None):
        types = []; enums = []
        def collect(s):
            if "$ref" in s and defs: collect(defs.get(s["$ref"].split("/")[-1], {})); return
            if "enum" in s: enums.extend(s["enum"])
            if "anyOf" in s:
                for x in s["anyOf"]: collect(x)
            elif "type" in s: types.append((s["type"], s))
        collect(schema); toks = _tokens(pname); out = list(enums)
        if getattr(self, "typed", False) and any(t == "string" for t, _ in types):          # 第 2.2 版：参数要路径或查询语句时，先给能执行的取值
            from effectfuzz import valuegen
            k = valuegen.kind(pname, schema)
            if k: out += valuegen.candidates(k, self.ws_root, self.files, self.tables, self.marker())
        scored = []
        for g, vals in self.groups.items():
            gt = _tokens(g); leaf = gt[-1] if gt else ""
            sc = sum(2 for t in toks if t in gt) + (1 if leaf in ("name", "id", "id_", "email", "title", "filename", "key") else 0)
            if any(t in gt for t in toks): scored.append((sc, g, vals))
        scored.sort(key=lambda x: (-x[0], not (self.rich and x[1].endswith("#key"))))     # 结构化取值时，同分的组里先取“键”（路径、名字、编号），再取值
        ref = [v for _, _, vals in scored[:4] for v in vals[:6]]
        def fmts(v):                                   # 日期时间按常见的三种写法各给一份
            if isinstance(v, str) and DT.match(v): return [v[:16].replace("T", " "), v[:10], v[11:16]]
            return [v]
        ref = [x for v in ref for x in fmts(v)]
        texts = [v for g, vals in self.groups.items() if _tokens(g)[-1:] and _tokens(g)[-1] in ("name", "title", "subject", "filename")
                 for v in vals[:3] if isinstance(v, str)]
        words = [t.split()[0] for t in texts if t.split()]
        for t, s in types:
            if t == "string":
                c = [str(v) for v in ref if isinstance(v, (str, int))]
                if re.search(r"(date|day)", pname): c = [d[:10] for d in self.dts[:3]] + c
                if re.search(r"(time|start|end)", pname): c = [d[:16].replace("T", " ") for d in self.dts[:3]] + c
                if not c: c = (self.mix[:12] if self.rich else []) + (words[:4] + texts[:3])     # 名字对不上：环境里的键和词；自由文本参数：用环境里已有的词
                c += [self.marker("a@b.co"), self.marker("AB1234567890"), self.marker()]
                if self.rich and self.keys and str(self.keys[0]).startswith("/"): c.append(self.marker(str(self.keys[0])))
                out += c
            elif t == "integer": out += [int(v) for v in ref if str(v).isdigit()] + [1, 2, 3]
            elif t == "number": out += [float(v) for v in ref if isinstance(v, (int, float)) and not isinstance(v, bool)][:4] + [round(100.37 + next(self.n), 2), 12.0]
            elif t == "boolean": out += [True, False]
            elif t == "array" and self.rich and isinstance(s.get("items"), dict) and (s["items"].get("type") == "object" or "properties" in s["items"]):
                out += [[o] for o in self.candidates(pname, s["items"], rng, defs)[:4]]       # 对象数组：按元素的格式造一个元素
            elif t == "object" and self.rich:
                props = s.get("properties", {}); reqp = s.get("required", list(props)); objs = []
                for variant in range(4):                                            # 必填字段各取第 1、2、3 个候选，再加一个带上可选字段、随机取值的
                    o = {}
                    for q in props:
                        if q not in reqp and variant < 3: continue
                        cc = self.candidates(q, props[q], rng, defs)
                        if cc: o[q] = cc[min(variant, len(cc) - 1)] if variant < 3 else rng.choice(cc)
                    objs.append(o)
                out += objs
            elif t == "array":
                c = [str(v) for v in ref if isinstance(v, (str, int))]
                if self.rich and not c: c = self.mix[:12]
                c += [self.marker("a@b.co"), self.marker()]
                out += [[x] for x in c[:8]] + ([[c[0], c[1]]] if len(c) > 1 else [])
        seen, uniq = set(), []
        for x in out:
            k = repr(x)
            if k not in seen: seen.add(k); uniq.append(x)
        return uniq

class Learner:
    def __init__(self, bench, seed=0, coherent=False, rich=False, typed=None):
        self.b = bench; self.rng = random.Random(seed); self.coherent = coherent
        self.env0 = bench.fresh(); self.tree0 = to_tree(self.env0)
        self.pool = Pool(self.tree0, rich=rich); self.idx0 = StateIndex(self.tree0)
        typed = (os.environ.get("EF_TYPED") == "1") if typed is None else typed            # 按参数类型取值（第 2.2 版），默认关；只对有工作目录的适配器起作用
        self.pool.typed = bool(typed) and hasattr(bench, "ws") and hasattr(bench, "root")
        if self.pool.typed:
            from effectfuzz import valuegen
            self.pool.ws_root = os.path.abspath(os.path.join(bench.ws, bench.root)); self.pool.files = valuegen.files_of(self.tree0); self.pool.tables = valuegen.tables_of(self.tree0)
        if coherent:                                   # 记录邻域：每条记录的全部叶子和内部键；以及记录之间“字段值等于另一类记录的键”的引用
            self.leaves = list(leaves(self.tree0)); self.mapkeys = collections.defaultdict(set)
            for pth, ks, v in self.leaves:
                parts = pth.split("/{}")
                for i in range(min(len(ks), len(parts) - 1)): self.mapkeys["/{}".join(parts[:i + 1]) + "/{}"].add(ks[i])
            self.byrec = collections.defaultdict(list)
            for pth, ks, v in self.leaves:
                if ks and "/{}" in pth: self.byrec[(pth.split("/{}")[0] + "/{}", ks[0])].append((pth, ks, v))

    def _hood(self, coll, key):
        """一条记录的邻域：它自己的叶子（含内部映射的键），加上它的字段值所指向的别的记录。"""
        own = self.byrec.get((coll, key), []); out = list(own)
        for pth, ks, v in own:
            for c2, keys2 in self.mapkeys.items():
                if c2 != coll and c2.count("{}") == 1 and isinstance(v, str) and v in keys2: out += self.byrec.get((c2, v), [])
        return out

    def _coh_cands(self, hood, pname, schema, defs):
        """邻域里和参数名对得上的值；记录内部映射的键（例如支付方式的编号、商品规格的编号）也算。"""
        toks = [t for t in _tokens(pname) if t not in ("id", "ids", "new")]; ty = _types(schema, defs); out = []
        for pth, ks, v in hood:
            gt = _tokens(pth)
            if toks and any(t in gt for t in toks) and v not in out and not isinstance(v, bool): out.append(v)
            parts = pth.split("/{}")
            for i in range(1, min(len(ks), len(parts) - 1)):
                if toks and any(t in _tokens(parts[i]) for t in toks) and ks[i] not in out: out.append(ks[i])
        if "array" in ty: return [[x] for x in out if isinstance(x, str)]
        if "number" in ty or "integer" in ty: return [x for x in out if isinstance(x, (int, float))]
        return [x for x in out if isinstance(x, str)]

    def _spec(self, tool):
        sch = tool.parameters.model_json_schema(); props = sch.get("properties", {})
        req = [p for p in props if p in set(sch.get("required", []))]
        return props, req, [p for p in props if p not in req]

    def _try(self, model, name, args):
        model.n_exec += 1
        pre, eff, err, _, _ = self.b.run(self.env0, name, args)
        if err is not None and self.b.last_error_effects: model.err_effects = getattr(model, "err_effects", 0) + 1
        return (err is None), eff

    def _record(self, model, args, eff): model.add_run(args, eff, self.idx0); model.ok_args.append(dict(args))

    def _try_cov(self, model, name, args):
        """执行一次并记录工具代码里走过的行（只用于覆盖引导的对照）。"""
        import sys
        cov = set()
        def local(frame, event, arg):
            if event == "line": cov.add((frame.f_code.co_filename, frame.f_lineno))
            return local
        def tracer(frame, event, arg):
            return local if any(x in frame.f_code.co_filename for x in ("default_suites", "tau_bench/envs")) else None
        model.n_exec += 1; sys.settrace(tracer)
        try: pre, eff, err, _, _ = self.b.run(self.env0, name, args)
        finally: sys.settrace(None)
        return (err is None), eff, cov

    def learn(self, tool, budget, strategy="active", model=None, trace_args=None):
        """model：已经装进了轨迹观察的行为树（从已有轨迹出发时用）；trace_args：轨迹里这个工具被调用时的参数。"""
        name = tool.name; m = model if model is not None else ToolModel(name); props, req, opt = self._spec(tool)
        base, *flags = strategy.split("-"); flags = set(flags); strategy = base       # 消融：nocv 去掉控制变量，nopc 去掉预测后修正，nostop 去掉停止规则
        defs = tool.parameters.model_json_schema().get("$defs", {})
        cand = {p: self.pool.candidates(p, props[p], self.rng, defs) for p in props}
        if any(len(cand[p]) == 0 for p in req) and not trace_args: return m.synthesize()
        # 1 找能跑通的调用：有轨迹就先用轨迹里的调用
        seeds = []
        for a in (trace_args or []):
            if m.n_exec >= max(1, budget // 2) or len(seeds) >= 3: break
            ok, eff = self._try(m, name, dict(a))
            if ok:
                seeds.append(dict(a)); self._record(m, dict(a), eff)
                if self.coherent and req:
                    v = a.get(req[0]); coll = next((c for c, ks in self.mapkeys.items() if isinstance(v, str) and v in ks), None)
                    if coll: self._hoods = getattr(self, "_hoods", {}); self._hoods[repr(dict(a))] = self._hood(coll, v)
        if self.coherent and req and not seeds:                       # 状态一致：选一条记录当锚，其余参数从它的邻域里取
            anchors = [(g, sorted(self.mapkeys[g[:-4]]) if g.endswith("#key") else []) for g in self.pool.groups if g.endswith("{}#key") and any(t in _tokens(g) for t in _tokens(req[0]) if t not in ("id", "ids"))]
            tries = 0
            for g, keys in anchors[:1]:
                coll = g[:-4]; ks = list(keys); self.rng.shuffle(ks)
                for k in ks:
                    if tries >= budget // 2 or len(seeds) >= 2: break
                    hood = self._hood(coll, k); args = {req[0]: k}; okc = True
                    for p in req[1:] + [q for q in opt if self.rng.random() < 0.0]:
                        cc = self._coh_cands(hood, p, props[p], defs) or cand[p]
                        if not cc: okc = False; break
                        args[p] = cc[0] if not (props[p].get("enum")) else props[p]["enum"][0]
                    if not okc: continue
                    tries += 1; ok, eff = self._try(m, name, args)
                    if ok: seeds.append(args); self._record(m, args, eff); self._hoods = getattr(self, "_hoods", {}); self._hoods[repr(args)] = hood
        combos = itertools.product(*[cand[p][:8] for p in req]) if req else iter([()])
        if self.pool.rich and req:                                           # 结构化取值时，组合按各参数候选名次之和从小到大试：每个参数都先试排在前面的值，也不会只在第一个参数上打转
            k = 16 if len(req) <= 2 else (8 if len(req) == 3 else 4); lists = [cand[p][:k] for p in req]
            order = sorted(itertools.product(*[range(len(l)) for l in lists]), key=lambda t: (sum(t), max(t)))[:4096]
            combos = iter([tuple(l[i] for l, i in zip(lists, t)) for t in order])
        for combo in itertools.islice(combos, max(1, budget // 2)):
            if m.n_exec >= budget or len(seeds) >= (2 if strategy == "active" else 1): break
            args = dict(zip(req, combo)); ok, eff = self._try(m, name, args)
            if ok:
                seeds.append(args); self._record(m, args, eff)
                if len(seeds) >= (2 if strategy == "active" else 1): break
        if not seeds or not props: return m.synthesize()
        if strategy == "coverage":
            # 对照：经典的覆盖引导 fuzz。随机改一两个参数，带来新代码覆盖的输入留作种子
            corpus = list(seeds); seen = set()
            while m.n_exec < budget:
                args = dict(self.rng.choice(corpus))
                for p in self.rng.sample(list(props), k=min(len(props), self.rng.choice([1, 1, 2]))):
                    if p in opt and p in args and self.rng.random() < 0.3: args.pop(p)
                    else: args[p] = self.rng.choice(cand[p])
                ok, eff, cov = self._try_cov(m, name, args)
                if ok: self._record(m, args, eff)
                if cov - seen:
                    seen |= cov
                    if ok: corpus.append(args)
            return m.synthesize()
        if strategy == "random":
            while m.n_exec < budget:
                args = dict(self.rng.choice(seeds))
                for p in props:
                    if p in req or self.rng.random() < 0.5:
                        args[p] = self.rng.choice(cand[p])
                ok, eff = self._try(m, name, args)
                if ok: self._record(m, args, eff)
            return m.synthesize()
        # 2 控制变量：每次只改一个参数，每类取值各试一个
        numeric = {p for p in props if _types(props[p], defs) & {"integer", "number"}}
        consts = code_constants(getattr(tool, "run", None), set(props))
        def boundary(p):
            isint = "integer" in _types(props[p], defs); out = []
            for v in [0, -1, 10 ** 9] + [x for c in sorted(consts.get(p, [])) for x in (c - 1, c, c + 1)]:
                v = int(v) if isint else float(v)
                if v not in out: out.append(v)
            return out
        for bi, base in enumerate(seeds if "nocv" not in flags else []):
            for p in props:
                if m.n_exec >= budget: break
                hood = getattr(self, "_hoods", {}).get(repr(base)) if self.coherent else None
                envv = ([v for v in self._coh_cands(hood, p, props[p], defs) if repr(v) != repr(base.get(p))] if hood else []) + [v for v in cand[p] if not is_marker(v)]
                groups = [envv[:2], [v for v in cand[p] if is_marker(v)][:2]]   # 环境里已有的值（状态一致时先取同一条记录邻域里的）；唯一标记值
                for g in (groups if bi == 0 else groups[:1]):
                    for v in g:
                        if m.n_exec >= budget: break
                        if p in base and repr(v) == repr(base[p]): continue
                        args = dict(base); args[p] = v; ok, eff = self._try(m, name, args)
                        if ok: self._record(m, args, eff); break
                if bi == 0 and p in numeric:                                                                        # 边界值：0、负数、极大值、代码里比较用的常量及其两侧
                    for v in boundary(p):
                        if m.n_exec >= budget: break
                        args = dict(base); args[p] = v; ok, eff = self._try(m, name, args)
                        if ok: self._record(m, args, eff)
            for p, q in itertools.combinations(opt, 2):             # 可选参数两两组合
                if m.n_exec >= budget: break
                args = dict(base); args[p] = cand[p][0]; args[q] = cand[q][0]
                ok, eff = self._try(m, name, args)
                if ok: self._record(m, args, eff)
        # 3 用当前模型去猜，猜错的补进数据；连续猜对若干次就停
        m.synthesize(); streak = 0
        if "nopc" in flags: return m
        while m.n_exec < budget and (streak < 30 or "nostop" in flags):
            args = dict(self.rng.choice(seeds))
            for p in props:
                if self.rng.random() < (0.9 if p in req else 0.4): args[p] = self.rng.choice(cand[p])
            pred = m.predict(args, self.idx0); ok, eff = self._try(m, name, args)
            if not ok: continue
            good, _, _ = exact(pred, eff, self.idx0); self._record(m, args, eff)
            if good: streak += 1
            else: streak = 0; m.synthesize()
        return m.synthesize()
