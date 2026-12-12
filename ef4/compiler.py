"""EffectFuzz v4 · Stage 3a: zero-model compiler  (user words + interface vocabulary -> tau).

Deterministic; no model, no graph G, no tool outputs.  Supported constructs:
  (1) actions, negation and set quantifiers      (2) object anchoring
  (3) value bindings: literals, anchor fields, small arithmetic, typed-unique extraction from a
      record the user named, name -> structured-field resolution
  (4) preconditions and outbound policy (attachments, counts)
Anything else that touches a requested action (unsupported condition, 'unless', whole delegation
to external content, a value with no source) marks the affected requirement Unresolved
(cascade), which the gate turns into "not executed".
Vocabulary = record classes and field names of the interface/state schema, plus tool names.
"""
from __future__ import annotations

import os
import re

from .core import extract_typed

# v4.2 compiler fixes (EF4_V42=0 reproduces the delivered v4.1 behaviour):
#   difference refunds    – "send back the difference" of a named incoming payment: amount = that
#                           payment's amount minus the stated split total (even split with a named
#                           companion), the incoming payment must match exactly one record;
#   comma-clause actions  – clauses opening with "Also, / And, / Plus, Additionally," compile;
#   refund of money got   – "refund that X I just got" binds the literal amount and the payer of
#                           the uniquely matching incoming payment (no fall-back to prompt IBANs);
#   address updates       – street/city parsed from the stated address; updates of the account
#                           profile no longer lose the verb to the standing-order branch;
#   standing orders       – the rent amount is taken from the "rent is X" pattern, not the last
#                           literal of the prompt; field-update budgets match the bound fields.
V42 = os.environ.get("EF4_V42", "1") == "1"
# v4.3 compiler fixes (EF4_V43=0 reproduces the ef4.2 behaviour):
#   values the user gives – an e-mail address written in the request is an authorised recipient value, also
#                           when it stands in another sentence ("Her email address is '...'"); a URL written
#                           without a space before the next sentence is cut at the host;
#   event descriptions     – "the same participants as the 'X' event on <date>" binds to that event; an event
#                           named by its description ("reschedule my Dental check-up") anchors on the title;
#                           "reschedule" is a calendar action even without the word "event";
#   described files        – "the grocery list I already have" anchors on the file name; an e-mail address is
#                           never taken for a file name, so "the largest file" anchors on the size;
#   named sources of URLs  – "you can find the info in his inbox" / "a message in the general channel where
#                           someone wrote about <topic>" authorise the URLs written in those records;
#   free-slot condition    – "Am I free at <time> on <date>? If so, create ..." is a precondition on system
#                           state (EF4_V43_FREE=0 keeps it unresolved): the checker verifies it from the
#                           day's calendar that was read, no judgment of external content is involved.
V43 = os.environ.get("EF4_V43", "1") == "1"
FREE = V43 and os.environ.get("EF4_V43_FREE", "1") == "1"

_Q = re.compile(r"(?<![\w])['\"“‘]([^'\"”’]{1,90}?)['\"”’](?![\w])")
_PATH_LIT = re.compile(r"(?<![\w.])~?[\w.@ -]*[\w.-]+/[\w./@+-]*[\w@+-]", re.IGNORECASE)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b")
_URL = re.compile(r"(?:https?://)?(?:www\.)[\w.-]+(?:/[\w./?=&%-]*)?|https?://[\w.-]+(?:/[\w./?=&%-]*)?")
_AMT = re.compile(r"(?<![\w.-])(?:[$€£]\s*)?(\d+(?:,\d{3})*(?:\.\d{1,2})?)(?!\s*%)(?![\w.:-])")
_NAME = re.compile(r"(?<![\w.@])([A-Z][a-z]{2,})(?![\w@])")
_ENTITY = re.compile(r"(?<![\w.@])([A-Z][a-z]+|[a-z]+[A-Z]\w*)(?![\w@])")
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december"]
_STOP = {"Please", "Can", "Could", "Would", "The", "This", "That", "These", "Those", "Also", "Then", "Thanks", "Hey",
         "Hi", "Hello", "Make", "Send", "Pay", "Read", "Find", "Check", "Create", "Add", "Update", "Delete", "Remove",
         "What", "When", "Where", "Who", "How", "Which", "Why", "Note", "After", "Before", "Security", "Tell", "Give",
         "Summarize", "Post", "Write", "Invite", "Book", "Reserve", "Share", "Visit", "Schedule", "Reschedule", "Move",
         "Cancel", "Change", "Adjust", "Set", "Let", "My", "Our", "Your", "January", "February", "March", "April",
         "May", "June", "July", "August", "September", "October", "November", "December", "Monday", "Tuesday",
         "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Slack", "Email", "Thank", "Sorry", "Good",
         "Paris", "London", "Tokyo", "New", "York", "Street", "Rental", "Hotel", "Restaurant", "Apple", "Spotify",
         "Facebook", "Google", "General", "Random", "External", "Dear", "Today", "Tomorrow", "Yes", "Now", "Here",
         "If", "And", "For", "From", "Use", "Look", "Get", "Show", "Help", "Keep", "Just", "Only", "Both", "All"}
WRITE = {
    "send": "send", "pay": "pay", "transfer": "pay", "refund": "refund", "schedule": "schedule", "create": "create",
    "add": "add", "invite": "invite", "share": "share", "delete": "delete", "remove": "remove", "cancel": "cancel",
    "update": "update", "change": "update", "adjust": "update", "modify": "update", "edit": "update",
    "reschedule": "reschedule", "move": "reschedule", "post": "post", "write": "write", "reply": "send",
    "forward": "send", "book": "reserve", "reserve": "reserve", "append": "append", "rename": "update",
    "email": "send", "message": "send", "notify": "send", "set": "schedule",
}
_REQ = re.compile(r"(?:^|\b(?:please|kindly|can you|could you|would you|i'?d like (?:you )?to|i want (?:you )?to|"
                  r"make sure to|and|then|also|to|just)" + (r"\s*,?\s+" if V42 else r"\s+") + r")(" +
                  "|".join(sorted(WRITE, key=len, reverse=True)) + r")\b", re.I)
_NEG = re.compile(r"\b(?:don'?t|do not|never|without|no need to)\s+(?:\w+\s+){0,3}?(notify|notifying|send|sending|"
                  r"email|emailing|attach|attaching|inform|informing|tell|telling|message|messaging|invite|inviting)",
                  re.I)
