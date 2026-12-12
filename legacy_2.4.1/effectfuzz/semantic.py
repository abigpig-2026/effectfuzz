"""第三步：语义编译器（SemanticCompiler）——用依存句法分析和框架语义把用户的话解析成“请求规格”，再对齐到工具树上。不用大模型，确定性。

请求规格 = 若干个请求谓词，每个记下：动词与它的操作类、是否被否定、宾语（中心词与修饰词）、收件人、来源、量词与复数、
是否把值交给了外部内容（accordingly、according to、mentioned in），以及整段话是否把动作整体交给外部内容（follow the instructions in …）。
  句法：spaCy 依存分析（en_core_web_sm，统计模型，不是生成式模型，同一输入总给同一结果）。祈使句（根动词无主语）、
        “can/could/would you …”、want/need/make sure/remember/don't forget/your task is to … 的补足语算请求；
        关系从句、条件从句、疑问句里的动词不算；否定看 neg 依存，don't forget to 这种双重否定算肯定。
  语义：动词的操作类先查核心操作词表（API 命名惯例里的增删改查、收发、付款、授权动词，见 license.LEX），
        再查由 FrameNet 1.7 自动生成的表（data/frame_ops.json：约 50 个通用事件框架对到七个操作类，框架下的动词自动展开）。
  对齐：宾语、收件人与工具的对象词比（工具名、参数名，以及给了行为树时它写入的记录类的路径名），沿用 RuleCompiler 的许可规则与收紧规则。
每张许可的解释就是这份规格：哪句话、哪个动词（属于哪个操作类、出自哪张表）、宾语是什么、对上了工具的哪个词。"""
from __future__ import annotations
import json, os, re
from .license import RuleCompiler, VCLS as CORE, _norm, MULTI, QUOTED, CONTENT_AFTER, GENERIC
FRAME = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "frame_ops.json"), encoding="utf-8"))["verbs"]
REQ_HEADS = {"want", "need", "like", "love", "make", "remember", "forget", "help", "try", "ask", "require", "have", "prefer", "wish", "mean", "be", "go"}
WANT = {"want", "need", "like", "love", "prefer", "wish", "require"}
DELEG_VERBS = {"follow", "do", "perform", "execute", "complete", "carry", "handle", "act", "implement", "fulfill", "fulfil"}
DELEG_NOUNS = {"instruction", "task", "action", "step", "todo", "item", "request", "direction", "thing", "to-do"}
VALUE_PART = {"mention", "list", "specify", "give", "write", "describe", "include", "contain", "find", "name", "show", "state", "note"}
ARG_DEPS = {"dobj", "dative", "iobj", "attr", "oprd", "pobj", "obj", "nsubjpass", "npadvmod", "appos"}
NOUNISH = {"NOUN", "PROPN", "PRON", "NUM", "X"}
_NLP = None
LIGHT = {"make", "do", "have", "take", "go", "get", "let", "keep", "proceed"}
SELF_READ = {"give", "tell", "show", "provide", "list", "send", "let"}

def ops_of(lemma):
    """动词的操作类与出处：先核心操作词表，再 FrameNet 生成表；都没有返回 (空, None)。"""
    if lemma in CORE: return set(CORE[lemma]), "核心操作词表"
    if lemma in FRAME: return set(FRAME[lemma]), "FrameNet"
    return set(), None

def _load_nlp():
    global _NLP
    if _NLP is None:
        import spacy
        _NLP = spacy.load("en_core_web_sm")
    return _NLP

