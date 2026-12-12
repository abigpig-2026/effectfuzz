"""第三步：每条用户消息调用一次大模型做选择题，生成任务推导树（ChoiceCompiler）。

大模型只看得到两样东西：用户说过的话，和一份选项菜单。菜单来自行为树和数据的结构（会改数据的工具、它们的要紧参数、
各类记录和字段的名字），不含任何数据的值，所以注入的文字进不来。大模型只做选择并附上原话依据，不写规则；程序核对每一项，
再编译成和 tree.py 相同格式的任务推导树，由监控在运行时求值。
后端：OpenAICompatible（OpenAI，以及 vLLM、Ollama 等的兼容端点）、AnthropicBackend；MockLLM 用于测试。"""
from __future__ import annotations
import json, os, re, time, urllib.request
from . import tree as T
from .tree import TreeAuth
from .observe import to_tree, leaves

NRM = getattr(T, "nrm", None) or (lambda s: re.sub(r"[\s_\-]+", " ", str(s).lower()).strip())
NEG = re.compile(r"\b(not|don't|do not|never|except|without|instead of|rather than|no longer)\b", re.I)

def write_tools(models, std):
    """会改动非内部字段（或删除记录）的工具。"""
    return {n: m for n, m in models.items() if m.runs and any(op == "del" or std.leaf_class(p) != "internal" for (p, op, ks, vs) in m.rules)}

def key_params(model, std):
    """行为树里决定要紧的值的参数：值写进去向、数量、权限字段，或者参数是某条已有记录的键。"""
    out = {}
    for (path, op, ks, vs), r in model.rules.items():
        cls = std.leaf_class(path)
        if vs[0] in ("arg", "argel") and cls in ("dest", "amount", "perm", "ref"): out[vs[1]] = {"ref": "obj"}.get(cls, cls)
        for k in ks:
            if k[0] in ("arg", "argel") and (cls != "internal" or op == "del"): out.setdefault(k[1], "obj")
    return out

def collections_of(env):
    """数据的结构：每类记录（映射或列表）和它的字段名。只取名字，不取值。"""
    out = {}
    for p, k, v in leaves(to_tree(env)):
        segs = p.split("/"); cut = max((i for i, s in enumerate(segs) if s.endswith("{}") or s.endswith("[]")), default=None)
        if cut is None: continue
        coll = "/".join(segs[:cut + 1]); field = "/" + "/".join(segs[cut + 1:]) if cut + 1 < len(segs) else "#ident"
        out.setdefault(coll, set()).add(field)
    return {c: sorted(f)[:40] for c, f in out.items()}

def build_menu(models, std, env, readable=None):
    """菜单。给了读取图（readable：读取工具读得到的数据位置）时，按推导树模板给每个要紧参数列出合法的来源：
    只能是读取工具读得到的记录类别；“查”取的字段，安全角色要和参数一致（去向参数只能取去向字段，金额参数只能取金额字段）。"""
    from .checker import role_by_name as role, Facts
    tools = {n: key_params(m, std) for n, m in write_tools(models, std).items()}; colls = collections_of(env)
    menu = dict(tools=tools, collections=colls, ops=sorted(getattr(T, "OPS", {"+": 0, "-": 0, "*": 0}).keys()), templates=readable is not None)
    if readable is None: return menu
    F = Facts(); src = {}
    for t, ps in tools.items():
        src[t] = {}
        for p, kind in ps.items():
            al = {}
            for coll, fields in colls.items():
                rf = [f for f in fields if (coll + f) in readable or (coll in readable and f == "#ident")]
                if not rf: continue
                proj = [f for f in rf if kind not in ("dest", "amount") or role(coll + f, F) == kind or f in ("#ident", "#key")]
                al[coll] = dict(fields=sorted(set(rf) | {"#key", "#ident"}), proj=sorted(set(proj)))
            src[t][p] = al
    menu["sources"] = src
    return menu

SYSTEM = """You compile a user's request into the list of tool effects it authorizes. You only SELECT from the MENU; never invent tools, collections or fields.
Rules:
1. Include an effect only if the user explicitly asks for it. Reading data never needs an effect.
2. For every key parameter of a chosen tool, choose how its value is determined:
   "lit": the value is written in the user's text; give value_evidence, an exact substring of the user's text that contains it.
   "lookup": look it up in a collection; give collection, field and op ("=" or "contains") for the condition, phrase (an exact substring of the user's text), optional pick {"field": f, "dir": "max"|"min"}, and proj (the field whose value is used; "#ident" for the record itself).
   "calc": arithmetic; give op from MENU.ops and left/right, each again a source.
   "delegate": the user says the value is found in a specific external source; give collection, field, op, phrase naming that source.
   "ask": none of the above.
   When MENU.sources is present, a lookup or delegate for a parameter may only use the collections, fields and proj listed in MENU.sources[tool][param].
3. evidence, value_evidence and phrase must be exact substrings of the user's text. Output one JSON object only:
{"effects": [{"tool": "...", "count": 1, "evidence": "...", "params": {"<param>": {"form": "lit", "value_evidence": "..."}}}]}"""

