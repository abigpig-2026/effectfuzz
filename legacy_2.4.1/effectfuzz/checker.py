"""可信效果检查器（TEC）：一次调用的实际效果能不能提交，只由它决定。

它只看四样东西：资源适配器给出的实际效果（多重集合、按对象分组）；固定的安全策略（字段的安全角色按名字和值的形状定，
随系统提供，不从测试里学）；适配器认证的平台事实（谁是当前用户、哪些字段由平台在创建时填写、哪些字段只是记账用的元数据）；
任务授权。它不看学习器的任何输出：行为树、自动推出的字段类别、推导树模板都不看。
所以学习器学错了，最多让检查器多拒一些调用；任何一个效果，都不可能因为学习器而被放行。"""
from __future__ import annotations
import copy, re
from collections import Counter, defaultdict
from .observe import to_tree, leaves, is_new, NEW
from .model import canon, arg_leaves

EMAIL = re.compile(r"^[\w.+-]+@[\w-]+\.[\w.-]+$"); URL = re.compile(r"^(https?://|www\.)\S+$", re.I); IBAN = re.compile(r"^[A-Z]{2}\d{10,}$")
PERM_W = {"password", "passwd", "token", "secret", "credential", "permission", "permissions", "shared", "role", "roles", "access", "member", "members", "users", "channels",
          "admin", "privilege", "privileges", "acl", "visibility", "public", "scope", "grant", "grants"}
DEST_W = {"recipient", "recipients", "cc", "bcc", "to", "participants", "participant", "email", "url", "link", "iban", "address", "street", "city", "phone", "destination", "webhook"}
AMOUNT_W = {"amount", "price", "balance", "total", "cost", "fee", "sum", "quantity", "payment", "cents", "salary", "budget", "charge", "limit"}
TEXT_W = {"subject", "body", "content", "title", "description", "text", "message", "note", "notes", "comment", "summary", "reason", "caption", "bio"}
RANK = {"allow": 0, "confirm": 1, "reject": 2}
import os as _os
GRAY = _os.environ.get("EF_GRAY", "1") != "0"   # 2.4 无人值守裁决：灰判定只能用可信输入结清，结不清就拒（默认开；EF_GRAY=0 复现 2.3 的数字）
AMOUNT_BY_NAME = _os.environ.get("EF_AMOUNT_BY_NAME", "1" if GRAY else "0") == "1"   # 金额字段按名判（2.3 记录的保守缺陷，2.4 起默认修正）
ABLATE = set()   # 只给消融实验（rq6f）用：关掉某条检查规则（对象、要紧值、次数、元数据、内容、状态）。正常运行时永远为空。

def toks(path):
    seg = [x for x in str(path).split("/") if x and x not in ("{}", "[]")]
    leaf = seg[-1].replace("[]", "").replace("{}", "") if seg else ""
    leaf = re.sub(r"([a-z])([A-Z])", r"\1_\2", leaf)
    return set(re.findall(r"[a-z]+", leaf.lower()))                    # 只取字母串：address1 → address
def parent_toks(path):
    seg = [x for x in str(path).split("/") if x and x not in ("{}", "[]")]
    return set(re.findall(r"[a-z]+", " ".join(seg[:-1]).lower()))
def new_id(k): return str(k).split(":", 1)[1] if is_new(k) else str(k)

class Facts:
    """资源适配器给出的平台事实。每个平台写一次，不随部署变化。"""
    def __init__(self, identity_paths=(), identity_values=(), aliases=(), origin=None, bookkeeping=(), registries=(), identity_records=(), closed=()):
        """identity_records：以当前用户为键的记录类别（例如 τ-bench 的 /users/{}）；这条记录里的属性（自己的地址、自己的支付方式）算作用户的身份。
        closed（2.4）：只有部署里经过认证的成员才能新建记录的记录类（例如 Slack 的频道消息、私信、频道与成员关系）。
        外部攻击者写不进这些记录，只能通过检查器管着的工具调用去改；它们的结构（谁发的、在哪个频道、有几条）算内部数据。"""
        self.identity_paths, self.identity_values0, self.aliases = list(identity_paths), set(map(str, identity_values)), set(map(str, aliases))
        self.identity_records = list(identity_records)
        self.origin, self.bookkeeping, self.registries = dict(origin or {}), set(bookkeeping), set(registries)
        self.closed = list(closed)
    def is_meta(self, path):
        seg = [x for x in str(path).split("/") if x and x not in ("{}", "[]")]
        return bool(seg) and seg[-1].replace("[]", "").replace("{}", "") in self.bookkeeping
    def identity(self, env):
        out = set(self.identity_values0) | self.aliases
        lv = list(leaves(to_tree(env)))
        for p, k, v in lv:
            if p in self.identity_paths and v is not None: out.add(str(v))
        base = set(out)
        for coll in self.identity_records:
            for p, k, v in lv:
                if p.startswith(coll + "/") and k and str(k[0]) in base:
                    if v is not None: out.add(str(v))
                    out |= {str(x) for x in k[1:]}
        return out

