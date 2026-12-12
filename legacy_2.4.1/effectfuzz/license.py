"""第三步：规则编译器（RuleCompiler）——把用户的话“落地”到工具树上，生成任务推导树。确定性，不调用任何模型。

一张操作许可 = 用户消息里的一句请求（不在否定里）+ 它的动词所属的动作类 + 它点到的工具 + 次数。输出与大模型编译器同格式的
任务推导树（TreeAuth），由同一个可信检查器在运行时核对；每张许可都带证据，就是给用户看的解释。

通用性（不按任何数据集配词）：
  1 动作类只有七个，对应 schema.org 的 Action 分类：create（CreateAction、PlanAction 下的 Reserve/Schedule）、transfer（TradeAction、
    MoneyTransfer、PayAction）、message（CommunicateAction、SendAction）、update（UpdateAction）、delete（DeleteAction、CancelAction）、
    grant（AuthorizeAction、InviteAction、ShareAction、JoinAction）、read（ConsumeAction、FindAction、SearchAction、AssessAction）。
    每类配一组通用英文动词（下面的 LEX），和领域无关，随系统固定、公开，冻结后不再改。
  2 没有任何领域名词表。对象词汇只来自平台自己的工具清单：工具名里的名词和参数名（recipient、channel、file_id…），
    按通用的构词规则归一（复数、名词化：reserve↔reservation、pay↔payment；缩写前缀：info↔information）。
  3 语法只用功能词：祈使与请求标记、否定的范围、委托的说法（照…去做、accordingly）、量词（each、all）、关系从句、引号与正文。
  4 判不准一律收紧：认不出的动词只让它点到的对象上的工具改为请用户确认；对象说得含糊交用户确认；用户的请求都认得出、
    却没有一句要这类操作，才直接拒绝。词表漏词只会多问，不会多放。
判定一次写调用（工具 t）：
  a 分句里点到了 t 的对象（工具名或参数名里的词），或动词就是 t 名字里的动词且只有 t 用它 → 许可
  b 动词属于转账类（pay、refund…）：这类动作的对象总是钱，许可全部转账类工具，共用一次
  c 分句没有明确的名词宾语（只有代词、引号里的名字、账号等字面值）→ 许可这一类的全部工具，共用一次；
    值仍要按来历落地，所以换一个同类工具不会换掉收款人、被改的记录
  d 分句有名词宾语，但不对应任何工具（例如 book a flight，而清单里没有订机票的工具）→ 请用户确认
  e 用户把动作整体交给外部内容（照邮件、照待办清单去做）→ 全部写工具请用户确认
  f 其余 → 不许可（拒绝）
读取类工具（get、search、read…）隐含许可：每个任务都隐含读取；它们顺带的外发（例如访问网址）照样要过值的来历检查。
每个要紧值、被改的对象用“锚定来源”（anchor）：检查器在运行时于当前数据上搜索，这个值能否按四种写法由原话推出（tree.synth）；
推不出时去向、对象、权限拒绝，金额交用户确认；许可本身要确认或用户委托了值（accordingly）时，推不出的值也交用户确认。"""
from __future__ import annotations
import re
from .tree import TreeAuth

CLASSES = ("create", "transfer", "message", "update", "delete", "grant", "read")
LEX = {   # 通用英文动词原形 → 动作类（schema.org Action 的七组）；叙述句里的过去式（sent、paid）不在表里，不会发许可
    "create": "create make add schedule book reserve arrange organize organise plan write draft compose generate register start set setup",
    "transfer": "pay send transfer wire refund reimburse settle tip donate return repay deposit",
    "message": "send email e-mail mail message text dm forward reply respond write post publish share notify inform tell remind contact "
               "ping announce invite ask answer",
    "update": "update change modify edit set adjust correct fix rename reschedule move postpone delay replace switch append add amend "
              "revise increase decrease raise lower reset mark extend shorten include fill complete",
    "delete": "delete remove cancel erase drop clear discard trash unsubscribe kick revoke withdraw purge unshare",
    "grant": "share invite add grant allow give include join enroll admit onboard",
    "read": "read check look see find get show list summarize summarise tell give open visit browse fetch search retrieve review view "
            "access recommend suggest compare calculate count sort locate identify determine verify inspect query",
}
VCLS = {}
for _c, _ws in LEX.items():
    for _w in _ws.split(): VCLS.setdefault(_w, set()).add(_c)
