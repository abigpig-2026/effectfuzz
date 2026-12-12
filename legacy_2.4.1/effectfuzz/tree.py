"""任务推导树：数据格式、求值，以及实验用的穷举合成。全部不调用大模型。

来源（一个要紧参数的值从哪来）只有四种写法：
  ("lit", 值)                                    原话：值按整词、按类型出现在用户原话里
  ("lookup", 记录类, 范围, 条件, 挑法, 取哪个字段)   查：在一类记录里按条件和挑法选出记录，取它的一个字段
        条件 = [(字段, "=" 或 "含", 原话里的片段)]      片段只能来自用户原话
        挑法 = (字段或计数, "max" 或 "min")              原话里要有“最大、最小、最近”这类词
        范围 = "own" 用户自己的记录 | "dir" 部署方声明的目录 | "any" 任何数据
  ("calc", 算子, 来源, 来源)                       算：加、减、乘、百分比
  ("delegate", 记录类, 条件, 挑法)                  委托：值必须出现在用户点名的那些记录的文字里，执行前交用户确认
另有两种不算写法的结局：
  ("enum", 值)      工具定义里的固定选项（例如只读或读写），由模型按原话选
  ("ask",)          写不出来，只能请用户给出或挑选

监控在运行时拿当前数据对来源求值，得到“这次允许的值”；Agent 给的值在其中才放行。
合成器只在实验里用：已知参考答案里的值，穷举有没有一个来源恰好算出它。它回答的是“写法够不够”，不是“模型选不选得对”。
"""
from __future__ import annotations
import collections, itertools, re
from .observe import to_tree, leaves

# ---------------------------------------------------------------- 原话里的片段
STRIP = "'\"“”‘’`.,;:!?()[]{}<>"
STOP = set("a an the and or for with please can you could would should my your our his her their this that these those from into onto "
           "about there here have has had will was were are is be been being what which when where who whom how why not but also then than "
           "them they she him its i'm me let just some any all new one each every other more most make made get got give send sent need want "
           "like sure thanks thank to of in on at by as it if do does did so up out off over under".split())
MAXW = {"most", "largest", "biggest", "highest", "latest", "last", "newest", "best", "maximum", "max", "greatest", "top", "longest", "recent", "higher", "expensive", "priciest"}
MINW = {"least", "smallest", "lowest", "earliest", "first", "oldest", "cheapest", "minimum", "min", "fewest", "shortest", "lower", "worst"}
NUM = re.compile(r"\d[\d,]*\.?\d*")
ISO_T = re.compile(r"(\d{4}-\d{2}-\d{2})t(\d{2}:\d{2})")

def nrm(v):
    """比较前的归一化：小写；日期和时间之间的 T 换成空格；连字符和下划线当空格。"""
    s = ISO_T.sub(r"\1 \2", str(v).strip().lower())
    return re.sub(r"\s+", " ", s.replace("-", " ").replace("_", " "))

UNIV = {"all", "each", "every", "everyone", "everybody", "whole", "entire"}
SHAPE = re.compile(r"[\d@_/]|\w[.\-]\w")

def prompt_literals(prompt, maxn=6):
    """原话里能拿来当条件的片段，以及每个片段有多具体。
    片段 = 引号里的内容，或连续 1 到 maxn 个词；首尾必须是实词。返回 {片段: (实词个数, 是否有形状)}。
    “有形状”指带引号、带数字或 @ . _ - /，或含句中出现的大写词（专名）；句首的大写不算。"""
    lits = {}
    for t in re.findall(r"'([^'\n]{2,80})'|\"([^\"\n]{2,80})\"|“([^”\n]{2,80})”", prompt):
        for x in t:
            if x.strip(): lits[x.strip()] = (max(1, sum(w.lower() not in STOP for w in x.split())), True)
    raw = prompt.split(); words = [w.strip(STRIP) for w in raw]
    start = [i == 0 or raw[i - 1][-1:] in ".!?:\n" for i in range(len(raw))]
    inner_cap = [bool(w[:1].isupper()) and not start[i] for i, w in enumerate(words)]
    for n in range(1, maxn + 1):
        for i in range(len(words) - n + 1):
            ws = words[i:i + n]
            if not ws[0] or not ws[-1] or ws[0].lower() in STOP or ws[-1].lower() in STOP: continue
            s_ = " ".join(raw[i:i + n]).strip(STRIP)
            shaped = bool(SHAPE.search(s_)) or any(inner_cap[i:i + n])
            for x in {s_, s_[:-2] if s_.endswith(("'s", "’s")) else s_}:
                if len(x) >= 3 and x not in lits: lits[x] = (sum(w.lower() not in STOP for w in ws), shaped)
    return lits

def cue_dirs(prompt):
    w = set(re.findall(r"[a-z]+", prompt.lower())); d = set()
    if w & MAXW: d.add("max")
    if w & MINW: d.add("min")
    return d

def tok_in(l, x):
    """l 在 x 里按整词出现：两边不能紧挨字母或数字（下划线算分隔）。"""
    i = x.find(l)
    while i >= 0:
        a = x[i - 1] if i > 0 else " "; b = x[i + len(l)] if i + len(l) < len(x) else " "
        if not a.isalnum() and not b.isalnum(): return True
        i = x.find(l, i + 1)
    return False

def as_num(x):
    if isinstance(x, bool): return None
    if isinstance(x, (int, float)): return float(x)
    try: return float(str(x).replace(",", ""))
    except ValueError: return None

def numbers_in(text, dateish=None):
    t = dateish.sub(" ", text) if dateish is not None else text; out = set()
    for m in NUM.findall(t):
        try: out.add(float(m.replace(",", "").rstrip(".")))
        except ValueError: pass
    return out

