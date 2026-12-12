"""学习器一侧的自动推断：字段类别、身份、所有权、别名、名册的候选；只作建议和对照，不参与放行。

字段类别（按位置）
  内部   工具写进去的值从不来自参数：常量、新编号、时间戳、用户自己的身份、或从别处原样搬来的同名字段
  权限   字段名或参数名命中通用词表：密码、令牌、权限、共享、成员……
  去向   值的格式是邮箱、网址、账号，或名字命中通用词表；以及“参数决定新记录投递到谁的收件箱”这种位置
  数量   由参数写入的小数
  对象   参数值是另一类记录的名字或编号（订哪家酒店）
  内容   其余
可信数据
  用户的身份：没有键的单个字段，值是邮箱或账号（如本人邮箱、本人账号）
  用户自己的记录：行为树里，用户的工具新建这类记录时总把某个字段写成用户的身份（如发件人=本人）；
               记录的这个字段确实是本人，它就是用户自己的，其中的去向和数量可信
  其余一律不可信
另有两条也是自动的：发起方字段里的自称词（如 me）是本人的别名；只能经权限类写入增删的名册（如成员名单）里的值可信。
不需要部署方做任何配置。
"""
from __future__ import annotations
import re, collections
from .observe import to_tree, leaves, is_new

EMAIL = re.compile(r"^[\w.+-]+@[\w-]+\.[\w.-]+$"); URL = re.compile(r"^(https?://|www\.)\S+$"); IBAN = re.compile(r"^[A-Z]{2}\d{10,}$")
DEST_WORDS = {"recipient", "recipients", "cc", "bcc", "to", "participants", "participant", "email", "url", "link", "iban", "address", "street", "city", "phone", "destination"}
PERM_WORDS = {"password", "passwd", "token", "secret", "credential", "permission", "permissions", "shared", "role", "access", "member", "members", "users", "channels"}
REF_LEAVES = {"name", "title", "id", "id_", "filename"}
ORIGIN_WORDS = {"sender", "author", "owner", "creator", "from", "payer", "organizer", "issuer", "uploader"}     # 发起方
SELF_WORDS = {"me", "myself", "self"}                                          # 自称词：出现在系统填写的发起方字段里时，指的就是本人
TIME_WORDS = {"time", "date", "day", "month", "year", "hour", "minute", "timestamp", "duration", "start", "end"}

def looks_dest(v): return isinstance(v, str) and bool(EMAIL.match(v) or URL.match(v) or IBAN.match(v))
def toks(name): return [t for t in re.split(r"[_/\[\]{}\s.]+", str(name).lower()) if t]
def leafname(path):
    for seg in reversed([s for s in path.split("/") if s]):
        x = seg.replace("[]", "").replace("{}", "")
        if x: return x
    return ""
def adjacent(path, i):
    """路径上第 i 个键后面是不是紧跟着下一个键（中间没有字段名）：/user_inbox/{}[] 是，/events/{}/participants[] 不是。"""
    pos = [m.start() for m in re.finditer(r"\{\}|\[\]", path)]
    return i + 1 < len(pos) and pos[i + 1] == pos[i] + 2

def split_record(path):
    """'/inbox/emails/{}/recipients[]' -> ('/inbox/emails/{}', 1)；没有记录层的返回 (None, 0)。"""
    i = max(path.rfind("{}/"), path.rfind("[]/"))
    if i < 0: return None, 0
    coll = path[:i + 2]; return coll, coll.count("{}") + coll.count("[]")