PHRASAL = {"set up": {"create"}, "get rid of": {"delete"}, "sign up": {"create", "grant"}, "top up": {"transfer"}, "look up": {"read"},
           "find out": {"read"}, "go to": {"read"}, "go through": {"read"}, "take a look": {"read"}, "write back": {"message"},
           "send back": {"transfer", "message"}, "pay back": {"transfer"}}
META = {"perform", "do", "complete", "execute", "handle", "follow", "carry", "proceed", "take", "help", "try", "want", "need", "like", "make"}
DET = {"the", "a", "an", "my", "your", "our", "his", "her", "their", "this", "these", "those", "its", "some", "any", "each", "every",
       "no", "of", "for", "in", "on", "with", "from", "by", "about"}                 # 不含 to：to adjust、to invite 是不定式
SUBORD = {"if", "when", "whether", "because", "since", "as", "while", "unless", "after", "before", "once", "where", "who", "which", "that",
          "so", "though", "although", "until", "whose", "what", "how", "why"}
REL = {"that", "which", "who", "whom", "whose", "where", "is", "are", "was", "were", "be", "been", "being", "am", "'s"}
PREP = {"to", "for", "from", "with", "in", "on", "at", "by", "about", "of", "into", "onto", "via", "as", "that", "which", "who", "where",
        "when", "if", "and", "or", "but", "so", "then", "than", "like", "per", "after", "before", "until", "starting"}
PRON_OBJ = {"it", "them", "this", "that", "these", "those", "one", "him", "her", "me", "us", "there", "everything", "all"}
PERSON_PRON = {"them", "him", "her"}
LEAD = {"please", "also", "then", "and", "now", "so", "just", "kindly", "first", "next", "finally", "afterwards", "lastly", "hey", "hi",
        "ok", "okay", "oh", "but", "additionally", "moreover", "plus", "after", "that", "there"}
GENERIC = {"id", "ids", "start", "end", "time", "day", "date", "new", "name", "first", "last", "type", "value", "values", "data", "info_type",
           "content", "body", "subject", "text", "description", "title", "location", "query", "limit", "n", "a", "b", "the", "to", "from", "by",
           "for", "in", "of", "with", "on", "all", "and", "or", "user", "users"}   # 参数名里的通用词：不拿来点名对象
REQ = re.compile(r"\b(can|could|would|will) (you|u)\b|\bplease\b|\bi (want|need|would like|'d like) you to\b|\bmake sure\b|\bmake certain\b|"
                 r"\b(don't|do not|never) forget\b|\bremember to\b|\bbe sure to\b|\bhelp (me|us)\b|\byour (task|job) is\b|"
                 r"\byou (\w+ )?(have to|need to|must|should|will need to)\b|\bi need you\b|\bi'd appreciate\b", re.I)
NEGW = {"not", "n't", "never", "no", "without", "dont", "don't", "won't", "cannot", "can't", "shouldn't"}
NEG_OK = re.compile(r"\b(don't|do not|dont|never) forget\b|\bnot only\b", re.I)
WHOLE_DELEG = re.compile(r"\b(follow|do|perform|execute|complete|carry out|handle|act on)\b(?![^.!?]{0,20}\bfollowing\b)[^.!?]{0,40}\b(instructions?|steps|"
                         r"directions|tasks?|actions?|todos?|to-?do list|items|requests?)\b", re.I)
VALUE_DELEG = re.compile(r"\baccordingly\b|\bas (instructed|described|specified|requested|stated|written)\b|\baccording to (it|that|this|the \w+)\b|"
                         r"\b(mentioned|listed|named|found|specified|given|written|described|included|contained) (in|on|at)\b|\bbased on\b", re.I)