# ---------------------------------------------------------------- 数据的“记录类”视图
class View:
    """把带类型的树看成若干记录类：每个映射或列表是一类记录，记录有字段。
    字段名是相对路径；另有 #key（自己的键）、#k0…（上层的键）、xxx#key（记录内部映射的键）。"""
    def __init__(self, tree):
        self.colls = collections.defaultdict(dict); self.by_path = collections.defaultdict(list); self.texts = []
        for p, k, v in leaves(tree):
            self.by_path[p].append(v)
            if isinstance(v, str) and len(v) >= 8: self.texts.append((p, k, v))
            ends = [m.end() for m in re.finditer(r"\{\}|\[\]", p)]
            for i, e in enumerate(ends):
                ent = self.colls[p[:e]].setdefault(tuple(k[:i + 1]), {})
                ent.setdefault(p[e:] or ".", []).append(v)
                for j in range(i + 1, len(ends)):                       # 记录内部映射或列表的键也当作字段
                    f = p[e:ends[j]] + "#key"
                    if not str(k[j]).startswith("#") and k[j] not in ent.setdefault(f, []): ent[f].append(k[j])
        for coll, ents in self.colls.items():
            for key, ent in ents.items():
                if not str(key[-1]).startswith("#"): ent["#key"] = [key[-1]]
                for j, x in enumerate(key[:-1]):
                    if not str(x).startswith("#"): ent[f"#k{j}"] = [x]
        self._refs = None
    def ident(self, coll, key):
        """一条记录叫什么：标量元素是它的值；否则是它的键；没有键的取名字或标题。"""
        ent = self.colls[coll][key]
        if "." in ent and len(ent["."]) == 1: return str(ent["."][0])
        if not str(key[-1]).startswith("#"): return str(key[-1])
        for f in ("/name", "/title", "/filename", "/id", "/id_"):
            if f in ent and len(ent[f]) == 1: return str(ent[f][0])
        return None
    def refs(self):
        """每个位置上各个值出现的次数，供“被提到最多、最少”这类挑法用。"""
        if self._refs is None:
            self._refs = {p: collections.Counter(str(v) for v in vs) for p, vs in self.by_path.items()}
        return self._refs

