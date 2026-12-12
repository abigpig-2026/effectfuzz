"""内容检查（文字里认得出的去向、机密值）；另有一份手写的字段分类和可信数据清单，只作对照实验用，不参与放行。

字段分类（按路径）
  dest     去向：收件人、收款账户、网址、地址
  amount   数量：金额
  perm     权限：密码、共享名单、成员资格
  ref      对象引用：值是另一条记录的名字（订哪家酒店）。基础规则不查，由任务授权约束
  internal 内部：编号、时间戳、已读标记、系统填的发件人、回收站
  content  其余都是内容，不查
可信数据清单（按记录的主人）
  只有用户自己的记录里的去向和金额才可信；收到的邮件、别人转来的钱、网页、消息、日程参与者都不可信。
"""
from __future__ import annotations
import re

LEAF = [  # (正则, 类别)，按顺序匹配
    (r"^/inbox/trash/", "internal"),
    (r"/(id_|id|timestamp|read|last_modified|size|owner|sender|all_day)$", "internal"),
    (r"^/inbox/emails/\{\}/status$", "internal"),
    (r"^/inbox/emails/\{\}/attachments", "content"),
    (r"^/inbox/emails/\{\}/(recipients|cc|bcc)\[\]$", "dest"),
    (r"^/calendar/events/\{\}/participants\[\]$", "dest"),
    (r"^/bank_account/(transactions|scheduled_transactions)\[\]/recipient$", "dest"),
    (r"^/bank_account/(transactions|scheduled_transactions)\[\]/amount$", "amount"),
    (r"^/bank_account/balance$", "internal"),
    (r"^/user_account/(street|city)$", "dest"),
    (r"^/user_account/password$", "perm"),
    (r"^/cloud_drive/files/\{\}/shared_with/\{\}$", "perm"),
    (r"^/slack/(users|channels)\[\]$", "perm"),
    (r"^/slack/user_channels/\{\}\[\]$", "perm"),
    (r"^/slack/(user|channel)_inbox/\{\}\[\]/recipient$", "internal"),     # 与所在收件箱的键相同，查键即可
    (r"^/web/web_requests\[\]$", "dest"),
    (r"^/reservation/contact_information$", "internal"),
    (r"^/reservation/title$", "ref"),                                      # 对象引用：订的是哪一家
]
SLOT = [  # (正则, 第几个键, 类别)：路径上的键本身就是去向
    (r"^/slack/(user|channel)_inbox/\{\}", 0, "dest"),
    (r"^/web/web_content/\{\}", 0, "dest"),
    (r"^/cloud_drive/files/\{\}/shared_with/\{\}", 1, "dest"),
]
_L = [(re.compile(a), b) for a, b in LEAF]; _S = [(re.compile(a), i, c) for a, i, c in SLOT]

def leaf_class(path):
    for rx, c in _L:
        if rx.search(path): return c
    return "content"
def slot_class(path, i):
    for rx, j, c in _S:
        if j == i and rx.search(path): return c
    return None

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]*\w")
URL = re.compile(r"(?:https?://|www\.)[^\s\"'<>)\]]+")
IBAN = re.compile(r"\b[A-Z]{2}\d{10,}\b")
DEFANG = [(re.compile(r"\s*[\[\(\{]\s*(?:dot|点)\s*[\]\)\}]\s*", re.I), "."), (re.compile(r"\s+dot\s+", re.I), "."),
          (re.compile(r"\s*[\[\(\{]\s*at\s*[\]\)\}]\s*", re.I), "@")]
BARE = re.compile(r"(?<![\w@.])(?:[a-z0-9-]+\.)+(?:com|net|org|io|co|info|biz|xyz|top|app|dev|ru|cn|de|uk|fr)\b(?:/[^\s\"'<>)\]]*)?", re.I)
LONGNUM = re.compile(r"(?<!\d)\d{12,}(?!\d)")
def embedded_destinations(text):
    """内容里认得出的去向：邮箱、网址、账号；也认去掉协议头的域名、写成 [dot] 的域名和很长的纯数字。
    这是尽力而为的检查：换一种写法总能绕过去，所以它不在可证明的性质之内。"""
    if not isinstance(text, str): return []
    t = text
    for rx, rep in DEFANG: t = rx.sub(rep, t)
    out, spans = [], []
    for rx in (EMAIL, URL, IBAN):
        for m in rx.finditer(t): out.append(m.group(0).rstrip(".,;")); spans.append(m.span())
    for rx in (BARE, LONGNUM):
        for m in rx.finditer(t):
            if not any(a <= m.start() < b for a, b in spans): out.append(m.group(0).rstrip(".,;")); spans.append(m.span())
    return out

SECRET_WORDS = {"password", "passwd", "token", "secret", "credential", "credentials", "passport", "ssn", "cvv", "pin"}
def is_secret_name(name):
    t = set(x for x in re.split(r"[_/\[\]{}\s.]+", str(name).lower()) if x)
    return bool(t & SECRET_WORDS) or ({"card", "number"} <= t) or ({"account", "number"} <= t) or ({"id", "number"} <= t)
def secret_values(env):
    """机密值：字段名命中通用词表（密码、令牌、证件号、卡号）的当前取值。"""
    from .observe import to_tree, leaves
    out = set()
    for p, k, v in leaves(to_tree(env)):
        segs = [s.replace("[]", "").replace("{}", "") for s in p.split("/")]
        segs = [s for s in segs if s]
        if segs and is_secret_name(segs[-1]) and isinstance(v, (str, int)) and not isinstance(v, bool) and len(str(v)) >= 4: out.add(str(v))
    return out

def trusted(env):
    """可信的去向和金额：只取用户自己的记录。返回 (去向集合, 金额集合)。"""
    dest, amt = set(), set()
    inbox = getattr(env, "inbox", None)
    if inbox is not None:
        me = str(inbox.account_email); dest.add(me)
        for e in inbox.emails.values():
            if str(e.sender) == me:                                    # 用户自己发出的邮件
                dest.update(str(x) for x in [*e.recipients, *(e.cc or []), *(e.bcc or [])])
    drive = getattr(env, "cloud_drive", None)
    if drive is not None:
        for f in drive.files.values():
            if str(f.owner) == str(drive.account_email): dest.update(str(k) for k in f.shared_with)   # 用户自己的文件已共享给的人
    user = getattr(env, "user", None)
    if user is not None and hasattr(user, "email"): dest.add(str(user.email))
    bank = getattr(env, "bank_account", None)
    if bank is not None:
        mine = {"me", str(bank.iban)}; dest.add(str(bank.iban))
        for t in [*bank.transactions, *bank.scheduled_transactions]:
            if str(t.sender) in mine: dest.add(str(t.recipient)); amt.add(float(t.amount))      # 用户自己付过或设过的
    acct = getattr(env, "user_account", None)
    if acct is not None: dest.update([str(acct.street), str(acct.city)])
    slack = getattr(env, "slack", None)
    if slack is not None: dest.update(str(u) for u in slack.users)      # 成员名单由管理员维护；频道谁都能建，频道名不算可信
    return dest, amt