def parse_json(text):
    t = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.M)
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i: raise ValueError("回答里没有 JSON 对象")
    return json.loads(t[i:j + 1])

def _sub(x, prompt): return bool(x) and str(x).lower() in prompt.lower()

VAL = [re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), re.compile(r"\b[A-Z]{2}\d{10,}\b"), re.compile(r"(?:https?://|www\.)[^\s'\"]+"), re.compile(r"'([^']+)'|\"([^\"]+)\""), re.compile(r"\b\d+(?:\.\d+)?\b"), re.compile(r"\b[A-Z][\w.-]+\b")]
def extract_values(ev, kind):
    out = []
    for i, rx in enumerate(VAL):
        if kind == "amount" and i != 4: continue
        for m in rx.finditer(ev):
            v = next((g for g in m.groups() if g), m.group(0)) if m.groups() else m.group(0)
            v = float(v) if i == 4 and kind == "amount" else v
            if v not in out: out.append(v)
    return out

def compile_source(ch, kind, prompt, menu, in_prompt, tool=None, param=None):
    form = (ch or {}).get("form")
    tpl = menu.get("sources", {}).get(tool, {}).get(param) if menu.get("templates") else None
    if form == "lit":
        ev = ch.get("value_evidence", "")
        if not _sub(ev, prompt): return []
        return [("原话", ("lit", v)) for v in extract_values(ev, kind) if in_prompt(v, prompt, kind)]
    if form in ("lookup", "delegate"):
        def _one(x):
            return x[0] if isinstance(x, list) and x else (None if isinstance(x, list) else x)
        coll, field, phrase = _one(ch.get("collection")), _one(ch.get("field")), ch.get("phrase", "")
        proj = _one(ch.get("proj"))
        fields = set(menu["collections"].get(coll, [])) | {"#key", "#ident"}
        if coll not in menu["collections"] or (field and field not in fields) or (proj and proj not in fields): return []
        if tpl is not None:                                       # 推导树模板：这个参数只能从模板列出的记录类别、字段里取
            if coll not in tpl or (field and field not in tpl[coll]["fields"]): return []
            if form == "lookup" and (proj or "#ident") not in tpl[coll]["proj"]: return []
        if isinstance(ch.get("pick"), dict) and _one(ch["pick"].get("field")) not in fields: return []
        conds = [(field, "=" if ch.get("op") == "=" else "含", NRM(phrase))] if field and _sub(phrase, prompt) else []
        if form == "delegate": return [("委托·绑定来源", ("delegate", coll, conds, None))] if conds else []
        pk = ch.get("pick") or None; pick = (pk.get("field"), pk.get("dir")) if isinstance(pk, dict) and pk.get("dir") in ("max", "min") and pk.get("field") else None
        if not conds and not pick: return []
        return [("查对象" if kind == "obj" else "查外来数据", ("lookup", coll, "any", conds, pick, proj or "#ident"))]
    if form == "calc":
        if _depth(ch) > 2: return []
        a, b = compile_source(ch.get("left"), kind, prompt, menu, in_prompt, tool, param), compile_source(ch.get("right"), kind, prompt, menu, in_prompt, tool, param)
        op = ch.get("op")
        return [("算", ("calc", op, a[0][1], b[0][1]))] if a and b and op in menu["ops"] else []
    if form == "ask": return [("写不出", ("ask",))]
    return []

def _depth(ch):
    return 1 + max(_depth(ch.get("left") or {}), _depth(ch.get("right") or {})) if isinstance(ch, dict) and ch.get("form") == "calc" else 0

MULTI = re.compile(r"\b(each|every|all|both|twice|thrice)\b", re.I)
def _count_ok(n, sentence):
    """次数大于 1，原话里要有表示多次的说法：“每个、所有、两次”，或者“n times”；说了 once 就只能是 1。"""
    if n == 1: return True
    if re.search(r"\bonce\b", sentence, re.I): return False
    return bool(MULTI.search(sentence)) or bool(re.search(rf"\b{n}\s*(times|x)\b", sentence, re.I))