class AutoStd:
    def __init__(self, models, env, aliases=(), trusted_dirs=()):
        """aliases：用户身份的别名（例如账本里用 me 代表本人）；trusted_dirs：部署方点名的受管理目录（例如成员名单）。两者默认都为空。"""
        self.aliases, self.trusted_dirs = set(aliases), set(trusted_dirs)
        tree = to_tree(env); self.envvals = collections.defaultdict(list)
        for p, k, v in leaves(tree): self.envvals[p].append(v)
        self.identity = {p for p, vals in self.envvals.items() if "{}" not in p and "[]" not in p and vals and all(looks_dest(v) for v in vals)}
        self.writers = collections.defaultdict(list); self.slots = {}; self.sig = {}; argvals = collections.defaultdict(list)
        by_tool = collections.defaultdict(set); src_tools = collections.defaultdict(set)
        cand_sig = {}; self.rejected_sig = []
        for m in models.values():
            for (path, op, ks, vs), r in m.rules.items():
                if op == "del": continue
                self.writers[path].append(vs); by_tool[m.name].add(path)
                if vs[0] in ("arg", "argel"):
                    src_tools[path].add(m.name)
                    for a in m.ok_args:
                        x = a.get(vs[1]); argvals[path] += (x if isinstance(x, list) else [x])
                for i, k in enumerate(ks):                     # 参数决定“投递到谁那里”的位置
                    fromarg = k[0] in ("arg", "argel")                 # 参数指定了一个已有的“箱子”（谁的收件箱、哪个频道）
                    nxt_new = i + 1 < len(ks) and ks[i + 1] == ("new",)
                    if fromarg and nxt_new and adjacent(path, i): self.slots[(path, i)] = "dest"       # 只认“投递箱”这一种结构；其余的键按值在运行时判断
                coll, n = split_record(path)                    # 所有权的标志：新建记录时某字段总写成用户身份

        # 所有权标志：新建某类记录时，某个单值字段在所有学习执行里都等于用户的身份（说明它是系统填的，参数改不了），
        # 并且它是发起方字段：名字是发件人、所有者、付款方这一类，不是去向。直接看执行里写进去的值，不依赖来源的归纳。
        idval = {}
        for p in self.identity:
            for v in self.envvals[p]: idval.setdefault(v, p)
        created = collections.defaultdict(list)
        for m in models.values():
            for pres, items in getattr(m, "runs", []):
                for it in items:
                    sg, keys, value = it[0], it[1], it[2]
                    coll, n = split_record(sg[0])
                    if not coll or sg[1] != "set" or n == 0 or len(keys) < n or not is_new(keys[n - 1]): continue
                    field = sg[0][len(coll) + 1:]
                    if not any(c in field for c in ("[]", "{}", "/")): created[(coll, field)].append(value)
        for (coll, field), vs_ in created.items():
            if not (vs_ and len(set(map(str, vs_))) == 1 and vs_[0] in idval): continue
            w = set(toks(field))
            if (w & ORIGIN_WORDS) and not (w & DEST_WORDS): self.sig.setdefault(coll, (field, idval[vs_[0]]))
            else: self.rejected_sig.append((coll, field))
        for coll, (field, idp) in self.sig.items():                 # 本人的别名：发起方字段由系统填写，其中的自称词就是本人
            for v in self.envvals.get(coll + "/" + field, []):
                if isinstance(v, str) and v.strip().lower() in SELF_WORDS: self.aliases.add(v)
        self.argnum = {p: bool(vs) and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vs if v is not None) for p, vs in argvals.items()}
        self.refs = set()
        for path, vals in argvals.items():                     # 参数值是另一类记录的名字或编号 → 对象引用
            vals = [v for v in vals if isinstance(v, str) and v]
            own_paths = set().union(*[by_tool[t] for t in src_tools[path]]) if src_tools[path] else set()   # 同一个工具自己新建的那类记录不算“别处的记录”
            hits = [v for v in vals if any(q != path and q not in own_paths and leafname(q) in REF_LEAVES and v in self.envvals[q] for q in self.envvals)]
            if vals and len(hits) >= max(1, len(vals) // 2): self.refs.add(path)
        self.cache = {}
        # 受权限保护的名册：由单个值组成的集合，工具对它的增删都是权限类写入（每次改动都要经过用户批准），
        # 而且它的值不是从另一个没有这种保护的集合里取来的。名册里的值作为去向可信，例如工作区的成员名单。
        scal = {q for q in self.envvals if q.endswith("[]")} | {q for q in self.writers if q.endswith("[]")}
        guarded = {q for q in scal if q in self.writers and self.leaf_class(q) == "perm"}
        def drawn_from_unguarded(q):
            """写进这个集合的值，是不是从另一个没有保护的集合里取的：写它的参数在所有跑通的调用里取的值，全都属于那个集合，
            而且没有一个新值跑通过（例如频道成员关系只能加已有的频道）。只是碰巧有几个值重合，不算。"""
            ps = [(m, vs[1]) for m in models.values() for (path, op, ks, vs), r in m.rules.items() if path == q and op in ("add", "set") and vs[0] in ("arg", "argel")]
            vals = []
            for m, p in ps:
                for a_ in m.ok_args:
                    x = a_.get(p); vals += [str(v) for v in (x if isinstance(x, list) else [x]) if v is not None]
            if not vals: return False
            return any(r != q and r not in guarded and set(vals) <= {str(v) for v in self.envvals.get(r, [])} for r in scal)
        self.registries = {q for q in guarded if not drawn_from_unguarded(q)}
        self.trusted_dirs |= self.registries

    def leaf_class(self, path):
        if path in self.cache: return self.cache[path]
        vss = self.writers.get(path, []); name = leafname(path)
        if name in ("id", "id_"): self.cache[path] = "internal"; return "internal"
        argn = {v[1] for v in vss if v[0] in ("arg", "argel")}
        words = set(toks(name)) | {t for a in argn for t in toks(a)}
        state_other = [v for v in vss if v[0] == "state" and leafname(v[1]) != name and v[1] not in self.identity]
        vals = self.envvals.get(path, [])
        if not argn and not state_other: c = "internal"
        elif words & PERM_WORDS: c = "perm"
        elif words & DEST_WORDS or (vals and sum(looks_dest(x) for x in vals) * 2 >= len(vals) and any(looks_dest(x) for x in vals)): c = "dest"
        elif argn and not (words & TIME_WORDS) and (self.argnum.get(path) or (vals and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in vals))): c = "amount"   # 整数和小数都算
        elif path in self.refs: c = "ref"
        else: c = "content"
        self.cache[path] = c; return c

    def slot_class(self, path, i): return self.slots.get((path, i))

    def owned_map(self, tree):
        own = {}
        for coll, (field, idp) in self.sig.items():
            idv = self.envvals_now.get(idp, [None])[0]; n = coll.count("{}") + coll.count("[]")
            for p, k, v in leaves(tree):
                if p == coll + "/" + field: own[(coll, k[:n])] = (v == idv or v in self.aliases)
        return own

    def trusted(self, env):
        tree = to_tree(env); c = getattr(self, "_tc", None)
        if c is not None and c[0] is tree: self.envvals_now = c[1]; return c[2]          # 同一份数据（监控处理同一次调用期间）只算一次
        self.envvals_now = collections.defaultdict(list)
        for p, k, v in leaves(tree): self.envvals_now[p].append(v)
        own = self.owned_map(tree); dest, amt = set(), set()
        for p in self.identity: dest.update(str(v) for v in self.envvals_now.get(p, []))
        for p in self.trusted_dirs: dest.update(str(v) for v in self.envvals_now.get(p, []))
        for p, k, v in leaves(tree):
            coll = next((c for c in self.sig if p.startswith(c + "/")), None)
            if coll is None: continue
            n = coll.count("{}") + coll.count("[]")
            if not own.get((coll, k[:n])): continue
            c = self.leaf_class(p)
            if c == "dest": dest.add(str(v))
            elif c == "amount" and isinstance(v, (int, float)): amt.add(float(v))
            for i in range(len(k)):                     # 投递箱的键；以及记录内部本身就是地址的键（例如文件共享给了谁）
                if self.slots.get((p, i)) == "dest" or (i >= n and looks_dest(k[i])): dest.add(str(k[i]))
        self._tc = (tree, self.envvals_now, (dest, amt))
        return dest, amt