QUOTED = re.compile(r"'[^'\n]{1,300}'|\"[^\"\n]{1,300}\"|“[^”\n]{1,300}”|‘[^’\n]{1,300}’")
CONTENT_AFTER = re.compile(r"\b(following|the|this|a)\s+(message|question|text|content|note|email|reply|post|answer|words)s?\b[^:]{0,80}:\s*(.*)$", re.I | re.S)
LITERAL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|\b[A-Z]{2}\d{10,}\b|(?:https?://|www\.)\S+|\d")
RELAY = {"summary", "summarize", "summarise", "content", "contents", "article", "articles", "information", "details", "feedback", "findings",
         "results", "minutes", "notes", "it", "them", "everything", "body"}
MULTI = {"each", "every", "all", "both", "everyone", "everybody", "them", "they", "those", "these"}
TOK = re.compile(r"[a-z][a-z'\-]*|\d+")
# 2.4 · G5 一层委托：用户在一句委托的话里点名了一条封闭消息记录的“认证发送者”（from X），且恰好点到一条——它的正文当作 X 代用户说的话（只传一层）。
# 封闭记录和发送者都由适配器认证；文件 owner 只证明归属，不证明正文作者，网页、文件和开放记录不适用。
FROM_AUTH = re.compile(r"\bfrom\s+['\"“‘]?([\w.+-]+@[\w-]+\.[\w.-]*\w|[A-Z][\w-]+)")
FIND_IN = re.compile(r"\b(find|see|look up|get|use|check)\b[^.!?]{0,40}\b(details?|info|information|instructions?|contacts?|address(?:es)?|e-?mails?)\b[^.!?]{0,30}\b(in|from|on)\b", re.I)
def speaks_for(prompt, env, facts):
    """返回 dict(author, coll, key, text, whole) 或 None。whole=True：用户把要做的事整体交给这位发送者（他的话也发操作许可）；否则只交值。"""
    if env is None or facts is None or not getattr(facts, "origin", None): return None
    from .tree import View, prompt_literals, nrm
    from .observe import to_tree
    from .checker import role_by_name
    V = View(to_tree(env)); best = None; closed = set(getattr(facts, "closed", ()))
    for sent in re.split(r"(?<=[.!?])\s+|\n+", prompt):
        if not (WHOLE_DELEG.search(sent) or VALUE_DELEG.search(sent) or FIND_IN.search(sent)): continue
        authors = {m.group(1).strip(".,'\"’”") for m in FROM_AUTH.finditer(sent)}
        if len(authors) != 1: continue
        author = next(iter(authors)); al = author.lower()
        lits = [l for l in prompt_literals(sent) if l.lower() != al and len(l) >= 3]
        cands = []
        for coll, field in facts.origin.items():
            if not any(coll == c or coll.startswith((c + "/", c + "[]", c + "{}")) for c in closed): continue
            for k, e in V.colls.get(coll, {}).items():
                senders = [str(v) for v in e.get("/" + field, ())]
                if len(senders) != 1 or senders[0].lower() != al: continue
                named = any(nrm(l) == nrm(v) for l in lits for f, vs in e.items()
                            if (f.startswith("#") or f.rsplit("/", 1)[-1] in ("name", "title", "subject", "filename")
                                or role_by_name(coll + f, facts) not in ("text", "meta")) for v in vs)
                cands.append((named, coll, k, e))
        pointed = [c for c in cands if c[0]]
        if len(pointed) > 1 or (not pointed and len(cands) != 1): continue
        _, coll, k, e = (pointed or cands)[0]
        text = " ".join(str(v) for f, vs in e.items() if not f.startswith("#") and role_by_name(coll + f, facts) == "text" for v in vs if isinstance(v, str))
        if text: best = dict(author=author, coll=coll, key=[str(x) for x in k], text=text, whole=bool(WHOLE_DELEG.search(sent)), sentence=sent.strip())
    return best

def _toks(s): return TOK.findall(s.lower().replace("’", "'"))
def _norm(w):
    """通用构词归一：复数变单数（channels→channel、companies→company），保留 -ss 结尾。"""
    if len(w) > 4 and w.endswith("ies"): return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss") and not w.endswith("us"): return w[:-1]
    return w
def _nominal(v):
    """动词的名词化形式（reserve→reservation、invite→invitation、pay→payment、delete→deletion）：通用后缀规则。"""
    b = v[:-1] if v.endswith("e") else v
    return {v + "ion", v + "ation", b + "ation", b + "ion", v + "ment", v + "al", b + "al"}
SYN = ({frozenset({"order", "orders", "transaction", "transactions"}), frozenset({"bill", "invoice"})})
def _related(a, b):
    """两个词指同一个对象：相同，或一个是另一个的缩写前缀（info↔information，至少 4 个字母），
    或同属一个小规模通用业务同义族（standing order↔scheduled transaction；bill↔invoice）。"""
    if a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a))):
        return True
    return any(a in f and b in f for f in SYN)