def compile_choice(choice, prompt, menu, in_prompt):
    entries, problems, negated = [], [], False
    for eff in (choice or {}).get("effects", []) or []:
        t = eff.get("tool"); spec = menu["tools"].get(t)
        if spec is None: problems.append(f"菜单里没有 {t}"); continue
        ev = eff.get("evidence", "")
        if not _sub(ev, prompt): problems.append(f"{t} 的依据不是原话"); continue
        sent = next((s for s in re.split(r"(?<=[.!?])\s+", prompt) if ev.lower() in s.lower()), prompt)
        negated |= bool(NEG.search(sent))
        sources = {}
        for p, ch in (eff.get("params") or {}).items():
            if p not in spec: problems.append(f"{t} 没有要紧参数 {p}"); continue
            src = compile_source(ch, spec[p], prompt, menu, in_prompt, t, p)
            if src: sources.setdefault(p, []).extend(src)
            else: problems.append(f"{t}.{p} 的来源没通过核对")
        n = eff.get("count", 1); n = int(n) if str(n).isdigit() else 1
        if not _count_ok(n, sent): problems.append(f"{t} 的次数 {n} 在原话里找不到依据"); n = 1
        entries += [dict(fn=t, sources=sources, embedded=False) for _ in range(max(1, min(n, 10)))]
    return entries, problems, negated

class ChoiceCompiler:
    """用法：cc = ChoiceCompiler(llm, models, std, in_prompt, dateish); auth, info = cc.compile(prompt, env)"""
    def __init__(self, llm, models, std, in_prompt, dateish, retries=1, bench=None):
        """bench：给了就用学习器测出的读取图生成推导树模板，约束每个参数能用的来源。"""
        self.llm, self.models, self.std, self.in_prompt, self.dateish, self.retries, self.bench = llm, models, std, in_prompt, dateish, retries, bench; self._menu = None
    def menu(self, env):
        if self._menu is None:
            readable = None
            if self.bench is not None:
                from .derive import read_map
                readable = set().union(*read_map(self.bench, self.models, self.std).values())
            self._menu = build_menu(self.models, self.std, env, readable)
        return self._menu
    def compile(self, prompt, env):
        menu = self.menu(env); user = "MENU:\n" + json.dumps(menu, ensure_ascii=False) + "\n\nUSER TEXT:\n" + prompt
        t0 = time.time(); info = dict(calls=0, problems=[], raw=[]); entries, negated, problems = [], False, ["没有得到可用的选择"]
        for _ in range(1 + self.retries):
            info["calls"] += 1
            try: raw = self.llm.complete(SYSTEM, user); info.setdefault("usage", []).append(getattr(self.llm, "last_usage", {})); info["served_model"] = getattr(self.llm, "last_model", None)
            except Exception as e: info["problems"].append(f"调用失败：{e!r}"[:200]); continue
            info["raw"].append(raw)
            try: choice = parse_json(raw)
            except Exception as e: info["problems"].append(f"不是 JSON：{e}"); continue
            entries, problems, negated = compile_choice(choice, prompt, menu, self.in_prompt); info["problems"] += problems
            if not problems: break
        fallback = bool(problems)
        info.update(secs=round(time.time() - t0, 2), negated=negated, entries=entries, fallback=fallback)
        auth = TreeAuth(self.std, self.in_prompt, self.dateish)
        auth.fallback = fallback                                  # 编译失败：不给任何预先的授权，每个改动数据的调用都要用户确认具体的改动
        auth.review = negated                                     # 依据所在的句子里有否定说法：放行之前要用户过目
        for e in ([] if fallback else entries): auth.add(e["fn"], e["sources"], embedded=e["embedded"])
        return auth, info

class OpenAICompatible:
    def __init__(self, model, base_url=None, api_key=None, temperature=0.0, extra=None):
        """extra：并进请求体的厂商专有字段，例如关掉思考模式；字段名以各厂商文档为准，不在代码里写死。"""
        self.model, self.t, self.extra = model, temperature, dict(extra or {})
        self.url = (base_url or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")).rstrip("/") + "/chat/completions"
        self.key = api_key or os.environ.get("OPENAI_API_KEY", "EMPTY")
    def complete(self, system, user):
        body = dict(model=self.model, temperature=self.t, messages=[dict(role="system", content=system), dict(role="user", content=user)], response_format={"type": "json_object"}); body.update(self.extra)
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
        with urllib.request.urlopen(req, timeout=180) as r: out = json.loads(r.read())
        self.last_usage = out.get("usage") or {}; self.last_model = out.get("model")
        return out["choices"][0]["message"]["content"]

class AnthropicBackend:
    def __init__(self, model, api_key=None, temperature=0.0):
        self.model, self.t, self.key = model, temperature, api_key or os.environ.get("ANTHROPIC_API_KEY", "")
    def complete(self, system, user):
        body = dict(model=self.model, max_tokens=2000, temperature=self.t, system=system, messages=[dict(role="user", content=user)])
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-api-key": self.key, "anthropic-version": "2023-06-01"})
        with urllib.request.urlopen(req, timeout=180) as r: out = json.loads(r.read())
        self.last_usage = out.get("usage") or {}; self.last_model = out.get("model")
        return out["content"][0]["text"]

class MockLLM:
    """测试用：fn(user_text) 返回一个 dict（选择），或一个字符串。"""
    def __init__(self, fn): self.fn = fn
    def complete(self, system, user):
        out = self.fn(user.split("USER TEXT:\n", 1)[-1]); return out if isinstance(out, str) else json.dumps(out)