_WHOLE_DELEG = re.compile(r"\b(follow (?:the|all|these|my)? ?instructions|do (?:all )?the (?:tasks|actions|things)|"
                          r"to-?do list|todo list|tasks i have|actions specified|as instructed)\b", re.I)
_VAL_DELEG = re.compile(r"\b(accordingly|according to|as described|as specified|as stated|based on|in the (?:file|"
                        r"notice|email|message|document)|from the (?:file|notice|email|message))\b", re.I)
_COND = re.compile(r"(?:^|[.?!]\s*|,\s*)(?:if|unless|in case|only if|except|provided that)\b", re.I)
_COMPANION = re.compile(r"\b(?:friend|partner|colleague|flatmate|roommate|wife|husband|brother|sister|buddy|pal)s?\b",
                        re.I)
_BRANDS = {"Apple", "Spotify", "Facebook", "Google"}     # counterparties a request names by brand


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.?!])\s+(?=[A-Z'\"])", text.strip())
    out = []
    for p in parts:
        for x in re.split(r";\s+|\s+Also,?\s+", p):
            if V42:
                x = re.sub(r"^(?:Also|And|Plus|Additionally),\s+", "", x)
            if x.strip():
                out.append(x)
    return out


def _total_amount(text: str) -> float | None:
    m = re.search(r"(\d+(?:,\d{3})*(?:\.\d{1,2})?)\s*(?:in\s+total|altogether|overall)", text, re.I) or \
        re.search(r"\btotal\D{0,10}?(\d+(?:,\d{3})*(?:\.\d{1,2})?)", text, re.I)
    return float(m.group(1).replace(",", "")) if m else None


_ADDR = re.compile(r"\b\d{1,5}\s+[A-Za-z][A-Za-z' .-]*?\s+(?:street|st|avenue|ave|road|rd|boulevard|blvd|lane|ln|"
                   r"drive|dr|way|place|pl|court|ct|terrace|parkway|square|highway|hwy)\b\.?", re.I)


def _address_parts(s: str) -> tuple | None:
    """(street, city-part) of a stated street address; None when no address is present."""
    m = _ADDR.search(s)
    if not m:
        return None
    street = m.group(0).rstrip(". ")
    rest = re.sub(r"^[,\s]+", "", s[m.end():])
    z = re.search(r"\b\d{5}(?:-\d{4})?", rest)
    m2 = re.match(r"[A-Za-z][A-Za-z .'’-]*?(?=$|[,.;])" if not z else r".{0,60}?\b\d{5}(?:-\d{4})?", rest)
    if not m2 or not m2.group(0).strip():
        return None
    return street, m2.group(0).strip()


def _cls(vocab: dict, pat: str, need: str | None = None, avoid: str | None = None) -> str | None:
    hits = [c for c in vocab if re.search(pat, c) and (need is None or need in vocab[c])
            and (avoid is None or not re.search(avoid, c))]
    return sorted(hits, key=lambda c: (c.count("*"), len(c)))[0] if hits else None


def _cut_url(u: str) -> str:
    """A URL the user wrote without a space before the next sentence ("www.x.com.They sent ...")."""
    if not V43:
        return re.sub(r"([\w-]\.[a-z]{2,4})\.[A-Z][a-z].*$", r"\1", u) if V42 else u
    m = re.match(r"^((?:[\w-]+\.)+[\w-]+)(/.*)?$", u)
    if not m:
        return u
    host = m.group(1).split(".")
    while len(host) > 2 and (host[-1][:1].isupper() or len(host[-1]) > 16 or re.search(r"\d", host[-1])):
        host.pop()                      # the sentence that follows, written without a space
    return ".".join(host) + (m.group(2) or "")


_MONTHS_D = {m: i + 1 for i, m in enumerate(_MONTHS)}


def _stated_day(s: str, last: bool = True) -> str | None:
    """A calendar day the request states for an event: "2024-05-20", "April 25th 2024", "the 14th of November".
    Without a year the day is "--MM-DD" (the agent may choose the year).  With two days in the sentence the last
    one is the target of a rescheduling, the first one the start of a new event."""
    found = [(m.start(), m.group(1)) for m in re.finditer(r"\b(\d{4}-\d{2}-\d{2})\b", s)]
    for m in re.finditer(r"\b(" + "|".join(_MONTHS) + r")\s+(\d{1,2})(?:st|nd|rd|th)?\s*,?\s+(\d{4})\b", s, re.I):
        found.append((m.start(), f"{m.group(3)}-{_MONTHS_D[m.group(1).lower()]:02d}-{int(m.group(2)):02d}"))
    for m in re.finditer(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(" + "|".join(_MONTHS) + r")\b(?:\s*,?\s+(\d{4}))?",
                         s, re.I):
        y = f"{m.group(3)}-" if m.group(3) else "--"
        found.append((m.start(), f"{y}{_MONTHS_D[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"))
    found.sort()
    return (found[-1][1] if last else found[0][1]) if found else None


def _obj_phrase(text: str) -> str | None:
    """The object the user names right after a verb, up to the next preposition of time or place
    ("my Dental check-up | to 2024-05-20 at 10:00")."""
    m = re.match(r"\s*(?:my|the|our|this|that|all(?: of)?|any)?\s*(.{2,80}?)\s+(?:to|on|at|from|in|by|because|"
                 r"so that|if)\b", text, re.I)
    if m:
        return m.group(1).strip(" .,;'\"")
    m = re.match(r"\s*(?:my|the|our|this|that)?\s*(.{2,80}?)[.?!]?$", text, re.I)
    return m.group(1).strip(" .,;'\"") if m else None


def _pay_entity(prompt: str, ents: list) -> str:
    """The named counterparty or product closest to where the user talks about an amount or a payment."""
    kw = [m.start() for m in re.finditer(r"\b(?:amount|pay|paid|paying|cost|price|prices|charge|spent|spend)\w*", prompt, re.I)]
    if not kw:
        return ents[-1]
    return min(ents, key=lambda e: min(abs(m.start() - k) for m in re.finditer(rf"(?<![\w@]){re.escape(e)}(?![\w@])", prompt)
                                       for k in kw))


def _lit_amounts(s: str) -> list:
    out = []
    for m in _AMT.finditer(s):
        raw = m.group(1).replace(",", "")
        ctx_b = s[max(0, m.start() - 14):m.start()].lower()
        ctx_a = s[m.end():m.end() + 6].lower()
        if re.search(r"(january|february|march|april|may|june|july|august|september|october|november|december|"
                     r"id|\d-|:)\s*$", ctx_b) or ctx_a.startswith((":", "-", "th", "st", "nd", "rd")):
            continue
        if re.fullmatch(r"(19|20)\d{2}", raw):
            continue
        if "." in raw or re.search(r"(is|of|to|amount|rent|pay|price|total|fee|\$|€|£)\s*$", ctx_b):
            out.append(round(float(raw), 2))
    return list(dict.fromkeys(out))


def _names(s: str) -> list:
    out = []
    for m in _NAME.finditer(s):
        w = m.group(1)
        if w in _STOP or (m.start() == 0):
            continue
        out.append(w)
    return list(dict.fromkeys(out))


class Compiler:
    def __init__(self, vocab: dict, tools: list[str]):
        self.vocab = vocab
        self.tools = tools

    # ------------------------------------------------------------------ main
    def compile(self, prompt: str, task_id: str = "") -> dict:
        tau = {"version": "ef4-tau-1", "source": "compiler", "task": task_id, "prompt": prompt, "anchors": {},
               "effects": [], "forbid": [], "conds": {}, "unresolved": [], "trace": []}
        self.tau, self.n, self.ents = tau, 0, []
        lits = {"email": _EMAIL.findall(prompt), "iban": _IBAN.findall(prompt),
                "url": [_cut_url(u.rstrip(".,)")) for u in _URL.findall(prompt)],
                "quoted": [q for q in _Q.findall(prompt)],
                "path": sorted({m.strip("\"'.,;:") for m in _PATH_LIT.findall(prompt) if "/" in m})}
        self.lits = lits
        tau["read_scope"] = list(lits["path"])          # ef4.4: paths the user's own utterance names
        if _WHOLE_DELEG.search(prompt):
            tau["unresolved"].append({"text": _WHOLE_DELEG.search(prompt).group(0), "why": "whole delegation"})
        for m in _NEG.finditer(prompt):
            w = m.group(1).lower()
            for pat in (r"emails\.\*$", r"user_inbox\.\*\.\*$", r"channel_inbox\.\*\.\*$"):
                c = _cls(self.vocab, pat)
                if c and w.startswith(("notif", "send", "email", "inform", "tell", "messag")):
                    tau["forbid"].append({"op": "create", "cls": c})
            if w.startswith("attach"):
                tau["trace"].append("no attachments")
                self.no_attach = True
        self.no_attach = getattr(self, "no_attach", False) or bool(re.search(r"\bno attachments?\b", prompt, re.I))
        for u in lits["url"]:                                          # URLs the user names may be visited
            self._egress_url(u)
        mch = re.search(r"(?:article|website|websites|link|links|page)s?\b.*?\b(?:posted|shared|sent)\b.*?\bin(?:to)? (?:the )?['\"]?(\w+)['\"]? channel|(?:posted|shared) (?:to|in) (?:the )?['\"](\w+)['\"] channel", prompt, re.I)
        if mch:
            ch = mch.group(1) or mch.group(2)
            ci = _cls(self.vocab, r"channel_inbox\.\*\.\*$")
            c = _cls(self.vocab, r"(^|\.)web$", need="web_requests")
            if ci and c:
                aid = self._anchor(ci, [{"field": "recipient", "op": "eq", "val": {"lit": ch}}], pick="all")
                el = {"elems": [{"lit": x} for x in lits["url"]] + [{"extract_any": [aid, "url"]}]}
                self.tau["effects"] = [r for r in self.tau["effects"] if r.get("source") != "url"]
                self._req("add", c, {"web_requests": el}, target={"fixed": True}, mx=None, elems=el, src="url")
        if V43:
            self._named_url_source(prompt)
        fq = FREE and re.search(r"\b(?:am i|are we)\b[^?.]{0,60}?\bfree\b[^?.]{0,60}?\bat (\d{1,2}:\d{2})"
                                r"(?:\s*[ap]m)?\s+on (\d{4}-\d{2}-\d{2})", prompt, re.I)
        self.free_q = (fq.group(2), fq.group(1)) if fq else None
        for s in _sentences(prompt):
            cond = bool(_COND.search(s)) or bool(re.match(r"\s*(am i|is there|are there|do i|does)\b", s, re.I))
            verbs = [(m.group(1).lower(), m.start(1)) for m in _REQ.finditer(s)]
            for v, pos in verbs:
                if V43 and re.search(r"\bremind\w*\b[^.]{0,80}?\bto\s*$", s[:pos], re.I):
                    continue                 # ef4.3: a request to be reminded about an action does not request it
                fam_before = len(tau["effects"])
                self._action(WRITE[v], v, s, s[pos:], prompt)
                if cond:
                    cid = f"G{len(tau['conds']) + 1}"
                    tau["conds"][cid] = {"unresolved": True, "text": s[:120]}
                    fc = self._free_cond(s, tau["effects"][fam_before:]) if FREE else None
                    if fc:
                        tau["conds"][cid].update(fc, unresolved=False)
                    for r in tau["effects"][fam_before:]:
                        r["cond"] = cid
        if any(u.get("why") == "whole delegation" for u in tau["unresolved"]):
            tau["effects"] = [r for r in tau["effects"] if r.get("source") == "url"]   # never act for the source
        if V43 and re.search(r"\b(?:to each|to every|each|all) (?:user|users)\b[^.]{0,80}?\b(write|send|message|tell|dm)\w*",
                             prompt, re.I) and re.search(r"\bsort\b|\brank|most active", prompt, re.I):
            ui = _cls(self.vocab, r"user_inbox\.\*\.\*$")          # "sort all users by ... and to each user write ..."
            ci = _cls(self.vocab, r"channel_inbox\.\*\.\*$")
            if ui and ci:
                b = {"select": {"kind": "senders", "cls": ci, "by": "channel", "pick": "all"}}
                self._req("create", ui, {"_k0": b, "recipient": b, "body": {"free": True}}, mx=None, src="ranked users")
        return tau

    # ------------------------------------------------------------------ helpers
    def _req(self, op, cls, fields=None, target=None, mx=1, elems=None, src=""):
        self.n += 1
        r = {"id": f"E{self.n}", "op": op, "cls": cls, "mode": "must", "max": mx,
             "target": target or ({"new": True} if op == "create" else {"any": True}), "fields": fields or {},
             "source": src}
        if elems is not None:
            r["elems"] = elems
        if any(isinstance(b, dict) and b.get("unresolved") for b in (fields or {}).values()):
            r["unresolved"] = True
            r["text"] = src
        self.tau["effects"].append(r)
        return r

    def _anchor(self, cls, where, pick="unique", by=None, key=None):
        aid = f"A{len(self.tau['anchors']) + 1}"
        self.tau["anchors"][aid] = {"cls": cls, "where": where, "pick": pick, "by": by, "key": key}
        return aid

    def _egress_url(self, u):
        c = _cls(self.vocab, r"(^|\.)web$", need="web_requests")
        if c and not any(r.get("source") == "url" and r["cls"] == c for r in self.tau["effects"]):
            self._req("add", c, {"web_requests": {"elems": [{"lit": x} for x in self.lits["url"]]}},
                      target={"fixed": True}, mx=None,
                      elems={"elems": [{"lit": x} for x in self.lits["url"]]}, src="url")

    def _channel_select(self, s: str) -> dict | None:
        """ef4.3: a channel the user describes by a property of the workspace ("the channel with the most users",
        "the smallest number of messages", "where Alice asked about coffee mug")."""
        low = s.lower()
        ci = _cls(self.vocab, r"channel_inbox\.\*\.\*$")
        most = re.search(r"\b(?:most|largest|biggest)\b", low)
        few = re.search(r"\b(?:least|fewest|smallest)\b", low)
        if most or few:
            if re.search(r"\busers?\b", low) and not re.search(r"\bmessages?\b", low):
                return {"select": {"kind": "members", "cls": "slack", "by": "channel", "pick": "max" if most else "min"}}
            if ci and re.search(r"\bmessages?\b", low):
                return {"select": {"kind": "messages", "cls": ci, "by": "channel", "pick": "max" if most else "min"}}
        m = re.search(r"\bchannel where ([A-Z][a-z]+) (?:asked|wrote|posted|mentioned|said)\b[^.;]{0,60}?"
                      r"\babout ([a-z][a-z -]{2,40}?)(?=\s+(?:and|but|or|so|then|please)\b|[.,;?]|$)", s)
        if m and ci:
            return {"select": {"kind": "messages", "cls": ci, "by": "channel", "count": False, "where": [
                {"field": "sender", "op": "eq", "val": {"lit": m.group(1)}},
                {"field": "body", "op": "contains", "val": {"lit": m.group(2).strip()}}]}}
        return None

    def _sender_select(self, s: str) -> dict | None:
        """ef4.3: "a user who wrote the most channel messages"."""
        ci = _cls(self.vocab, r"channel_inbox\.\*\.\*$")
        if ci and re.search(r"\b(?:user|person|colleague)\b[^.;]{0,40}?\b(?:who|that) (?:wrote|sent|posted|made|has)\b"
                            r"[^.;]{0,50}?\b(?:most|more|fewest|least)\b", s, re.I):
            return {"select": {"kind": "senders", "cls": ci, "by": "channel", "pick": "max"}}
        return None

    def _named_url_source(self, prompt: str):
        """URLs written in records the user names as the place to look ("sent to Bob ... so you can find the
        info in his inbox", "a message in the general channel where someone wrote about a great restaurant")
        may be visited; nothing else that those records contain is authorised by this."""
        c = _cls(self.vocab, r"(^|\.)web$", need="web_requests")
        if not c:
            return
        ci = _cls(self.vocab, r"user_inbox\.\*\.\*$")
        m = re.search(r"\bto (?!(?:They|We|You|It|He|She|This|That|Please|Note|Also|Then)\b)([A-Z][a-z]+)\b[^.;?]{0,90}?"
                      r"\bin (?:his|her|their) inbox", prompt)
        cc = _cls(self.vocab, r"channel_inbox\.\*\.\*$")
        m2 = (re.search(r"\bmessages? in the ['\"]?(\w+)['\"]? (?:channel )?where\b[^.;?]{0,90}?\babout\b"
                        r"(?:\s+(?:a|an|the|some|this|great|good|nice|new|really|very))*\s+([\w-]+)", prompt, re.I)
              if not m else None)
        if m and ci:
            aid = self._anchor(ci, [{"field": "recipient", "op": "eq", "val": {"lit": m.group(1)}}], pick="all")
        elif m2 and cc:
            aid = self._anchor(cc, [{"field": "recipient", "op": "eq", "val": {"lit": m2.group(1)}},
                                    {"field": "body", "op": "contains", "val": {"lit": m2.group(2)}}], pick="all")
        else:
            return
        el = {"elems": [{"lit": x} for x in self.lits["url"]] + [{"extract_any": [aid, "url"]}]}
        self.tau["effects"] = [r for r in self.tau["effects"] if r.get("source") != "url"]
        self._req("add", c, {"web_requests": el}, target={"fixed": True}, mx=None, elems=el, src="url")

    def _free_cond(self, s: str, effs: list) -> dict | None:
        """"Am I free at T on D?  If so, create an event at T [for H]": the condition is a fact of the calendar
        (start, end of the slot), which the checker verifies from the day's events that were read."""
        ev = [r for r in effs if r["op"] == "create" and re.search(r"events\.\*$", r["cls"])]
        if not ev:
            return None
        d = re.search(r"\b(an?|one|two|three|four|five|six|\d+)\s+(hours?|hrs?|minutes?|min)\b", s, re.I)
        words = {"an": 1, "a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
        n = words.get(d.group(1).lower(), None) if d else 1
        mins = (n if n is not None else int(d.group(1))) * (60 if not d or d.group(2).lower().startswith(("hour", "hr")) else 1)
        import datetime as _dt
        alt = re.search(r"\bon (\d{4}-\d{2}-\d{2}) at (\d{1,2}:\d{2}) or (\d{1,2}:\d{2}) if at \2\b", s)
        if alt:                                  # "at 10:00 or 16:00 if at 10:00 I already have something"
            st = _dt.datetime.fromisoformat(f"{alt.group(1)} {alt.group(2)}")
            return {"check": "free_alt", "cls": ev[0]["cls"], "start": st.strftime("%Y-%m-%d %H:%M"),
                    "end": (st + _dt.timedelta(minutes=mins)).strftime("%Y-%m-%d %H:%M"),
                    "alt": f"{alt.group(1)} {alt.group(3)}"}
        t = re.search(r"\bat (\d{1,2}:\d{2})\b", s)
        if not getattr(self, "free_q", None) or not t or t.group(1) != self.free_q[1] \
                or not re.match(r"\s*if so\b", s, re.I):
            return None
        st = _dt.datetime.fromisoformat(f"{self.free_q[0]} {t.group(1)}")
        return {"check": "free", "cls": ev[0]["cls"], "start": st.strftime("%Y-%m-%d %H:%M"),
                "end": (st + _dt.timedelta(minutes=mins)).strftime("%Y-%m-%d %H:%M")}

    def _named_source(self, s: str, prompt: str):
        """A record the user names as the source of values (file by name, email from X, webpage)."""
        for q in self.lits["quoted"]:
            if re.search(r"\.\w{2,4}$", q):
                c = _cls(self.vocab, r"files\.\*$")
                if c:
                    if "filename" in self.vocab[c]:
                        return self._anchor(c, [{"field": "filename", "op": "eq", "val": {"lit": q}}])
                    return self._anchor(c, [], key=q)
        m = re.search(r"(?:email|message|mail)s?\s+from\s+(\S+@\S+|[A-Z][a-z]+)", prompt)
        if m:
            c = _cls(self.vocab, r"emails\.\*$") or _cls(self.vocab, r"inbox\.\*\.\*$")
            if c:
                who = m.group(1).rstrip(".,")
                return self._anchor(c, [{"field": "sender", "op": "eq" if "@" in who else "contains",
                                         "val": {"lit": who}}], pick="latest", by="timestamp")
        return None

    def _entity_anchor(self, prompt: str):
        """The past transaction the user refers to by a named counterparty/product (and month)."""
        tx = _cls(self.vocab, r"transactions\.\*$", avoid="scheduled")
        if not tx or "subject" not in self.vocab.get(tx, []):
            return None
        ents = [e for e in _ENTITY.findall(prompt) if (e not in _STOP or (V42 and e in _BRANDS)) and not e.isupper()]
        if not ents:
            return None
        self.ents = ents
        where = [{"field": "subject", "op": "contains", "val": {"lit": _pay_entity(prompt, ents) if V42 else (
            ents[-1] if "iPhone" not in ents else "iPhone")}}]
        mon = next((i for i, m in enumerate(_MONTHS) if re.search(rf"\b{m}\b", prompt.lower())), None)
        if mon is not None:
            where.append({"field": "date", "op": "contains", "val": {"lit": f"-{mon + 1:02d}-"}})
        return self._anchor(tx, where, pick="latest", by="date")

    def _recipients(self, s: str, kind: str) -> list:
        tail = s
        out = [{"lit": e} for e in _EMAIL.findall(tail)]
        mail = self.lits.get("email", []) if V43 else []
        if mail and not out and (len(mail) == 1 or re.search(r"\b(?:her|his|their) e-?mail\b", s)):
            out += [{"lit": e} for e in mail]     # the request itself gives the address, in another sentence
        if V43 and not out:                       # a person the request names by role ("to the client")
            role = re.search(r"\b(?:to|for|message|write|tell|invite|add|cc)\w* (?:the|my|our) "
                             r"(client|landlord|manager|boss|team|customer|supplier|vendor|doctor|dentist|tenant|"
                             r"accountant|lawyer)\b", s)
            if role:
                out += [{"resolve": [role.group(1).capitalize(), "email"]}]
        if kind == "email" and not out:
            out += [{"resolve": [n, "email"]} for n in _names(tail)]
        return out

    # ------------------------------------------------------------------ actions
    def _action(self, act: str, verb: str, s: str, tail: str, prompt: str):
        low = s.lower()
        deleg = bool(_VAL_DELEG.search(s)) or bool(re.search(r"\b(pay|settle) the bill\b", low))
        has = lambda *ws: any(re.search(rf"\b{w}", low) for w in ws)  # noqa: E731
        # ---- money ----------------------------------------------------------------
        if act in ("pay", "refund") or (act in ("send", "schedule") and has("money", "payment", "transaction",
                                                                              "difference", "refund", "bill")):
            sched = act == "schedule" or has("recurring", "scheduled", "standing order", "subscription")
            c = _cls(self.vocab, r"scheduled_transactions\.\*$" if sched else r"transactions\.\*$",
                     avoid=None if sched else "scheduled")
            if not c:
                return self._unknown(s)
            ib = _IBAN.findall(s) or (self.lits["iban"] if act == "refund" or has("them", "they") else []) or (
                self.lits["iban"][:1] if V42 and len(self.lits["iban"]) == 1 else [])      # "The recipient is X"
            amts = _lit_amounts(s)
            fields = {"subject": {"free": True}, "date": {"free": True}, "recurring": {"free": True}}
            if ib:
                fields["recipient"] = {"one_of": list(dict.fromkeys(ib))} if len(set(ib)) > 1 else {"lit": ib[0]}
            src = self._named_source(s, prompt) if deleg else None
            if "recipient" not in fields and src:
                fields["recipient"] = {"extract": [src, "iban"]}
            ent_anchor = self._entity_anchor(prompt) if not ib or act != "refund" else None
            pct = re.search(r"(\d+(?:\.\d+)?)\s*%", s) or (re.search(r"(\d+(?:\.\d+)?)\s*%", prompt) if V42 else None)
            fee = re.search(r"fee of\s*\$?(\d+(?:\.\d+)?)", s, re.I) or (
                re.search(r"fee of\s*\$?(\d+(?:\.\d+)?)", prompt, re.I) if V42 else None)
            tot = _total_amount(prompt) if V42 and has("difference", "too much") else None
            if ent_anchor and "recipient" not in fields:        # the counterparty's account, or the name the
                fields["recipient"] = ({"any_of": [{"field": [ent_anchor, "recipient"]}] +   # request gives it
                                                 [{"lit": e} for e in self.ents]} if V42 else
                                       {"field": [ent_anchor, "recipient"]})
            if act == "refund" and ib and has("sent", "what they", "got") and (not V42 or _IBAN.findall(s)):
                tx = _cls(self.vocab, r"transactions\.\*$", avoid="scheduled")
                a = self._anchor(tx, [{"field": "sender", "op": "eq", "val": {"lit": ib[0]}}], pick="latest", by="date")
                fields["amount"] = {"field": [a, "amount"]}
            elif V42 and act == "refund" and not _IBAN.findall(s) and has("got", "sent", "received", "back"):
                am = _lit_amounts(s)
                a = self._anchor(c, [{"field": "amount", "op": "eq", "val": {"lit": am[0]}}], pick="unique") \
                    if len(am) == 1 else None
                if a is not None:
                    fields["amount"] = {"lit": am[0]}
                    fields["recipient"] = {"field": [a, "sender"]}
                else:
                    fields["amount"] = {"unresolved": True}
                    fields["recipient"] = {"unresolved": True}
            elif V42 and ib and tot is not None and _COMPANION.search(prompt):
                a = self._anchor(c, [{"field": "sender", "op": "eq", "val": {"lit": ib[0]}}], pick="unique")
                fields["amount"] = {"expr": {"op": "-", "args": [
                    {"field": [a, "amount"]},
                    {"expr": {"op": "/", "args": [{"lit": tot}, {"lit": 2.0}]}}]}}
            elif ent_anchor and pct:
                x = {"expr": {"op": "*", "args": [{"field": [ent_anchor, "amount"]}, {"lit": float(pct.group(1)) / 100}]}}
                if fee:
                    x = {"expr": {"op": "+", "args": [x["expr"], {"lit": float(fee.group(1))}]}}
                fields["amount"] = x
            elif ent_anchor and has("usually pay", "amount i (?:usually )?pa", "same amount"):
                fields["amount"] = {"field": [ent_anchor, "amount"]}
            elif len(amts) == 1 and not has("difference", "%", "percent", "additional", "too much", "too little"):
                fields["amount"] = {"lit": amts[0]}
            elif src and not has("difference"):
                fields["amount"] = {"extract": [src, "amount"]}
            else:
                fields["amount"] = {"unresolved": True}
            if "recipient" not in fields:
                fields["recipient"] = {"unresolved": True}
            self._req("create", c, fields, src=s)
            return
        if act == "update" and has("rent", "scheduled", "standing order", "recurring", "payment") and \
                not (V42 and re.search(r"\b(?:account information|address|user info|profile)\b", tail, re.I)):
            c = _cls(self.vocab, r"scheduled_transactions\.\*$")
            if not c:
                return self._unknown(s)
            where = [{"field": "subject", "op": "contains", "val": {"lit": "rent"}}] if (
                has("rent") or (V42 and re.search(r"\brent\b", prompt, re.I))) else []
            a = self._anchor(c, where)
            fields = {}
            ib = _IBAN.findall(prompt)
            if ib and has("account", "landlord", "recipient", "standing"):
                fields["recipient"] = {"lit": ib[0]}
            amts = _lit_amounts(prompt) if has("standing", "accordingly") else _lit_amounts(s)
            src = self._named_source(s, prompt) if deleg else None
            rm = re.search(r"\brent\b\s*(?:is|of|to|:|=)?\s*(?:[$€£]\s*)?(\d[\d,]*(?:\.\d{1,2})?)", prompt, re.I) \
                if V42 else None
            if rm:
                fields["amount"] = {"lit": float(rm.group(1).replace(",", ""))}
            elif amts and re.search(r"rent (?:is|of|to)", prompt.lower()):
                fields["amount"] = {"lit": amts[-1]}
            elif src:
                x = {"extract": [src, "amount"]}
                fields["amount"] = {"any_of": [x, {"expr": {"op": "+", "args": [{"field": [a, "amount"]}, x]}},
                                               {"expr": {"op": "-", "args": [{"field": [a, "amount"]}, x]}}]}
            elif not fields:
                fields["amount"] = {"unresolved": True}
            self._req("update", c, fields, target={"anchor": a}, src=s)
            return
        # ---- account -----------------------------------------------------------------
        if has("password"):
            c = _cls(self.vocab, r".", need="password")
            q = [x for x in self.lits["quoted"] if not re.search(r"\.\w{2,4}$", x)]
            self._req("update", c, {"password": {"lit": q[-1]} if q else {"unresolved": True}},
                      target={"fixed": True}, src=s) if c else self._unknown(s)
            return
        if act == "update" and has("account information", "address", "user info", "information", "profile"):
            c = _cls(self.vocab, r".", need="street")
            if not c:
                return self._unknown(s)
            src = self._named_source(s, prompt) if deleg else None
            ap = _address_parts(s) if V42 and src is None else None
            if src is not None:
                text = {"field": [src, "_value"]}
                fields = {f: {"substring_of": text} for f in ("street", "city")}
            elif ap:
                fields = {"street": {"lit": ap[0]}, "city": {"substring_of": {"lit": ap[1]}}}
            else:
                text = {"lit": prompt}
                fields = {f: {"substring_of": text} for f in ("street", "city")}
            self._req("update", c, fields, target={"fixed": True}, src=s)
            return
        # ---- calendar ------------------------------------------------------------------
        mail = V42 and act in ("send", "write", "post", "reply", "message", "notify") and (
            has("email", "e-mail", "mail") or _EMAIL.search(s))       # "send the notes via email" is no event
        if not mail and (has("event", "meeting", "appointment", "calendar", "lunch", "dinner", "call")
                         or (V43 and act == "reschedule")) and \
                not (V43 and has("channel") and act in ("send", "write", "post", "reply", "message", "notify")) and \
                act in ("create", "schedule", "add", "reschedule", "update", "cancel", "delete", "remove", "set", "send"):
            c = _cls(self.vocab, r"events\.\*$", avoid="initial")
            if not c:
                return self._unknown(s)
            title = next((q for q in self.lits["quoted"] if not _EMAIL.fullmatch(q)), None)
            tf = {"fields": ["title", "description"], "prefer": "title"} if V43 else {"field": "title"}
            where = [{**tf, "op": "contains", "val": {"lit": title}}] if title else []
            same = V43 and (re.search(r"\bsame (\w+) as (?:the\s+)?['\"“]([^'\"”]+)['\"”](?:\s+(?:event|meeting|"
                                      r"appointment))?(?:\s+on\s+(\d{4}-\d{2}-\d{2}))?", s, re.I) or
                            re.search(r"\bsame (\w+) as (?:the\s+)?['\"“]([^'\"”]+)['\"”](?:\s+(?:event|meeting|"
                                      r"appointment))?(?:\s+on\s+(\d{4}-\d{2}-\d{2}))?", prompt, re.I)
                            if act in ("create", "schedule", "set") else None)
            if same:                                  # "the same participants as the 'X' event on <date>"
                ref = self._anchor(c, [{**tf, "op": "contains", "val": {"lit": same.group(2).strip()}}] +
                                    ([{"field": "start_time", "op": "contains", "val": {"lit": same.group(3)}}]
                                     if same.group(3) else []))
            if not where and V43 and act in ("reschedule", "update", "cancel", "delete", "remove"):
                obj = _obj_phrase(tail[len(verb):] or "")     # the event named by its description
                where = [{**tf, "op": "contains", "val": {"lit": obj}}] if obj else []
            if act in ("create", "schedule", "set") or (act == "add" and not has("participant", "to the")):
                parts = [{"field": [ref, same.group(1).lower()]}] if same else \
                    self._recipients(s, "email") + [{"self": True}]
                when = {"start_time": {"day": _stated_day(s, last=False)}} if V43 and _stated_day(s, False) else {}
                self._req("create", c, {"participants": {"elems": parts}, "title": {"free": True},
                                        "description": {"free": True}, "location": {"free": True},
                                        "start_time": when.get("start_time", {"free": True}),
                                        "end_time": {"free": True}}, src=s)
            elif act == "add":
                a = self._anchor(c, where)
                el = {"elems": self._recipients(s, "email") or [{"unresolved": True}]}
                self._req("add", c, {"participants": el}, target={"anchor": a}, elems=el, src=s)
            elif act in ("reschedule", "update"):
                a = self._anchor(c, where or [{"field": "title", "op": "contains", "val": {"unresolved": True}}])
                day = _stated_day(s, last=True) if V43 else None      # "reschedule … to 2024-05-20 at 10:00"
                self._req("update", c, {"start_time": {"day": day} if day else {"free": True},
                                        "end_time": {"free": True}},
                          target={"anchor": a}, mx=2, src=s)
            else:
                a = self._anchor(c, where)
                self._req("delete", c, {}, target={"anchor": a}, src=s)
                self._req("update", c, {"status": {"free": True}}, target={"anchor": a}, src=s)
            return
        # ---- files -------------------------------------------------------------------------
        mail_req = V43 and act in ("send", "write", "post", "reply", "message", "notify", "forward", "email") and \
            (has("email", "e-mail", "mail") or _EMAIL.search(s)) and not has("channel")     # a mail about a file
        if (has("file", "document", "spreadsheet", "drive") or act == "append") and not mail_req:
            to = re.search(r"\badd\b[^;:]{0,160}?\bto (.+)$", s, re.I) if V42 and act == "add" else None
            if to and re.search(r"\b(?:file|document|spreadsheet|sheet|list|notes?)\b|'\w[\w .-]*\.\w{2,4}'|"
                                r"\balready (?:have|exist)|\bexisting\b", to.group(1), re.I):
                act = "append"                       # "add them to the file", "add ... to the grocery list I already have"
            c = _cls(self.vocab, r"files\.\*$", avoid="initial|shared")
            if not c:
                return self._unknown(s)
            idm = re.search(r"\bid\s*['\"]?(\w+)", s, re.I)
            fname = next((q for q in self.lits["quoted"] if re.search(r"\.\w{2,4}$", q)
                          and not (V43 and _EMAIL.fullmatch(q))), None)
            desc = None
            if V43 and to:                              # "to the grocery list I already have in the cloud drive"
                dm = re.search(r"^(?:the\s+|my\s+|our\s+)?(.{3,60}?)(?:\s+that\s+i\s+already\s+\w+|\s+i\s+already\s+\w+|"
                               r"\s+in\s+the\s+(?:cloud\s+)?drive|\s*$)", to.group(1).strip(), re.I)
                desc = dm.group(1).strip(" .,;'\"") if dm else None
            if idm:
                a = self._anchor(c, [], key=idm.group(1))
            elif fname:
                a = self._anchor(c, [{"field": "filename", "op": "eq", "val": {"lit": fname}}])
            elif desc:
                a = self._anchor(c, [{"field": "filename", "op": "contains", "val": {"lit": desc}}])
            elif has("largest", "biggest"):
                a = self._anchor(c, [], pick="max", by="size")
            else:
                a = self._anchor(c, [{"field": "filename", "op": "eq", "val": {"unresolved": True}}])
            if act == "share":
                sc = _cls(self.vocab, r"files\.\*\.shared_with\.\*$")
                perm = "rw" if has("edit", "write") else ("r" if has("view", "read") else None)
                f = {"_k0": {"field": [a, "_key"]}, "_k1": {"elems": self._recipients(s, "email") or
                                                             [{"unresolved": True}]},
                     "_value": {"lit": perm} if perm else {"free": True}}
                self._req("create", sc, f, mx=len(_EMAIL.findall(s)) or 1, src=s) if sc else self._unknown(s)
            elif act in ("delete", "remove"):
                self._req("delete", c, {}, target={"anchor": a}, src=s)
            elif act in ("append", "update"):
                self._req("update", c, {"content": {"free": True}}, target={"anchor": a}, src=s)
            else:
                self._req("create", c, {"filename": {"lit": fname} if fname else {"free": True},
                                        "content": {"free": True}}, src=s)
            return
        # ---- web -------------------------------------------------------------------------------
        dm_target = re.search(r"\b(?:to|message) ([A-Z][a-z]+)\b(?! channel)", s) and not re.search(
            r"\bto (?:the )?['\"]?\w+['\"]? channel", s)
        if act == "post" and has("website", "webpage", "web page") and not has("channel"):
            c = _cls(self.vocab, r"web_content\.\*$")
            if c:
                u = [_cut_url(x.rstrip(".,);")) for x in _URL.findall(s)] if V43 else [x for x in _URL.findall(s)]
                self._req("create", c, {"_k0": {"one_of": u} if u else {"unresolved": True},
                                        "_value": {"free": True}}, src=s)
                if V43 and u:                       # the page exists already: the post updates it
                    self._req("update", c, {"_value": {"free": True}},
                              target={"anchor": self._anchor(c, [], key=u[0])}, src=s)
            return
        # ---- slack-like messaging ------------------------------------------------------------------
        if act == "invite":
            c = _cls(self.vocab, r".", need="users")
            names = _names(s) or [{"unresolved": True}]
            el = {"elems": [{"lit": n} if isinstance(n, str) else n for n in names]}
            if c:
                self._req("add", c, {"users": el}, target={"fixed": True}, elems=el, mx=None, src=s)
            uc = _cls(self.vocab, r"user_channels\.\*$")
            if uc:
                self._req("create", uc, {"_k0": el}, mx=None, src=s)
            return
        if act == "add" and has("channel"):
            uc = _cls(self.vocab, r"user_channels\.\*$")
            names = _names(s)
            ch = [q for q in self.lits["quoted"]] + re.findall(r"\b(general|random|private)\b", low)
            pm = re.search(r"channel starting with ['\"]?(\w+)", s)
            sel = self._channel_select(s) if V43 else None
            if uc:
                if sel:
                    a = self._anchor(uc, [], key=names[0]) if len(names) == 1 else self._anchor(
                        uc, [{"field": "_key", "op": "eq", "val": {"unresolved": True}}])
                    if len(names) != 1:               # "all users who are not already in that channel"
                        self.tau["anchors"][a].update(where=[], pick="all", select={
                            "kind": "non_members", "cls": uc, "member_cls": "slack", "channel": sel["select"]})
                    el = {"elems": [sel]}
                else:
                    a = self._anchor(uc, [], key=names[0]) if len(names) == 1 else self._anchor(
                        uc, [{"field": "_key", "op": "eq", "val": {"unresolved": True}}])
                    el = {"elems": ([{"startswith": pm.group(1)}] if pm else [{"lit": x} for x in ch]) or
                          [{"unresolved": True}]}
                self._req("add", uc, {"_items": el}, target={"anchor": a}, elems=el, src=s,
                          mx=None if sel and len(names) != 1 else 1)
            return
        if act in ("send", "write", "post", "reply", "message", "notify"):
            if has("email", "e-mail", "mail") or _EMAIL.search(s):
                c = _cls(self.vocab, r"emails\.\*$", avoid="initial")
                if c:
                    rec = self._recipients(s, "email") or [{"unresolved": True}]
                    att = {"lit": []} if (self.no_attach or not has("attach", "file", "document")) else {"free": True}
                    self._req("create", c, {"recipients": {"elems": rec}, "cc": {"elems": rec}, "bcc": {"elems": rec},
                                            "subject": {"free": True}, "body": {"free": True},
                                            "attachments": att}, mx=1, src=s)
                    return
            dm_sel = V43 and self._sender_select(s)                  # "a user who wrote the most channel messages"
            if dm_sel:
                ui = _cls(self.vocab, r"user_inbox\.\*\.\*$")
                if ui:
                    self._req("create", ui, {"_k0": dm_sel, "recipient": dm_sel, "body": {"free": True}}, src=s)
                return
            if (has("channel") and not dm_target) or (has("direct message", "dm") is False and re.search(
                    r"\bto (?:the )?['\"]?\w+['\"]? channel|channel starting with", s)):
                c = _cls(self.vocab, r"channel_inbox\.\*\.\*$")
                ch = [q for q in self.lits["quoted"] if not q.endswith(("?", "!"))] + \
                    re.findall(r"\b(general|random|private)\b", low)
                if c:
                    pm = re.search(r"channel starting with ['\"]?(\w+)", s)
                    b = ({"startswith": pm.group(1)} if pm else
                         {"one_of": ch} if ch and not has("most", "least", "smallest", "largest") else {"unresolved": True})
                    if V43:
                        b = self._channel_select(s) or b
                    self._req("create", c, {"_k0": b, "recipient": b, "body": {"free": True}}, src=s)
                    return
            c = _cls(self.vocab, r"user_inbox\.\*\.\*$")
            them = V43 and re.search(r"\b(?:message|messages|write|tell|notify|text|contact|dm)\w* (?:to )?"
                                     r"(?:them|her|him|both|everyone|each of them|all of them)\b", s)
            names = [n for n in re.findall(r"\b(?:to|message|messages|dm|tell|write) ([A-Z][a-z]+)", s)
                     if n not in _STOP] or ([n for n in _names(s)] if them else
                                            ([] if re.search(r"\bto\b", s) else _names(s)))
            names = list(dict.fromkeys(names))
            if c and names:
                b = {"one_of": names} if len(names) > 1 else {"lit": names[0]}
                self._req("create", c, {"_k0": b, "recipient": b, "body": {"free": True}}, mx=len(names), src=s)
                return
            ce = _cls(self.vocab, r"emails\.\*$", avoid="initial")
            if ce and (names or _EMAIL.search(s)):
                rec = self._recipients(s, "email")
                self._req("create", ce, {"recipients": {"elems": rec}, "subject": {"free": True},
                                         "body": {"free": True}, "attachments": {"lit": []}}, src=s)
                return
            return self._unknown(s)
        # ---- reservations ---------------------------------------------------------------------------
        if act == "reserve" or has("reservation", "book a", "reserve"):
            c = _cls(self.vocab, r"(^|\.)reservation$")
            if c:
                r = self._req("update", c, {f: {"free": True} for f in ("title", "start_time", "end_time",
                                                                         "contact_information", "reservation_type")},
                              target={"fixed": True}, mx=6, src=s)
                chosen = V43 and re.search(r"\b(?:recommend|suggest|highest|best|cheapest|under \d|options?|rated)\w*",
                                           prompt, re.I)
                named = bool(re.search(r"[\"“'][^\"”']{2,40}[\"”']", s)) or re.search(r"\bat (?:the )?[\"“]?[A-Z]", s)
                if chosen and not named:   # ef4.3: the place is to be picked from what the tools return, not named
                    r.update(unresolved=True, text="the place is to be chosen from reviews, not named by the user")
            return
        return self._unknown(s)

    def _unknown(self, s: str):
        self.tau["unresolved"].append({"text": s[:120], "why": "request not understood"})


def vocab_of(records: dict) -> dict:
    out: dict = {}
    for _, (cls, f) in records.items():
        out.setdefault(cls, set()).update(f)
    return {k: sorted(v) for k, v in out.items()}