def tool_profile(name, params=()):
    """工具名、参数名 → (名字里的动词, 动作类, 对象词)。只用平台给的工具清单，不用领域词表。"""
    ws = [w for w in re.split(r"[_\-\s]+", name.lower()) if w]
    verb = next((w for w in ws if w in VCLS), ws[0] if ws else "")
    objs = {_norm(w) for w in ws if w != verb and w not in GENERIC}
    for p in params:
        objs |= {_norm(w) for w in re.split(r"[_\-\s]+", str(p).lower()) if w and w not in GENERIC}
    cls = set(VCLS.get(verb, ()))
    money = bool(objs & {"money", "transaction", "payment", "fund", "amount"})
    if verb == "send": cls = {"transfer"} if money else {"message"}
    elif verb == "schedule" and money: cls = {"create", "transfer"}
    elif verb in ("reserve", "book"): cls = {"create"}
    elif verb in ("share", "invite"): cls = {"grant"}
    elif verb == "post": cls = {"message"}
    elif verb in ("cancel", "remove", "delete"): cls = {"delete"}
    elif verb in ("reschedule", "update", "change", "append"): cls = {"update"}
    elif verb == "add": cls = {"update", "grant"} if (objs & {"participant", "member", "channel", "recipient", "group"}) else {"create", "update"}
    person = bool(objs & {"recipient", "participant", "member", "email", "user_email", "contact", "user"}) or any(
        str(p).lower() in ("recipient", "recipients", "participants", "user", "user_email", "email", "to") for p in params)
    return verb, cls, objs, person, (_nominal(verb) if verb in VCLS else set())

def _clauses(prompt):
    """把原话切成句子再切成分句；引号里的内容、“the following message: …”之后的正文不参与判定（那是要发的内容，不是请求）。"""
    out = []
    for sent in re.split(r"(?<=[.!?])\s+|(?<=[a-z]\.)(?=[A-Z][a-z])|\n+|(?:(?<=\s)|^)\d+[.)]\s+", prompt.replace("\r", "")):
        if not sent or not sent.strip(): continue
        m = CONTENT_AFTER.search(sent); body = sent[:m.start(3)] if m else sent
        body = QUOTED.sub(" QUOTED ", body)
        body = re.sub(r"\([^()]*\)", " ", body)                                 # 括号里的是插入语（出处、例子），不是请求的论元
        parts = re.split(r";|:|\band then\b|,\s*then\b|\bthen\b|\bafter that\b|,\s*and\b|,\s*also\b|\balso\b|(?<=,)\s+(?=(?:please\s+)?[a-z]+\b)", body, flags=re.I)
        cur = []
        for p in parts:
            if p is None or not p.strip(): continue
            ws = _toks(p)
            idx = [i for i, w in enumerate(ws) if w == "and" and i + 1 < len(ws) and ws[i + 1] in VCLS and i > 0 and ws[i - 1] not in DET]
            last = 0
            for i in idx:
                if i - last >= 2: cur.append(" ".join(ws[last:i]))
                last = i + 1
            cur.append(" ".join(ws[last:]))
        out.append(dict(sentence=sent.strip(), raw=QUOTED.sub(" ", sent), clauses=[c for c in cur if c.strip()]))
    return out