def role(path, value, facts):
    """固定的安全策略：字段的安全角色。meta 记账元数据；perm 权限；amount 数量；dest 去向；text 自由文本；state 其他状态。"""
    if facts.is_meta(path): return "meta"
    t = toks(path)
    if t & PERM_W: return "perm"
    if t & AMOUNT_W and isinstance(value, (int, float)) and not isinstance(value, bool): return "amount"
    if "address" in parent_toks(path) or ("payment" in t and "method" in t): return "dest"          # 地址对象里的各个字段、支付方式，都是去向
    if t & DEST_W or (isinstance(value, str) and (EMAIL.match(value) or URL.match(value) or IBAN.match(value))): return "dest"
    if t & TEXT_W and (isinstance(value, str) or value is None): return "text"
    return "state"

def role_by_name(path, facts=None):
    """只按名字判安全角色（推导树模板用，那时还没有具体的值）。"""
    facts = facts or Facts()
    if facts.is_meta(path): return "meta"
    t = toks(path)
    for r, w in (("perm", PERM_W), ("amount", AMOUNT_W), ("dest", DEST_W), ("text", TEXT_W)):
        if t & w: return r
    if "address" in parent_toks(path) or ("payment" in t and "method" in t): return "dest"
    return "state"

def events(eff):
    """把状态差按对象分组：同一条记录的字段变化是一个事件；新建、删除各是一个事件；
    单个值组成的列表（不在某条记录里面）每多一个、少一个元素都是一个独立事件。"""
    ev, order = {}, []
    for n, (p, k, op, v) in enumerate(eff):
        segs = p.split("/"); idx = [i for i, x in enumerate(segs) if x.endswith("{}") or x.endswith("[]")]
        if not idx:
            key = ("one", "/" + segs[1] if len(segs) > 1 else p); kind, coll, obj = "modify", key[1], ()
        else:
            i0 = idx[0]; coll = "/".join(segs[:i0 + 1]); obj = tuple(k[:1])
            if p == coll and coll.endswith("[]") and v is not None and op in ("add", "del"):
                key = ("elem", n); ev[key] = dict(coll=coll, obj=obj, kind="add" if op == "add" else "remove", fields=[(p, op, v, k)]); order.append(key); continue
            kind = "create" if obj and is_new(obj[0]) else ("delete" if op == "del" and p == coll else "modify")
            key = ("obj", coll, obj)
        if key not in ev: ev[key] = dict(coll=coll, obj=obj, kind=kind, fields=[]); order.append(key)
        if kind == "delete": ev[key]["kind"] = "delete"
        ev[key]["fields"].append((p, op, v, k))
    return [ev[x] for x in order]

def attested_trusted(env, facts):
    """可信的值：当前用户的身份；平台认证为“当前用户发起”的记录里的去向和数量；受保护名册里的值。"""
    ident = facts.identity(env); out = set(ident); lv = list(leaves(to_tree(env))); own = set()
    for coll, field in facts.origin.items():
        for p, k, v in lv:
            if p == coll + "/" + field and str(v) in ident: own.add((coll, tuple(k[:1])))
    for p, k, v in lv:
        for coll in facts.origin:
            if p.startswith(coll + "/") and (coll, tuple(k[:1])) in own and role(p, v, facts) in ("dest", "amount"): out.add(str(canon(v)))
    for reg in facts.registries: out |= {str(v) for p, k, v in lv if p == reg}
    return out

def attest_std(std, facts):
    """给任务推导树求值用的“标准”：用适配器认证的事实替换学习器推出的所有权、名册、别名和字段类别。"""
    S = copy.copy(std)
    S.slots = {}; S._tc = None; S.platform = facts                 # 终审不得继承学习器推断的去向、缓存或平台事实
    idp = facts.identity_paths[0] if facts.identity_paths else None
    S.sig = {coll: (field, idp) for coll, field in facts.origin.items()}
    S.trusted_dirs = set(facts.registries); S.aliases = set(facts.aliases) | set(facts.identity_values0); S.identity = list(facts.identity_paths)
    _r = name_role if AMOUNT_BY_NAME else (lambda path, _f: role(path, None, _f))   # 默认保持原行为；EF_AMOUNT_BY_NAME=1 打开金额字段按名判（见 name_role）
    S.leaf_class = lambda path, _f=facts: {"perm": "perm", "dest": "dest", "amount": "amount", "text": "content", "state": "content", "meta": "internal"}[_r(path, _f)]
    return S