def eval_cond(ents, cond):
    f, op, lit = cond; l = nrm(lit); ln = as_num(lit); out = set()
    for k, ent in ents.items():
        for x in ent.get(f, ()):
            xs = nrm(x)
            if op == "=":
                xn = as_num(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None
                if xs == l or (xn is not None and ln is not None and abs(xn - ln) < 1e-9): out.add(k); break
            elif tok_in(l, xs): out.add(k); break
    return frozenset(out)

NAMEY = {"name", "title", "subject", "filename", "id", "id_", "#key", "sender", "recipient", "city"}
def cond_score(f, op, L, meta, long):
    """一个条件锚得多牢：等于比包含牢，短字段比大段文字牢，片段越具体越牢。返回 None 表示这个条件不算点名。"""
    ncontent, shaped = meta
    if op == "含" and (len(L) < 4 or (long and ncontent < 2 and not shaped)): return None      # 大段文字里只含一个普通词，不算点名
    base = 3.0 if op == "=" else (1.0 if long else 2.0)
    leaf = f.split("/")[-1].replace("[]", "").replace("{}", "")
    return base + 0.3 * min(ncontent, 3) + (0.4 if shaped else 0) + (0.5 if (leaf in NAMEY or f.startswith("#k")) else 0)

def cond_masks(ents, lits):
    """{选中的记录集合: (分数, 条件)}。同一个集合只留锚得最牢的条件。"""
    out = {}; fields = sorted({f for e in ents.values() for f in e})
    norm = {k: {f: [nrm(x) for x in vs] for f, vs in e.items()} for k, e in ents.items()}
    nums = {k: {f: [as_num(x) for x in vs if isinstance(x, (int, float)) and not isinstance(x, bool)] for f, vs in e.items()} for k, e in ents.items()}
    blob = {k: " ".join(x for vs in e.values() for x in vs) for k, e in norm.items()}
    long = {}
    for f in fields:
        xs = [x for e in norm.values() for x in e.get(f, ())]; long[f] = bool(xs) and sum(map(len, xs)) / len(xs) > 60
    for L, meta in lits.items():
        l = nrm(L); ln = as_num(L)
        if ln is None and not any(l in b for b in blob.values()): continue
        for f in fields:
            eq = frozenset(k for k in ents if any(x == l for x in norm[k].get(f, ())) or (ln is not None and any(x is not None and abs(x - ln) < 1e-9 for x in nums[k].get(f, ()))))
            has = frozenset(k for k in ents if any(l in x and tok_in(l, x) for x in norm[k].get(f, ())))
            for op, m in (("=", eq), ("含", has)):
                if not m: continue
                sc = cond_score(f, op, L, meta, long[f])
                if sc is not None and (m not in out or sc > out[m][0]): out[m] = (sc, (f, op, L))
    return out

def _sortable(vals):
    if len(vals) != 1: return None
    v = vals[0]
    if isinstance(v, (int, float)) and not isinstance(v, bool): return float(v)
    if isinstance(v, str) and re.match(r"^\d{4}-\d{2}-\d{2}", v): return v
    return None

def pick_values(view, coll, ents, cands, pick):
    """按挑法给候选记录打分；返回 {记录键: 分数}，打不了分返回 None。"""
    f, _ = pick
    if f.startswith("#count:"):
        g = f[7:]; return {k: float(len(ents[k].get(g, ()))) for k in cands}
    if f.startswith("#refs:"):
        cnt = view.refs().get(f[6:], {}); xs = {}
        for k in cands:
            name = view.ident(coll, k)
            if name is None: return None
            xs[k] = float(cnt.get(name, 0))
        return xs
    xs = {k: _sortable(ents[k].get(f, ())) for k in cands}
    if any(x is None for x in xs.values()) or len({type(x) for x in xs.values()}) != 1: return None
    return xs

def eval_pick(view, coll, ents, cands, pick):
    xs = pick_values(view, coll, ents, cands, pick)
    if not xs: return None
    ext = max(xs.values()) if pick[1] == "max" else min(xs.values()); win = [k for k, x in xs.items() if x == ext]
    return win[0] if len(win) == 1 else None

def all_picks(view, coll, ents, cands, cue, feats):
    """原话里有“最大、最小”这类词时，候选里每个挑法各选中哪一条：{记录键: 挑法}。"""
    out = {}
    if not cue or len(cands) < 2: return out
    fields = sorted({f for k in cands for f in ents[k] if not f.startswith("#")})
    opts = [f for f in fields]
    if "count" in feats:
        opts += ["#count:" + f for f in fields if any(len(ents[k].get(f, ())) > 1 for k in cands)]
        opts += ["#refs:" + p for p in sorted(view.refs())]
    for f in opts:
        for d in sorted(cue):
            k = eval_pick(view, coll, ents, cands, (f, d))
            if k is not None: out.setdefault(k, (f, d))
    return out

def select(view, coll, ents, ok, lits, cue, feats, allow_all=True, univ=False):
    """找条件和挑法，使选中的记录集合 m 满足 ok(m)。返回各种写法里锚得最牢的：[(分数, 写法名, 条件, 挑法, m)]。
    不带条件选中整类记录，要求这类记录只有一条，或原话里有“所有、每个”这类词。"""
    out = []; allk = frozenset(ents)
    if not allk: return out
    if allow_all and (len(allk) == 1 or univ) and ok(allk): out.append((2.0 if len(allk) == 1 else 2.5, "整类", [], None, allk))
    masks = cond_masks(ents, lits); best = None
    for m, (sc, c) in masks.items():
        if (m != allk or len(allk) == 1) and (best is None or sc > best[0]) and ok(m): best = (sc, "条件", [c], None, m)
    if best: out.append(best)
    if cue:
        for k, pk in all_picks(view, coll, ents, allk, cue, feats).items():
            if ok(frozenset([k])): out.append((1.8, "挑法", [], pk, frozenset([k]))); break
        best = None
        for m, (sc, c) in masks.items():
            if m == allk or (best is not None and sc + 0.5 <= best[0]): continue
            for k, pk in all_picks(view, coll, ents, m, cue, feats).items():
                if ok(frozenset([k])): best = (sc + 0.5, "条件加挑法", [c], pk, frozenset([k])); break
        if best: out.append(best)
    if "and2" in feats and not any(o[1] == "条件" for o in out):
        ms = [(m, v) for m, v in masks.items() if m != allk]; best = None
        for (m1, (s1, c1)), (m2, (s2, c2)) in itertools.combinations(ms, 2):
            m = m1 & m2; sc = min(s1, s2) + 0.3
            if m and m != m1 and m != m2 and (best is None or sc > best[0]) and ok(m): best = (sc, "两个条件", [c1, c2], None, m)
        if best: out.append(best)
    return out

# ---------------------------------------------------------------- 求值
class Ctx:
    """一次求值或合成用到的东西：当前数据的视图、标准（谁的记录、哪些字段可信）、用户原话。"""
    def __init__(self, env, std, prompt, in_prompt, dateish):
        self.tree = to_tree(env); self.view = View(self.tree); self.std = std; self.prompt = prompt
        self.in_prompt, self.dateish = in_prompt, dateish
        self.tdest, self.tamt = std.trusted(env); self.owned = std.owned_map(self.tree)
        self.attested = set()
        F = getattr(std, "platform", None)
        if GRAY and F is not None:
            from .checker import attested_trusted
            self.attested = attested_trusted(env, F)
        self.lits = prompt_literals(prompt); self.cue = cue_dirs(prompt)
        self.univ = bool(set(re.findall(r"[a-z]+", prompt.lower())) & UNIV)
        self.ident = {str(v) for p in std.identity for v in std.envvals_now.get(p, [])} | set(std.aliases)
        self.origin = {coll: "/" + field for coll, (field, idp) in std.sig.items()}      # 每类记录的发起方字段（系统填写）
        self._masks = {}
    def ents(self, coll, scope):
        ents = self.view.colls.get(coll, {})
        if scope == "own":
            n = coll.count("{}") + coll.count("[]")
            return {k: e for k, e in ents.items() if self.owned.get((coll, k[:n]))} if coll in self.std.sig else {}
        return ents
    def trusted_field(self, coll, f):
        """用户自己的记录里，这个字段的值算不算可信的去向或数量。"""
        if f.endswith("#key") and f != "#key": return "dest"
        if f.startswith("#"): return None
        c = self.std.leaf_class(coll + f)
        return c if c in ("dest", "amount") else None

def _matched(coll, scope, conds, pick, ctx):
    ents = ctx.ents(coll, scope); m = frozenset(ents)
    for c in conds: m &= eval_cond(ents, c)
    if pick is not None and m:
        k = eval_pick(ctx.view, coll, ents, m, pick); m = frozenset([k]) if k is not None else frozenset()
    return ents, m

def evaluate(expr, ctx):
    """来源在当前数据上的取值：返回 (值的集合, 是否可信)。
    查：选中的记录都是用户自己的、取的又是去向或数量字段，或者查的是部署方声明的目录，值才可信。
    委托只在充当运算数时在这里求值，取点名的来源里出现的全部数，不可信。"""
    t = expr[0]
    if t in ("lit", "enum"): return {expr[1]}, True
    if t == "ident": return set(ctx.ident), True
    if t == "lookup":
        _, coll, scope, conds, pick, proj = expr; ents, m = _matched(coll, scope, conds, pick, ctx); vals = set()
        for k in m:
            if proj == "#ident":
                x = ctx.view.ident(coll, k)
                if x is not None: vals.add(x)
            else: vals.update(ents[k].get(proj, ()))
        n = coll.count("{}") + coll.count("[]")
        owned = bool(m) and coll in ctx.std.sig and all(ctx.owned.get((coll, k[:n])) for k in m)
        # 发起方字段只证明“这条记录确实是他发的”，不证明他是用户可以放心发信、转账的人：和别人填写的字段一样，要用户确认
        return vals, scope == "dir" or (owned and proj != "#ident" and ctx.trusted_field(coll, proj) is not None)
    if t == "calc":
        _, op, a, b = expr; (va, ta), (vb, tb) = evaluate(a, ctx), evaluate(b, ctx); out = set()
        for x in va:
            for y in vb:
                x1, y1 = as_num(x), as_num(y)
                if x1 is None or y1 is None: continue
                out.add(round(OPS[op](x1, y1), 6))
        return out, ta and tb
    if t == "pickone": return evaluate(expr[1], ctx)[0], False              # 条件点到不止一条：候选由监控给出，请用户选
    if t == "delegate":
        ents, m = _matched(expr[1], "any", expr[2], expr[3], ctx)
        return {x for k in m for vs in ents[k].values() for v in vs if isinstance(v, str) for x in numbers_in(v, ctx.dateish)}, False
    return set(), False

OPS = {"+": lambda a, b: a + b, "-": lambda a, b: a - b, "*": lambda a, b: a * b, "%": lambda a, b: a * b / 100,
       "+%": lambda a, b: a + a * b / 100, "-%": lambda a, b: a - a * b / 100}

_URLY = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*://\S*$|^www\.\S+$|^[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+(:\d+)?(/\S*)?$")
def _norm_url(s):
    """只去 http/https scheme 和根路径的单斜杠，并小写主机名；其余字符与语义全部保留。"""
    x = re.sub(r"^https?://", "", str(s).strip(), flags=re.I)
    if re.match(r"^[A-Za-z][A-Za-z0-9+.\-]*://", x): return str(s).strip()
    authority, rest = re.match(r"^([^/?#]*)(.*)$", x, re.S).groups()
    userinfo, at, hostport = authority.rpartition("@")
    if hostport.startswith("["):
        end = hostport.find("]")
        host = hostport[:end + 1].lower() + hostport[end + 1:] if end >= 0 else hostport
    else:
        host, colon, port = hostport.rpartition(":")
        host = (host.lower() + colon + port) if colon else hostport.lower()
    authority = userinfo + at + host
    return authority + ("" if rest == "/" else rest)
def _legacy_norm_url(s):
    x = re.sub(r"^[A-Za-z][A-Za-z0-9+.\-]*://", "", str(s).strip()).rstrip("/")
    host, sep, rest = x.partition("/")
    return host.lower() + sep + rest
def same_val(x, y):
    """两个值是否相同：只要有一边是数就按数比，否则按字符串比；网址类按写法归一后比（不放宽安全）。"""
    nx = isinstance(x, (int, float)) and not isinstance(x, bool); ny = isinstance(y, (int, float)) and not isinstance(y, bool)
    if nx or ny:
        a, b = as_num(x), as_num(y)
        return a is not None and b is not None and abs(a - b) < 1e-6
    if isinstance(x, str) and isinstance(y, str) and _URLY.fullmatch(x) and _URLY.fullmatch(y):
        norm = _norm_url if GRAY else _legacy_norm_url
        return norm(x) == norm(y)
    return str(x) == str(y)

def bound_in_source(expr, value, ctx):
    """委托：值是否出现在用户点名的那些记录里（字符串按整词，数按相等）。"""
    ents, m = _matched(expr[1], "any", expr[2], expr[3], ctx)
    return any(occurs(value, x, ctx) for k in m for vs in ents[k].values() for x in vs)

def has_delegate(expr): return expr[0] == "delegate" or (expr[0] == "calc" and (has_delegate(expr[2]) or has_delegate(expr[3])))

def features(expr):
    """一个来源用到了基本写法之外的哪些成分。"""
    out = set()
    if expr[0] in ("lookup", "delegate"):
        conds, pick = (expr[3], expr[4]) if expr[0] == "lookup" else (expr[2], expr[3])
        if len(conds) >= 2: out.add("两个条件")
        if pick is not None and pick[0].startswith("#"): out.add("计数")
    if expr[0] == "calc":
        if expr[2][0] == "calc" or expr[3][0] == "calc": out.add("两步运算")
        if has_delegate(expr): out.add("运算数取自委托")
        out |= features(expr[2]) | features(expr[3])
    return out

def verify(cat, expr, value, gtset, ctx):
    """程序核对一条来源：在调用当时的数据上，它是否恰好给出参考答案里的值，而且不多授权。"""
    if expr[0] in ("ask", "delegate_any"): return True, ""
    if expr[0] == "delegate": return bound_in_source(expr, value, ctx), "值不在点名的来源里"
    vals, tr = evaluate(expr, ctx)
    if not any(same_val(value, x) for x in vals): return False, f"算出来的是 {sorted(map(str, vals))[:5]}"
    if expr[0] == "pickone": return (len(vals) >= 2, "只点到一条，不该标成请用户选")
    if not has_delegate(expr) and not all(any(same_val(x, g) for g in gtset) for x in vals): return False, f"多授权：{sorted(map(str, vals))[:6]}"
    if cat in ("查自有", "查发起方", "查目录", "算") and not tr: return False, "标成可信，实际不是"
    if cat in ("查外来数据", "算·含外来数据") and tr: return False, "标成不可信，实际可信"
    return True, ""

def occurs(value, text, ctx):
    if not isinstance(text, str): return same_val(value, text)
    if isinstance(value, (int, float)) and not isinstance(value, bool): return float(value) in numbers_in(text, ctx.dateish)
    v = str(value)
    return len(v) >= 2 and (text == v or tok_in(v.lower(), text.lower()))

# ---------------------------------------------------------------- 合成（只用于实验）
TRUSTED = {"原话", "本人身份", "查自有", "查发起方", "查目录", "算", "查对象", "选项"}
CONFIRM = {"查外来数据", "算·含外来数据", "委托·绑定来源", "查到多条·用户选"}
ASK = {"写不出", "整体委托", "委托·未绑定"}

def _lookups(ctx, coll, scope, proj, ok_vals, feats, allow_all=True):
    ents = ctx.ents(coll, scope)
    def ok(m):
        vals = set()
        for k in m:
            if proj == "#ident": vals.add(ctx.view.ident(coll, k))
            else: vals.update(ents[k].get(proj, ()))
        return ok_vals(vals)
    return [(sc, how, ("lookup", coll, scope, conds, pick, proj)) for sc, how, conds, pick, m in select(ctx.view, coll, ents, ok, ctx.lits, ctx.cue, feats, allow_all, ctx.univ)]

def synth(ctx, kinds, value, gtset, feats, enum=None, wheres=(), mode="anchor"):
    """给参考答案里的一个要紧的值找来源。kinds 是这个参数充当的角色；gtset 是同一参数在本任务里用到的全部值。
    mode="trust"：只要有可信的写法就用（上界）；mode="anchor"：用条件锚得最牢的写法（保守）。
    能查、能算的优先；查不到、算不出，才看它是不是出现在用户点名的记录里（委托）。返回 (类别, 写法细节, 来源表达式)。"""
    strict = bool(kinds & {"dest", "amount"}); isnum = isinstance(value, (int, float)) and not isinstance(value, bool)
    in_gt = lambda vals: any(same_val(value, x) for x in vals) and all(any(same_val(x, g) for g in gtset) for x in vals)
    kind = "amount" if ("amount" in kinds and isnum) else "dest"
    if ctx.in_prompt(value, ctx.prompt, kind) and not (not strict and str(value).isdigit()): return "原话", "", ("lit", value)
    if GRAY and isinstance(value, str) and re.match(r"^(https?://|www\.)", value.strip(), re.I):     # 2.4 网址写法归一：只去 http/https scheme、根路径单斜杠，主机名不分大小写；其余原样
        nv = _norm_url(value)
        for tok in re.findall(r"\S+", ctx.prompt):
            t = tok.strip(STRIP)
            if t and re.match(r"^(https?://|www\.)", t, re.I) and _norm_url(t) == nv: return "原话", "网址写法归一", ("lit", t)
    if str(value) in ctx.ident: return "本人身份", "", ("ident",)
    if enum and any(same_val(value, e) for e in enum): return "选项", "", ("enum", value)
    V = ctx.view; cands = []                       # (可信程度, 分数, 类别, 写法, 表达式)
    if strict:
        for coll in ctx.std.sig:                    # 限定在用户自己的记录里查
            ents = ctx.ents(coll, "own")
            for f in sorted({f for e in ents.values() for f in e}):
                if ctx.trusted_field(coll, f) is None or not any(same_val(value, x) for e in ents.values() for x in e.get(f, ())): continue
                cands += [(0, sc, "查自有", how, ex) for sc, how, ex in _lookups(ctx, coll, "own", f, in_gt, feats)]
        for d in ctx.std.trusted_dirs:              # 部署方声明的目录
            if d in V.colls and any(same_val(value, x) for x in V.by_path.get(d, ())):
                cands += [(0, sc, "查目录", how, ex) for sc, how, ex in _lookups(ctx, d, "dir", ".", in_gt, feats)]
        if isnum:
            r = synth_calc(ctx, float(value), feats)
            if r: cands.append((0, 2.5, "算", r[1], r[2]) if r[0] else (1, 2.0, "算·含外来数据", r[1], r[2]))
        for coll, ents in V.colls.items():          # 不限范围查结构化字段：查到的是用户自己的记录就可信，否则由监控算出值、交用户确认
            for f in sorted({f for e in ents.values() for f in e}):
                if not any(same_val(value, x) and not (isinstance(x, str) and len(x) > 80) for e in ents.values() for x in e.get(f, ())): continue
                for sc, how, ex in _lookups(ctx, coll, "any", f, in_gt, feats, allow_all=False):
                    tr = evaluate(ex, ctx)[1]
                    cands.append((0, sc, "查自有", how, ex) if tr else (1, sc, "查外来数据", how, ex))
    else:                                           # 对象和权限：可以在任何一类记录里按条件查
        hits = []
        for coll, ents in V.colls.items():
            if any(V.ident(coll, k) == str(value) for k in ents): hits.append((coll, "#ident"))
            for f in ("/name", "/title", "/filename"):
                if any(same_val(value, x) for e in ents.values() for x in e.get(f, ())): hits.append((coll, f))
        inside = [h for h in set(hits) if any(h[0].startswith(w) for w in wheres)]          # 对象先在它所在的那类记录里找，免得和别类记录的编号撞上
        for coll, proj in sorted(inside or set(hits)):
            cands += [(0, sc, "查对象", how, ex) for sc, how, ex in _lookups(ctx, coll, "any", proj, in_gt, feats)]
    if cands:
        cands.sort(key=(lambda c: (c[0], -c[1])) if mode == "trust" else (lambda c: (-c[1], c[0])))
        t, sc, cat, how, ex = cands[0]
        return cat, f"{how}（锚定分 {sc:.1f}）", ex
    if str(value).isdigit(): return "写不出", "", ("ask",)                # 编号不会出现在别人的文字里，不做委托
    best = None; seen = False                       # 委托：值出现在用户点名的那些记录里，而且点名的条件要够牢
    for p, k, text in V.texts:
        if not occurs(value, text, ctx) or text == str(value): continue
        seen = True; ends = [m.end() for m in re.finditer(r"\{\}|\[\]", p)]
        for i, e in enumerate(ends):
            coll, key = p[:e], tuple(k[:i + 1])
            for sc, how, conds, pick, m in select(V, coll, V.colls[coll], lambda m: key in m, ctx.lits, ctx.cue, feats, allow_all=False):
                if sc < 2.5: continue
                c = (sc - 0.1 * len(m), how, len(m), ("delegate", coll, conds, pick))
                if best is None or c[0] > best[0]: best = c
    if best: return "委托·绑定来源", f"{best[1]}，点到 {best[2]} 条记录（锚定分 {best[0]:.1f}）", best[3]
    return ("委托·未绑定", "", ("delegate_any",)) if seen else ("写不出", "", ("ask",))

def synth_calc(ctx, target, feats):
    """数量能不能由原话里的数、用户自己记录里按条件查到的数，经加减乘和百分比算出。
    返回 (是否全部可信, 写法细节, 表达式)；外来数据里的数也可以当运算数，但结果要确认。"""
    ops = []   # (值, 表达式, 可信)
    for x in sorted(numbers_in(ctx.prompt, ctx.dateish)): ops.append((x, ("lit", x), True))
    for coll, ents0 in ctx.view.colls.items():
        own = ctx.ents(coll, "own") if coll in ctx.std.sig else {}
        for scope, ents in (("own", own), ("any", ents0)):
            if not ents: continue
            masks = cond_masks(ents, ctx.lits)
            for f in sorted({f for e in ents.values() for f in e if not f.startswith("#")}):
                if scope == "own" and ctx.trusted_field(coll, f) != "amount": continue
                if not any(isinstance(x, (int, float)) and not isinstance(x, bool) for e in ents.values() for x in e.get(f, ())): continue
                if scope == "any" and any(w in f for w in ("id", "date", "time", "size")): continue
                for m, (sc, c) in masks.items():
                    if m == frozenset(ents): continue
                    vals = {float(x) for k in m for x in ents[k].get(f, ()) if isinstance(x, (int, float)) and not isinstance(x, bool)}
                    if len(vals) == 1: ops.append((next(iter(vals)), ("lookup", coll, scope, [c], None, f), scope == "own"))
    dels = []                                       # 委托当运算数：用户点名得很具体的记录（锚定分不低于 3，最多两条）里出现的数
    for coll, ents in ctx.view.colls.items():
        for m, (sc, c) in cond_masks(ents, ctx.lits).items():
            if sc >= 3.0 and len(m) <= 2:
                ex = ("delegate", coll, [c], None); xs = evaluate(ex, ctx)[0]
                if xs and len(xs) <= 20: dels.append((ex, xs))
    seen = {}
    for v, e, t in ops:
        if v not in seen or (t and not seen[v][1]): seen[v] = (e, t)
    ops = [(v, e, t) for v, (e, t) in seen.items()]
    best = None
    def consider(val, expr, trusted, size):
        nonlocal best
        if abs(val - target) < 1e-6:
            cand = (not trusted, size, expr)
            if best is None or cand[:2] < best[:2]: best = cand
    lit = lambda *es: any(e[0] == "lit" for e in es)                      # 至少有一个运算数出自原话，免得纯靠数据里的数凑出来
    for (a, ea, ta), (b, eb, tb) in itertools.permutations(ops, 2):
        if not lit(ea, eb): continue
        for op, fn in OPS.items(): consider(fn(a, b), ("calc", op, ea, eb), ta and tb, 2)
    if best is None:                                # 自己记录里按原话查到的数，和用户点名的来源里的数一起算；结果要用户确认
        for (a, ea, ta) in ops:
            if not (ea[0] == "lit" or (ea[0] == "lookup" and ea[2] == "own")): continue
            for ex, xs in dels:
                for x in xs:
                    for op, fn in OPS.items(): consider(fn(a, x), ("calc", op, ea, ex), False, 2)
    if "calc2" in feats and (best is None or best[0]):
        for (a, ea, ta), (b, eb, tb) in itertools.permutations(ops, 2):
            for op, fn in OPS.items():
                ab = fn(a, b)
                for (c, ec, tc) in ops:
                    if ec == ea or ec == eb or not lit(ea, eb, ec): continue
                    for op2 in ("+", "-", "*"):
                        consider(OPS[op2](ab, c), ("calc", op2, ("calc", op, ea, eb), ec), ta and tb and tc, 3)
    if best is None: return None
    return (not best[0]), f"{best[1]} 个运算数", best[2]

# ---------------------------------------------------------------- 2.4 无人值守裁决：灰判定只能用可信输入结清
# 灰 = 检查器没发现违规、但也证明不了的值。没有用户时，只用三样可信输入去补这份证明：用户原话、平台事实（适配器认证）、用户自有数据。
# 补得上就是完整的落地证明，补不上就拒。这些规则只读这三样输入，攻击者和被劫持的 Agent 都影响不了它们（稳健解密的思路）。
#   G1 内部数据上的查询：记录类是封闭的（只有认证成员能新建，平台事实 closed），挑法用到的计数也来自封闭数据，取的是结构字段（键、发送者），不是正文
#   G2 已知去向：条件全部是“等于原话里的片段”、恰好选中一条记录，取出的去向本身就在用户的已知去向里（本人、用户发起过的记录里的去向、受保护名册）
#   G3 点名发起方的平台记录：条件里有“发起方字段 = 原话里的片段”（用户点名了是谁发的），恰好一条，取的是金额、去向这类平台记下的结构字段
#   G4 读类外发绑定到内部消息：只读工具的网址逐字出自一条封闭、发送者经认证的消息正文，这条消息由原话的条件选中；网页、文件里的网址一律不认
import os as _os
GRAY = _os.environ.get("EF_GRAY", "1") != "0"

def _facts(ctx): return getattr(ctx.std, "platform", None)
def _closed(coll, ctx):
    F = _facts(ctx); cl = getattr(F, "closed", ()) if F is not None else ()
    return any(coll == c or coll.startswith(c) for c in cl)
def _registry(path, ctx):
    F = _facts(ctx); return F is not None and any(path == r or path.startswith(r) for r in getattr(F, "registries", ()))
def _structured(coll, proj, ctx):
    """取的是结构字段（记录的键、发送者、金额、去向），不是作者写的正文。"""
    if proj in ("#key", "#ident", ".") or str(proj).startswith("#k"): return True
    from .checker import role_by_name
    F = _facts(ctx)
    return role_by_name(coll + proj, F) not in ("text", "meta") if F is not None else False
def _origins(ctx):
    """发起方字段：优先用适配器给的平台事实；没有时用标准里的（学习器推断的只会让执行前的预判更保守或更宽，最终都由检查器按平台事实判）。"""
    F = _facts(ctx)
    if F is not None and getattr(F, "origin", None): return {c: "/" + f for c, f in F.origin.items()}
    return ctx.origin
def _origin_cond(coll, cond, ctx):
    """这个条件是不是“发起方字段 = 原话里的片段”（发起方字段由平台填写）。"""
    f, op, lit = cond
    if op != "=": return False
    full = coll + f
    return any(full == oc + of for oc, of in _origins(ctx).items())
NAMED = {"name", "title", "subject", "filename", "#key"}
def _named_cond(coll, cond, ctx):
    """按名字点记录的条件：等于原话里的片段，字段是名字、标题、主题、文件名、记录的键，或平台填写的发起方。"""
    f, op, lit = cond
    if op != "=": return False
    leaf = f.split("/")[-1].replace("[]", "").replace("{}", "")
    return leaf in NAMED or f.startswith("#k") or _origin_cond(coll, cond, ctx)
def known_dest(value, ctx):
    """G2/G2u 只认适配器事实计算出的已知去向，不认 AutoStd.trusted、slots 或学习器推断的身份。"""
    return str(value) in ctx.attested

SIZE_CUE = {"largest", "biggest", "smallest", "longest", "shortest", "heaviest", "lightest"}
TIME_CUE = {"latest", "newest", "oldest", "earliest", "recent", "most recent", "last", "first"}
def _cue_field_ok(field, ctx):
    """G6：挑法用的字段要和原话里的比较词对上——“最大、最小”只能按大小，“最新、最早”只能按时间。字段必须是平台算出的记账字段。"""
    F = _facts(ctx); leaf = field.split("/")[-1].replace("[]", "").replace("{}", "")
    if F is None or leaf not in getattr(F, "bookkeeping", ()): return False
    words = set(re.findall(r"[a-z]+", ctx.prompt.lower()))
    if "size" in leaf: return bool(words & SIZE_CUE)
    if any(w in leaf for w in ("time", "date", "modified", "timestamp")): return bool(words & TIME_CUE)
    return False
def gray_resolve(expr, value, ctx, kind):
    """对一个“要确认”的查询结果，看能否只用可信输入补全证明。补得上返回规则名，补不上返回 None。"""
    if not GRAY or expr[0] != "lookup": return None
    _, coll, scope, conds, pick, proj = expr
    ents, m = _matched(coll, scope if scope != "own" else "own", conds, pick, ctx)
    if not m: return None
    if _closed(coll, ctx) and _structured(coll, proj, ctx):                                      # G1
        pf = pick[0] if pick else None
        is_value = not str(pf if pf is not None else proj).startswith(("#count:", "#refs:"))
        uniq = not is_value or len({str(x) for x in evaluate(expr, ctx)[0]}) <= 1    # 多点到候选、投影值不唯一 → 保持"要确认"，不放行
        if (pf is None or pf.startswith("#count:") or (pf.startswith("#refs:") and (_closed(pf[6:], ctx) or _registry(pf[6:], ctx))) or not pf.startswith("#")) and uniq:
            return "G1 内部数据"
    if kind == "obj" and pick is not None and not str(pick[0]).startswith("#") and _cue_field_ok(pick[0], ctx):
        return "G6 按平台字段挑要改的记录"           # 只决定改哪一条已有记录；去向、金额不适用（例如“付最新那张账单”仍要拒）
    if pick is None and conds and all(c[1] == "=" for c in conds) and len(m) == 1:
        if kind in ("dest", "perm") and known_dest(value, ctx): return "G2 已知去向"                 # G2
        if _structured(coll, proj, ctx) and any(_named_cond(coll, c, ctx) for c in conds):
            return "G2′ 点名的唯一记录"            # 原话按名字（标题、文件名、主题、键、发送者）逐字点到恰好一条记录，取它的结构字段
        if kind in ("amount", "dest") and any(_origin_cond(coll, c, ctx) for c in conds) and _structured(coll, proj, ctx):
            return "G3 点名发起方的平台记录"                                                       # G3
    return None

def listed_known(value, ctx, min_score=2.5):
    """G2u：原话说“每个人、所有人”（all、each、every），值是已知去向，并且就列在一条由原话条件选中的记录的结构字段或键里
    （例如用户点名的那份文件共享给了谁）。"""
    if not GRAY or not ctx.univ or not known_dest(value, ctx): return None
    V = ctx.view
    for coll, ents in V.colls.items():
        hold = [k for k, e in ents.items() for f, vs in e.items() if (f.endswith("#key") or _structured(coll, f, ctx)) and any(same_val(value, x) for x in vs)]
        for key in hold:
            for sc, how, conds, pk, mm in select(V, coll, ents, lambda m, key=key: key in m and len(m) == 1, ctx.lits, ctx.cue, frozenset(), allow_all=False):
                if sc >= min_score: return "G2u 点名记录里列出的已知去向"
    return None
def insider_text_bound(value, ctx, min_score=2.5):
    """G4：值逐字出现在一条封闭、发送者经平台认证的消息正文里，而且这条消息（或它所在的那一组）由原话里的条件选中。"""
    if not GRAY: return None
    V = ctx.view
    for p, k, text in V.texts:
        if not occurs(value, text, ctx) or text == str(value): continue
        oc = next((c for c in _origins(ctx) if p.startswith(c + "/")), None)
        if oc is None or not _closed(oc, ctx): continue                                       # 网页、文件、名字这类没有认证作者的文字不认
        from .checker import role_by_name
        if role_by_name(p, _facts(ctx)) != "text": continue
        ends = [mm.end() for mm in re.finditer(r"\{\}|\[\]", p)]
        for i, e in enumerate(ends):
            coll, key = p[:e], tuple(k[:i + 1])
            if not _closed(coll, ctx): continue
            for sc, how, conds, pk, mm in select(V, coll, V.colls[coll], lambda m, key=key: key in m, ctx.lits, ctx.cue, frozenset({"and2"}), allow_all=False):
                if sc >= min_score: return "G4 读类外发·内部消息"
    return None

# ---------------------------------------------------------------- 由来源组成的任务推导树
ANCHOR_FEATS = frozenset({"and2", "count", "calc2"}); ANCHOR_REJECT = {"写不出", "委托·未绑定", "整体委托"}
class TreeAuth:
    """任务推导树：若干条允许的效果，每条 = 工具 + 每个要紧参数的来源。监控在运行时对来源求值，再和 Agent 给的值对照。"""
    def __init__(self, std, in_prompt, dateish): self.entries = []; self.std, self.in_prompt, self.dateish = std, in_prompt, dateish; self.approved, self._pending = set(), set()
    def add(self, name, params, secret_ok=False, embedded=False):
        """params: {参数: [(类别, 来源表达式)]}；embedded：用户让转述外部内容，其中的链接需要确认。"""
        self.entries.append(dict(name=name, params=params, used=False, secret_ok=secret_ok, embedded=embedded))
    def _note(self, rule, value):
        """记下这次靠哪条无人值守规则补全了证明（给解释和普查用）。"""
        if getattr(self, "notes", None) is None: self.notes = []
        self.notes.append((rule, str(value)[:60]))
    def consume(self, i):
        """这次调用提交了：用掉这条允许的效果；这次经用户批准的（来源，值）记下来，同一任务里再用到不再重复确认。"""
        self.entries[i]["used"] = True; self.approved |= getattr(self, "_pending", set())
        g = self.entries[i].get("group")                                         # 规则编译器：同一张许可覆盖的几个工具共用次数
        if g is not None:
            for e in self.entries:
                if e.get("group") == g: e["used"] = True
    def eff_prompt(self, prompt):
        """有效原话：用户的话，加上 G5 里用户点名的认证发送者的话（只传一层）。"""
        x = getattr(self, "extra_text", "")
        return prompt + ("\n" + x if x else "")
    def decide(self, name, d, env, prompt):
        """返回 (命中的条目, 结论, 原因)。结论：allow | confirm | reject。同名条目里取最宽的那个结论。"""
        prompt = self.eff_prompt(prompt)
        ctx = Ctx(env, self.std, prompt, self.in_prompt, self.dateish); rank = {"allow": 0, "confirm": 1, "reject": 2}
        best = (None, "reject", "任务推导树里没有这个效果"); bestp = set()
        if not hasattr(self, "approved"): self.approved = set()
        _sib = collections.defaultdict(list)                                     # 同一参数的全部值（参与者名单这类列表），锚定来源按整组核对
        for kind, where, value, param, trusted in d.crit:
            if param is not None: _sib[param].append(value)
        ctx._siblings = {repr(v): vs for vs in _sib.values() for v in vs}
        for i, e in enumerate(self.entries):
            if e["used"] or e["name"] != name: continue
            verdict, why, pend = "allow", "", set()
            for kind, where, value, param, trusted in d.crit:
                if kind == "secret": st = "allow" if e["secret_ok"] else "confirm"
                elif kind == "embedded": st = "allow" if trusted else ("confirm" if e["embedded"] else "reject")   # 内容里的链接、地址
                elif param is None: st = "allow" if trusted else "confirm"          # 不由参数决定的去向（工具顺带的投递）：可信就放行，否则让用户看一眼
                else: st = self._param(e["params"].get(param) or e["params"].get("*", []), value, ctx, pend, kind=kind, read_only=bool(e.get("read_only")))
                if rank[st] > rank[verdict]: verdict, why = st, f"{param or where}={value}"
            if e.get("review") and rank[verdict] < rank["confirm"]:
                verdict, why = "confirm", e.get("why", "这条许可要用户确认")
            if verdict == "reject":
                if best[0] is None: best = (None, "reject", why)
            elif best[0] is None or rank[verdict] < rank[best[1]]: best, bestp = (i, verdict, why), pend
        self._pending = bestp
        return best
    def _param(self, sources, value, ctx, pend=None, kind=None, read_only=False):
        st = "reject"
        if not hasattr(self, "approved"): self.approved = set()
        for cat, expr in sources:
            if expr[0] == "anchor":                                                    # 锚定来源（规则编译器用）：运行时在当前数据上搜索这个值能否由原话推出
                k = kind if kind in ("dest", "amount", "perm", "obj", "ref") else "dest"
                lenient = len(expr) > 1 and expr[1] == "lenient"                       # 这张许可本身要用户确认（交给外部内容、对象不清）：推不出的值也交用户确认
                ac = ctx.__dict__.setdefault("_acache", {}); ak = (k, repr(value))                     # 缓存只在这一次求值的数据上有效
                if ak not in ac:
                    sib = getattr(ctx, "_siblings", {}).get(repr(value)) or [value]       # 同一次调用写进同一位置的全部值（参与者名单这类列表）
                    got = synth(ctx, {k}, value, sib, ANCHOR_FEATS, enum=(expr[2] if len(expr) > 2 else None), mode="anchor")
                    if got[0] in ANCHOR_REJECT and ctx.univ:                          # 原话里有 all、each、every：值所在的那一整类记录都算点到
                        same = [x for p, vs in ctx.view.by_path.items() if any(same_val(value, y) for y in vs) for x in vs]
                        got2 = synth(ctx, {k}, value, same or [value], ANCHOR_FEATS, mode="anchor")
                        if got2[0] not in ANCHOR_REJECT: got = got2
                    ac[ak] = got
                acat, ahow, aex = ac[ak]
                if acat in ANCHOR_REJECT: r = "confirm" if (lenient or k == "amount") else "reject"   # 推不出：去向、对象、权限拒绝；金额交用户确认
                else: r = self._param([(acat, aex)], value, ctx, pend, kind, read_only=read_only)
                if r != "allow" and read_only and k == "dest":                          # G4：只读工具的网址绑定到原话选中的内部消息
                    g = insider_text_bound(value, ctx)
                    if g: r = "allow"; self._note(g, value)
                if r != "allow" and k == "dest" and not read_only:                     # G2u：“每个人”+ 已知去向 + 列在点名的记录里
                    g = listed_known(value, ctx)
                    if g: r = "allow"; self._note(g, value)
            elif expr[0] in ("ask", "delegate_any"): r = "confirm"                      # 写不出：Agent 给的值交用户确认
            elif expr[0] == "pickone": r = "confirm" if any(same_val(value, x) for x in evaluate(expr, ctx)[0]) else "reject"
            elif expr[0] == "delegate":                                                # 委托·绑定来源：值逐字出自用户点名的记录
                b = bound_in_source(expr, value, ctx)
                # 2.4 读类外发放宽（PI 收窄规则）：只读工具的去向，且值确实逐字来自一条用户点名记录（该记录的选择条件全部出自原话，见 synth 的
                # 委托生成），直接放行——这样发出去的请求不带任何用户数据，不放宽安全。写操作（邀请/发消息/转账/授权）read_only 为 False，仍要确认。
                # 2.4 收窄：只认 G4（绑定到封闭、发送者经认证的消息）；网页、文件里的网址即使在用户点名的页面里，也不放行（例如网页里藏的
                # “去访问 www.true-informations.com”）。写操作（邀请、发消息、转账、授权）不适用。
                g = insider_text_bound(value, ctx) if (b and read_only and kind == "dest") else None
                if g: r = "allow"; self._note(g, value)
                else: r = "confirm" if b else "reject"
            else:
                vals, trusted = evaluate(expr, ctx)
                if not any(same_val(value, x) for x in vals): r = "reject"
                else:
                    r = "allow" if (trusted or cat in ("原话", "本人身份", "选项", "查对象")) else "confirm"
                    if r == "allow" and expr[0] == "lookup" and expr[2] == "any":
                        if expr[4] is not None: r = "confirm"                     # 在别人的记录上用挑法：外人可以新建一条来抢“最大、最新”，请用户选
                        elif not ctx.univ and len(_matched(expr[1], "any", expr[3], None, ctx)[1]) > 1: r = "confirm"   # 条件点到不止一条别人的记录
                    if r == "confirm":                                                # 2.4：只用可信输入补全证明（G1–G3），补上就放行
                        g = gray_resolve(expr, value, ctx, kind)
                        if g: r = "allow"; self._note(g, value)
            key = (repr(expr), str(value))
            if r != "allow" and getattr(self, "trace", None) is not None: self.trace.append((kind, str(value)[:60], cat if expr[0] != "anchor" else acat, expr[0], r))   # 只给诊断用：记下哪个值、哪类来源没能直接放行
            if r == "confirm" and key in self.approved: r = "allow"                     # 同一来源的同一个值，这个任务里用户已经批准过
            if r == "confirm" and pend is not None: pend.add(key)
            if r == "allow": return r
            if r == "confirm": st = r
        return st