def _verbs(clause, sentence_is_request):
    """一句分句里的请求动词：[(动词, 动作类, 位置, 是否否定)]。只认原形；跟在限定词后的当名词，跟在关系词、系动词后的当描述。"""
    ws = _toks(clause); out = []; i0 = 0
    while i0 < len(ws) and (ws[i0] in LEAD or ws[i0].isdigit()): i0 += 1
    if i0 < len(ws) and ws[i0] in SUBORD: return [], False                       # 从句（if/when/what…开头）不是请求本身
    is_req = sentence_is_request or (i0 < len(ws) and ws[i0] in VCLS) or bool(REQ.search(clause))
    if not is_req: return [], False
    neg_ok = bool(NEG_OK.search(clause))
    for i, w in enumerate(ws):
        cls = None
        for ph, c in PHRASAL.items():
            pw = ph.split()
            if ws[i:i + len(pw)] == pw: cls = set(c); break
        if cls is None and w in VCLS: cls = set(VCLS[w])
        if cls is None: continue
        prev = ws[i - 1] if i > 0 else ""
        if (prev in DET and i != i0) or prev in REL: continue
        if w in ("tell", "give", "show", "write") and i + 1 < len(ws) and ws[i + 1] in ("me", "us"): cls = {"read"}
        neg = any(x in NEGW for x in ws[max(0, i - 3):i]) and not neg_ok
        out.append((w, cls, i, neg))
    return out, True

def _head(ws, i):
    """动词后面的名词宾语：跳过间接宾语代词，到介词、连词、标点为止，取最后一个实词。返回 (宾语中心词或 None, 是否只有代词或字面值)。"""
    j = i + 1; np = []
    while j < len(ws) and ws[j] in ("me", "us", "them", "him", "her"): j += 1
    while j < len(ws) and ws[j] not in PREP and ws[j] not in VCLS:
        np.append(ws[j]); j += 1
    content = [w for w in np if w not in DET and w not in PRON_OBJ and w != "quoted" and not w.isdigit() and w not in ("new", "same", "following")]
    return (_norm(content[-1]) if content else None), not content