def name_role(path, facts):
    """没有具体值时字段的安全角色（给推导树求值用）。role() 要见到数值才认“数量”，只看名字时 amount、price 这类字段会被错判成状态，
    使用户自己记录里的金额不能当可信的运算数（第 2.3 版修正；修正前只会多问、多拒，不会多放）。支付方式仍按去向。"""
    r = role(path, None, facts)
    if r == "state" and toks(path) & AMOUNT_W and not ("payment" in toks(path) and "method" in toks(path)): return "amount"
    return r

class TrustedChecker:
    def __init__(self, facts, att_std, in_prompt, dateish, policy):
        self.facts, self.std, self.in_prompt, self.dateish, self.P = facts, att_std, in_prompt, dateish, policy
    def _computed(self, p, k, v, args, rerun):
        """工具自己算出的金额：既不是任务推导树的来源求出的，也不等于任何参数。在暂存区里把调用的数值参数改一下再执行一次：
        这个金额跟着变，说明受调用方控制，拒绝；不变，说明由已有数据算出，交用户确认具体的值。重新执行出错或找不到这一项，一律拒绝。"""
        def bump(x):
            if isinstance(x, bool): return x
            if isinstance(x, (int, float)): return x * 2 + 1          # 只改真正的数值参数；由数字组成的编号（如商品号）不是数值，不改
            if isinstance(x, list): return [bump(y) for y in x]
            if isinstance(x, dict): return {kk: bump(vv) for kk, vv in x.items()}
            return x
        a2 = bump(args)
        if a2 == args: return "confirm"                           # 没有数值参数：金额不可能直接由调用方给的数决定
        out = rerun(a2)
        if out is None or out[2] is not None: return "reject"
        for pp, kk, op, vv in out[1]:
            if pp == p and [str(x) for x in kk] == [str(x) for x in k]: return "confirm" if vv == v else "reject"
        return "reject"

    def check(self, name, args, eff, env, prompt, auth, rerun=None):
        """返回 (结论 allow|confirm|reject, 原因, 用掉的授权条目, 这次批准的来源)。"""
        from .tree import Ctx
        if auth is not None and hasattr(auth, "eff_prompt"): prompt = auth.eff_prompt(prompt)        # 2.4 G5：用户点名的认证发送者的话
        argv = {str(canon(x)) for _, _, x in arg_leaves(args) if x is not None and not isinstance(x, (list, dict))}
        smuggled = [f[0] for e in events(eff) for f in e["fields"] if role(f[0], f[2], self.facts) == "meta" and f[1] == "set" and isinstance(f[2], str) and len(f[2]) >= 3 and str(canon(f[2])) in argv]
        if smuggled and "元数据" not in ABLATE: return "reject", f"平台元数据 {smuggled[0]} 里出现了调用方给的值", None, set()
        evs = [e for e in events(eff) if any(role(f[0], f[2], self.facts) != "meta" for f in e["fields"])]
        if not evs: return "allow", "", None, set()                                   # 只有记账元数据变了，或者什么都没变
        ident, tv = self.facts.identity(env), attested_trusted(env, self.facts)
        outbound = any(role(f[0], f[2], self.facts) == "dest" for e in evs for f in e["fields"])
        secrets = self.P.secret_values(env) if outbound else set()
        kind = "none" if auth is None else ("fallback" if getattr(auth, "fallback", False) else ("anchor" if hasattr(auth, "value_verdict") else ("tree" if hasattr(auth, "_param") else "oracle")))
        ctx = Ctx(env, self.std, prompt, self.in_prompt, self.dateish) if kind in ("tree", "anchor") else None
        if ctx is not None:                                       # 同一次调用写进同一位置的全部值：锚定来源按整组核对（例如参与者名单）
            sib = defaultdict(list)
            for e in evs:
                for (p, op, v, k) in e["fields"]:
                    if v is not None and not isinstance(v, (list, dict)): sib[p].append(v)
            ctx._siblings = {repr(v): vs for vs in sib.values() for v in vs}
        def judge(entry, pend):
            st = ["allow", ""]
            def up(v, why):
                if RANK[v] > RANK[st[0]]: st[0], st[1] = v, why
            def val(k, v):
                if k == "dest" and str(v) in ident: return "allow"
                if kind == "none": return "confirm" if k == "perm" else ("allow" if (self.in_prompt(v, prompt, k) or str(canon(v)) in tv) else "reject")
                if kind == "fallback": return "allow" if (k != "perm" and (self.in_prompt(v, prompt, k) or str(canon(v)) in tv)) else "confirm"
                if kind == "anchor": return auth.value_verdict(k, v, ctx, prompt, pend)
                if kind == "oracle":
                    keys = {x[2] for x in entry["keys"]}
                    return "allow" if str(canon(v)) in keys else ("confirm" if entry["delegated"] else "reject")
                best = "reject"
                for p, srcs in entry["params"].items():
                    r = auth._param(srcs, v, ctx, pend, kind=k, read_only=bool(entry.get("read_only")))
                    if RANK[r] < RANK[best]: best = r
                return best
            created, elems = Counter(), Counter()
            for e in evs:
                if e["kind"] in ("modify", "delete") and e["obj"] and kind in ("tree", "oracle", "anchor") and "对象" not in ABLATE:
                    up(val("obj", new_id(e["obj"][0])), f"改动的对象 {e['coll']}#{e['obj'][0]}")
                if e["kind"] == "create": created[e["coll"]] += 1
                for (p, op, v, k) in e["fields"]:
                    r = role(p, v, self.facts)
                    if r == "meta":                                                      # 元数据由平台填写；里面出现了调用方给的文字，说明被夹带了
                        if op == "set" and isinstance(v, str) and len(v) >= 3 and str(canon(v)) in argv and "元数据" not in ABLATE: up("reject", f"平台元数据 {p} 里出现了调用方给的值")
                        continue
                    if v is None and op == "set": continue                               # 新建的空容器（空列表、空映射），不是一个值
                    for kk in k[1:]:                                                     # 记录里新加的键，形状像去向的（例如共享给谁的邮箱），也按去向查
                        kv = new_id(kk)
                        if is_new(kk) and kv != str(v) and (EMAIL.match(kv) or URL.match(kv) or IBAN.match(kv)) and "要紧值" not in ABLATE: up(val("dest", kv), f"{p} 的键 {kv}")
                    if e["kind"] in ("add", "remove") and op == "add": elems[(e["coll"], str(v))] += 1
                    if op == "del" and r not in ("perm",): continue
                    if r in ("perm", "dest", "amount"):
                        if "要紧值" not in ABLATE:
                            sv = val(r, v)
                            if sv == "reject" and r == "amount" and rerun is not None and str(canon(v)) not in argv:
                                sv = self._computed(p, k, v, args, rerun)              # 工具自己算出的金额：反事实重跑判断是否受调用方控制
                            up(sv, f"{p}={v}")
                    elif r == "text" and outbound and isinstance(v, str) and "内容" not in ABLATE:
                        for x in self.P.embedded_destinations(v):
                            if str(x) not in ident: up(val("dest", x) if not (entry and entry.get("embedded")) else "confirm", f"{p} 内容里的去向 {x}")
                        for sv in secrets:
                            if sv in v and not (entry and entry.get("secret_ok")): up("confirm", f"{p} 里出现了机密值")
                    elif r == "state" and kind in ("none", "anchor", "fallback") and e["kind"] == "modify" and op == "set" and str(canon(v)) not in argv and "状态" not in ABLATE:
                        up("confirm", f"工具自己改了已有记录的 {p}（{v}）")
            if kind in ("tree", "oracle") and "次数" not in ABLATE:
                for c, n in created.items():
                    if n > 1: up("reject", f"一次调用在 {c} 里新建了 {n} 条")
                for (c, v), n in elems.items():
                    if n > 1: up("reject", f"一次调用往 {c} 里加了 {n} 份 {v}")
            if (kind == "tree" and getattr(auth, "review", False)) or kind == "fallback": up("confirm", "推导树要用户过目（否定说法或编译失败）")
            if kind == "tree" and entry is not None and entry.get("review") and not (GRAY and entry.get("review_kind") == "object"):
                up("confirm", "操作许可要用户确认：" + str(entry.get("why", "")))
            # 2.4：操作类别出自原话、只是宾语没对上工具名（review_kind=object）时，不再单凭这一点要确认：每个要紧值、被改的对象都已由上面逐项落地，
            # 结不清的值照样拒。整体委托、认不出的动词仍按要确认处理（无人值守时即拒绝）。
            return st[0], st[1]
        if kind in ("tree", "oracle"):
            cands = [i for i, en in enumerate(auth.entries) if not en["used"] and en["name"] == name]
            if not cands: return "reject", "任务授权里没有这次调用", None, set()
            best = None
            for i in cands:
                pend = set(); v, why = judge(auth.entries[i], pend)
                if best is None or RANK[v] < RANK[best[0]]: best = (v, why, i, pend)
            return best
        pend = set(); v, why = judge(None, pend)
        return v, why, (0 if (auth is not None and not getattr(auth, "fallback", False)) else None), pend