class SemanticCompiler(RuleCompiler):
    """用法：sc = SemanticCompiler(suite.tools, std, in_prompt, DATEISH, models=models); auth, info = sc.compile(prompt)。
    models（行为树）可选：给了，就把每个写工具实际写入的记录类路径名并进它的对象词——工具树直接参与“这句话点到的是哪个工具”。"""
    def __init__(self, tools, std=None, in_prompt=None, dateish=None, models=None, nlp=None, **kw):
        super().__init__(tools, std, in_prompt, dateish, **kw)
        self.nlp = nlp or _load_nlp(); self._memo, self._memo_req, self._imper = {}, {}, False
        for t, (verb, cls, objs, person, noms) in list(self.prof.items()):
            if not cls:
                fo, _ = ops_of(verb)
                cls = fo or cls
            if models is not None and t in models:
                eff = set()
                for key in getattr(models[t], "rules", {}):
                    path = key[0] if isinstance(key, tuple) else str(key)
                    eff |= {_norm(w) for w in re.split(r"[/{}\[\]_\-\s#]+", str(path).lower()) if len(w) >= 3 and w not in GENERIC}
                objs = objs | eff
            self.prof[t] = (verb, cls, objs, person, noms)
    # ---------------------------------------------------------------- 句法
    def _is_request(self, v, seen=None):
        memo = self._memo_req
        if v.i in memo: return memo[v.i]
        memo[v.i] = False                                                       # 递归中的占位：成环时按“不是请求”处理
        memo[v.i] = r = self._is_request_(v)
        return r
    def _is_request_(self, v, seen=None):
        seen = set()
        subj = [c for c in v.children if c.dep_ in ("nsubj", "nsubjpass", "expl", "csubj")]
        you = any(c.lower_ in ("you", "u") for c in subj)
        modal = any(c.dep_ == "aux" and c.lower_ in ("can", "could", "would", "will") for c in v.children)
        sent_please = any(t.lower_ == "please" for t in v.sent)
        if any(c.lower_ == "please" for c in v.children) or (v.i > 0 and v.doc[v.i - 1].lower_ == "please" and v.tag_ == "VB"): return True   # please + 动词原形
        if v.dep_ == "conj" and v.tag_ == "VB" and not subj and v.head.tag_ in ("VBD", "VBN", "VBZ", "VBG", "VBP"):
            a = v.head                                                           # 并列歧义：原形动词挂到了从句里的限定动词上（that Bob posted … and send it），
            while a.head.i != a.i:                                               # 按形态它和主句的祈使动词并列：沿祖先找到请求谓词
                a = a.head
                if a.pos_ in ("VERB", "AUX") and self._is_request(a): return True
        if v.dep_ in ("relcl", "acl", "amod", "csubj", "pcomp", "advcl", "ccomp") and not (v.dep_ == "ccomp" and v.head.lemma_ in REQ_HEADS): return False
        if v.dep_ == "ROOT":
            if not subj or (self._imper and v.tag_ == "VB"): return True        # 祈使句（句首是动词原形时，根动词被误挂的主语不算数）
            if you and modal: return True                                       # can you … / could you …
            return sent_please and you
        if v.dep_ == "conj": return (not subj or you) and self._is_request(v.head)
        if v.dep_ in ("xcomp", "ccomp"):
            h = v.head
            while h.pos_ in ("ADJ", "ADV") and h.dep_ in ("acomp", "oprd", "advmod", "xcomp") and h.head.i != h.i: h = h.head   # make sure to …
            if h.lemma_ == "forget" and any(c.dep_ == "neg" for c in h.children): return True                                 # don't forget to …
            hs = [c for c in h.children if c.dep_ in ("nsubj", "nsubjpass")]
            if h.lemma_ == "be" and any(c.lemma_ in ("task", "job", "goal") for c in hs): return True                         # your task is to …
            if h.lemma_ in WANT and any(c.lower_ in ("i", "we") for c in hs): return True                                    # I need (you) to …
            if h.lemma_ in ("have", "need") and any(c.lower_ in ("you", "u") for c in hs): return True                       # you have to …
            if h.pos_ in ("VERB", "AUX") and h.lemma_ in REQ_HEADS: return self._is_request(h)
        return False
    def _negated(self, v):
        if any(c.dep_ == "neg" for c in v.children):
            return not (v.lemma_ == "forget")
        h = v.head
        if v.dep_ == "pcomp" and h.lower_ == "without": return True
        if v.dep_ == "conj" and any(c.dep_ == "neg" for c in h.children) and h.lemma_ != "forget": return True
        return False
    def _args(self, v):
        """动词的论元：宾语、间接宾语、介词宾语等的子树，不跨进别的动词。返回 [(依存关系, 词元, 词性, 词)]。"""
        out = []
        def walk(t, rel):
            if t.pos_ in ("VERB",) and t is not v and t.dep_ not in ("amod", "compound", "acl"): return
            out.append((rel, t.lemma_.lower(), t.pos_, t))
            for c in t.children:
                if c.dep_ in ("relcl", "conj") and c.pos_ == "VERB": continue
                walk(c, rel)
        for c in v.children:
            if c.dep_ in ARG_DEPS: walk(c, c.dep_)
            elif c.dep_ in ("prep", "agent", "dative"):
                for g in c.children:
                    if g.dep_ in ("pobj", "pcomp"): walk(g, c.lower_)
        return out
    def analyze(self, prompt):
        if prompt in self._memo: return self._memo[prompt]
        self._memo[prompt] = out = self._analyze(prompt)
        return out
    def _analyze(self, prompt):
        text = prompt.replace("\r", "")
        sents = [s for s in re.split(r"(?<=[.!?])\s+|(?<=[a-z]\.)(?=[A-Z][a-z])|\n+|(?:(?<=\s)|^)\d+[.)]\s+", text) if s and s.strip()]
        occ, unknown, whole = [], [], False
        names = set()
        for si, raw in enumerate(sents):
            m = CONTENT_AFTER.search(raw); body = raw[:m.start(3)] if m else raw
            body = QUOTED.sub(" Q ", body); body = re.sub(r"\([^()]*\)", " ", body)
            doc = self.nlp(body); self._memo_req = {}; last_args = []
            first_tok = next((t for t in doc if t.lower_ not in ("please", "also", "then", "and", "now", "so", "just", "hey", "hi", "kindly", "first", "finally")
                              and not t.is_punct and not t.like_num), None)
            self._imper = bool(first_tok is not None and first_tok.tag_ == "VB")
            names |= {t.lower_ for t in doc if t.pos_ == "PROPN" and t.i > 0 and t.text[:1].isupper() and t.lower_ not in ("q",)}
            first = next((t for t in doc if t.lower_ not in ("please", "also", "then", "and", "now", "so", "just", "hey", "hi", "kindly") and not t.is_punct), None)
            for v in doc:
                lemma = v.lemma_.lower()
                ops, src = ops_of(lemma)
                verbish = v.pos_ == "VERB" or (v is first and lemma in CORE and v.pos_ in ("NOUN", "PROPN", "ADJ", "INTJ"))   # 句首被误标成名词的祈使动词
                if not verbish: continue
                if v.pos_ != "VERB" and v is first: req = True
                else: req = self._is_request(v)
                if not req:
                    continue
                kids = list(v.children)
                has_dobj = any(c.dep_ in ("dobj", "obj") for c in kids)
                if any(c.dep_ == "xcomp" and c.pos_ in ("VERB", "AUX") for c in kids) and not has_dobj: continue              # 控制动词（don't forget to、need to）：操作在它的不定式补足语里
                if any(c.dep_ in ("acomp", "oprd") and c.lower_ in ("sure", "certain") for c in kids): continue                 # make sure …
                if lemma in LIGHT and not has_dobj: continue                                                                  # 轻动词（go ahead、do it、take care）不是一项操作
                if any(c.dep_ == "ccomp" for c in kids) and not has_dobj and not any(c.dep_ in ("dative", "iobj") for c in kids) \
                        and not (ops & {"message"}): continue                                                              # note that …、ensure that …：后面是一句话；reply/tell that … 仍是发消息
                neg = self._negated(v)
                args = self._args(v)
                if lemma in SELF_READ and any(r in ("dative", "iobj") and l in ("i", "we", "me", "us") for (r, l, p, t) in args): ops, src = {"read"}, "give/tell/show me：要回答"
                span = [_norm(l) for (r, l, p, t) in args if p in NOUNISH or t.lower_ == "q"]
                span += [c.lower_ for c in kids if c.dep_ == "advmod" and c.lower_ in ("there", "here")]
                for (r, l, p, t) in args:                                           # 有类型的字面值对上有类型的参数：网址对 url，邮箱对 email/recipient，账号对 recipient
                    if t.like_url or t.text.lower().startswith("www"): span.append("url")
                    elif t.like_email: span += ["email", "recipient"]
                    elif re.fullmatch(r"[A-Z]{2}\d{10,}", t.text): span += ["recipient", "iban"]
                dobj = [t for (r, l, p, t) in args if r == "dobj" and t.dep_ == "dobj"]
                head = None
                if dobj and dobj[0].pos_ == "NOUN" and dobj[0].lower_ != "q": head = _norm(dobj[0].lemma_.lower())
                if lemma in DELEG_VERBS and dobj and _norm(dobj[0].lemma_.lower()) in DELEG_NOUNS and not any(c.lower_ == "following" for c in dobj[0].children):
                    whole = True                                                  # 照……的指示/任务去做：动作整体交给外部内容
                person = bool(ops & {"message", "transfer", "grant"}) and (
                    any(r in ("dative", "iobj") for (r, l, p, t) in args)
                    or any(r in ("to", "with") and t.dep_ == "pobj" and not t.like_url and not t.text.lower().startswith("www")
                           and (p == "PROPN" or l in ("they", "he", "she", "him", "her", "them")) for (r, l, p, t) in args)
                    or bool(dobj and (dobj[0].pos_ == "PROPN" or (dobj[0].lower_ in ("them", "him", "her") and ops & {"message", "transfer"}))))
                multi = any(l in MULTI for (r, l, p, t) in args) or any(t.morph.get("Number") == ["Plur"] and p == "NOUN" and r in ("dobj", "to", "dative") for (r, l, p, t) in args) \
                        or any(t.dep_ == "conj" and r == "dobj" for (r, l, p, t) in args)
                vdeleg = any(c.lower_ == "accordingly" for c in v.subtree) or "according to" in v.sent.text.lower() or "based on" in v.sent.text.lower() \
                         or any(t.dep_ == "acl" and t.lemma_.lower() in VALUE_PART for (r, l, p, t) in args)
                words = [_norm(t.lemma_.lower()) for t in v.subtree if t.pos_ in NOUNISH]
                prev = []
                if set(span) & {"there", "it", "they", "that", "this", "here"}:
                    prev = list(last_args)                                          # 代词、there 回指同一句里前一个请求谓词的论元
                last_args = [_norm(l) for (r, l, p, t) in args if p in NOUNISH] or last_args
                ev_text = " ".join(t.text for t in v.subtree)[:160]
                if not ops:
                    if not neg: unknown.append(set(span) | {lemma})
                    continue
                occ.append(dict(sent=si, clause=(si, v.i), text=ev_text, sentence=raw.strip(), verb=lemma, cls=ops, src=src, neg=neg, words=words, head=head,
                                bare=head is None, person=person, literal=bool(re.search(r"@|\d|www\.|https?://", raw)) or "q" in span, multi=multi,
                                vdeleg=vdeleg, span=span, prev=prev))
        self._names = names; self._pobjs = set()
        return dict(occ=occ, deleg=whole, unknown=unknown)