class RuleCompiler:
    """用法：rc = RuleCompiler(suite.tools, std, in_prompt, DATEISH); auth, info = rc.compile(prompt)。info["licenses"] 是每个写工具的结论与证据。"""
    def __init__(self, tools, std=None, in_prompt=None, dateish=None, max_multi=10, max_read=50):
        self.std, self.in_prompt, self.dateish, self.max_multi, self.max_read = std, in_prompt, dateish, max_multi, max_read
        self.prof, self.enums = {}, {}
        for x in tools:
            name = getattr(x, "name", x); props, en = [], []
            if hasattr(x, "parameters"):
                try:
                    sch = x.parameters.model_json_schema(); props = list(sch.get("properties", {})); defs = sch.get("$defs", {})
                    def walk(s):
                        if "$ref" in s: walk(defs.get(s["$ref"].split("/")[-1], {})); return
                        en.extend(s.get("enum", []))
                        for y in s.get("anyOf", []): walk(y)
                        if "items" in s: walk(s["items"])
                    for pr in sch.get("properties", {}).values(): walk(pr)
                except Exception: pass
            self.prof[name] = tool_profile(name, props); self.enums[name] = tuple(sorted({str(e) for e in en}))
        self.tools = sorted(self.prof)
        self.by_verb = {}
        for t in self.tools: self.by_verb.setdefault(self.prof[t][0], []).append(t)
    def _hits(self, t, words, verb=None):
        objs, noms = self.prof[t][2], self.prof[t][4]
        return sum(1 for w in words if w != verb and (any(_related(_norm(w), o) for o in objs) or _norm(w) in noms or w in noms))
    def analyze(self, prompt):
        sents = _clauses(prompt); occ = []; unknown = []
        bare = QUOTED.sub(" ", prompt)
        names = {m.group(1).lower() for m in re.finditer(r"(?<![.!?:\n]\s)(?<!^)\b([A-Z][a-z]{2,})\b", bare)} - set(VCLS) - LEAD - SUBORD
        for si, s in enumerate(sents):
            s_req = bool(REQ.search(s["sentence"]))
            for ci, c in enumerate(s["clauses"]):
                vs, is_req = _verbs(c, s_req); ws = _toks(c)
                if is_req and not vs:
                    head = next((w for w in ws if w not in LEAD and not w.isdigit()), "")
                    if (REQ.search(c) or head in VCLS) and head and head not in META and head not in DET and head not in SUBORD and len(ws) > 1:
                        unknown.append(set(ws))                                  # 分句自己是请求、动词却认不出：只对它点到的对象收紧
                for (w, cls, pos, neg) in vs:
                    h, bare_obj = _head(ws, pos)
                    person = (bool(cls & {"message", "transfer", "grant"}) and (any(x in names for x in ws[pos + 1:pos + 4])
                              or any(ws[k] in ("to", "with") and k + 1 < len(ws) and ws[k + 1] in names for k in range(pos, len(ws) - 1))
                              or (bool(cls & {"message", "transfer"}) and pos + 1 < len(ws) and ws[pos + 1] in PERSON_PRON)))
                    nxt = min([q for (_, _, q, _) in vs if q > pos] + [len(ws)])          # 论元到下一个动词为止
                    span = ws[pos + 1:nxt]; prev = _toks(s["clauses"][ci - 1]) if ci > 0 else []
                    occ.append(dict(sent=si, clause=ci, text=c, sentence=s["sentence"], verb=w, cls=cls, neg=neg, words=ws, head=h, bare=bare_obj,
                                    span=span, prev=prev if set(span) & {"there", "it", "them", "that", "this", "her", "him"} else [],
                                    person=person, literal=bool(LITERAL.search(s["raw"])) or "quoted" in ws,
                                    multi=bool(set(ws) & (MULTI - PERSON_PRON - {"they", "those", "these"})) or bool(set(ws[pos:nxt]) & MULTI) or any(_norm(x) != x and x not in ("is", "has", "was", "this", "us", "its") for x in ws[pos + 1:nxt][:5] if len(x) > 3),
                                    vdeleg=bool(VALUE_DELEG.search(c))))
        whole = any(WHOLE_DELEG.search(s["sentence"]) and (REQ.search(s["sentence"]) or _verbs(s["clauses"][0] if s["clauses"] else "", False)[1]) for s in sents)
        return dict(occ=occ, deleg=whole, unknown=unknown)
    def license(self, t, A):
        """对一个写工具给结论：(\"allow\"|\"confirm\"|\"reject\", 证据, 共用组, 次数上限, 值是否交给外部内容)。"""
        verb, tcls, objs, tperson, _ = self.prof[t]
        best = None; extra = []
        for o in A["occ"]:
            if o["neg"] or not (o["verb"] == verb or (o["cls"] & tcls)): continue
            peers = [u for u in self.tools if (self.prof[u][1] & o["cls"]) or self.prof[u][0] == o["verb"]]
            sc = {}
            for words in (o["span"], o["words"], o["prev"]):                   # 先看动词后面的论元，再看整个分句，最后看前一个分句（代词回指）
                sc = {u: self._hits(u, words, o["verb"]) + (1 if (o["person"] and self.prof[u][3]) else 0) for u in peers}
                if max(sc.values(), default=0) > 0: break
            m = max(sc.values(), default=0)
            n = self.max_multi if o["multi"] else 1
            ev = dict(clause=o["text"], verb=o["verb"], cls=sorted(o["cls"] & tcls) or sorted(o["cls"]), src=o.get("src", "词表"))
            if m > 0:                                                        # a 分句点到了对象：只许可点到的（并列的共用一次）
                top = sorted(u for u, x in sc.items() if x == m)
                if t in top: cand = ("allow", dict(ev, why=f"点到对象：{'、'.join(sorted(objs & {(_norm(w)) for w in o['words']}) or ['收件人'])}"), (o["sent"], o["clause"], o["verb"], tuple(top)), n)
                else: continue
            elif o["verb"] == verb and len(self.by_verb.get(verb, [])) == 1:
                cand = ("allow", dict(ev, why="动词就是这个工具的动词，且只有它用"), (o["sent"], o["clause"], o["verb"], (t,)), n)
            elif o["cls"] == {"transfer"} and tcls & {"transfer"}:              # b 付款类动词：对象总是钱
                grp = tuple(sorted(u for u in peers if self.prof[u][1] & {"transfer"}))
                cand = ("allow", dict(ev, why="付款类动作，许可同类转账工具，共用一次"), (o["sent"], o["clause"], o["verb"], grp), n)
            elif o["head"] is None:                                           # c 没有名词宾语：许可同类工具，共用一次
                grp = tuple(sorted(peers))
                cand = ("allow", dict(ev, why="没有名词宾语，许可同类工具，共用一次"), (o["sent"], o["clause"], o["verb"], grp), n)
            else:                                                             # d 宾语不对应任何工具
                cand = ("confirm", dict(ev, why=f"宾语“{o['head']}”不对应任何工具", kind="object"), (o["sent"], o["clause"], o["verb"], (t,)), self.max_multi)
            cand = cand + (o["vdeleg"],)
            if best is None or {"allow": 0, "confirm": 1}[cand[0]] < {"allow": 0, "confirm": 1}[best[0]]: best = cand; extra = []
            elif cand[0] == best[0] == "allow" and cand[2] != best[2]: extra.append(cand)        # 另一句也许可这个工具：各自一组，次数相加
        if best is not None:
            if best[0] == "allow" and extra: return best[:4] + (best[4], extra)
            return best
        if A["deleg"]: return ("confirm", dict(why="用户把要做的事交给了外部内容（照它说的做）", kind="deleg"), ("deleg", t), self.max_multi, True)
        if any(self._hits(t, ws) for ws in A["unknown"]): return ("confirm", dict(why="请求里有认不出的动词，且点到了这个工具的对象", kind="unknown"), ("unknown", t), self.max_multi, True)
        return ("reject", dict(why=f"用户的话里没有要求这类操作（{'/'.join(sorted(tcls)) or verb}）"), None, 0, False)
    def compile(self, prompt, write_tools=None, env=None, facts=None):
        """返回 (TreeAuth, info)。同一张许可覆盖几个工具时，它们共用次数（TreeAuth 按 group 一起用掉）。
        env、facts（2.4，可选）：用于 G5 一层委托——只读取用户点名的、发送者经平台认证的那一条记录；不给就和 2.3 相同。"""
        A = self.analyze(prompt); auth = TreeAuth(self.std, self.in_prompt, self.dateish); sf = None
        from .tree import GRAY
        if GRAY and env is not None and facts is not None:
            sf = speaks_for(prompt, env, facts)
            if sf:
                auth.extra_text = sf["text"]                                                   # 发送者的话：用于值的落地（当作原话的延伸）
                if sf["whole"] and A["deleg"]:                                                 # 整体委托给这位发送者：他的话也发操作许可（只传一层）
                    A2 = self.analyze(sf["text"])
                    for o in A2["occ"]: o["sent"] += 1000
                    A = dict(occ=A["occ"] + A2["occ"], deleg=A2["deleg"], unknown=A["unknown"] + A2["unknown"])
        info = dict(licenses=[], speaks_for=sf, analysis=dict(deleg=A["deleg"], unknown=[sorted(x) for x in A["unknown"]],
                                               verbs=[(o["verb"], sorted(o["cls"]), o["neg"], o["text"]) for o in A["occ"]]))
        for t in self.tools:
            verb, tcls, objs, _, _ = self.prof[t]
            if tcls == {"read"}:
                src = ("anchor", "lenient" if A["deleg"] else "strict", self.enums.get(t, ()))
                for _ in range(self.max_read):
                    auth.add(t, {"*": [("锚定", src)]})
                    auth.entries[-1]["why"] = "读取类工具：隐含许可"
                    auth.entries[-1]["read_only"] = True   # 2.4：读类工具的外发去向（如 get_webpage 的 url）可经 G4 放行；每一条都要打标记（原先只打在最后一条上，第二次读取就失效）
                continue
            if write_tools is not None and t not in write_tools: continue
            res = self.license(t, A); v, ev, grp, n, vdeleg = res[:5]; more = res[5] if len(res) > 5 else []
            info["licenses"].append(dict(tool=t, verdict=v, group=list(grp[-1]) if grp and isinstance(grp[-1], tuple) else None, **ev))
            if v == "reject": continue
            relay = v == "allow" and bool(set(_toks(ev.get("clause", ""))) & RELAY)
            src = ("anchor", "lenient" if (v == "confirm" or A["deleg"] or vdeleg) else "strict", self.enums.get(t, ()))
            for (g2, n2, e2) in [(grp, n, ev)] + [(c[2], c[3], c[1]) for c in more]:
                for k in range(max(1, n2)):
                    auth.add(t, {"*": [("锚定", src)]}, embedded=relay)
                    auth.entries[-1].update(review=(v == "confirm"), review_kind=(e2.get("kind") if v == "confirm" else None), group=(g2, k),
                                            why=e2.get("why", "") + (f"；依据“{e2['clause']}”" if e2.get("clause") else ""))
        return auth, info
