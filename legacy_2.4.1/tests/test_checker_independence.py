"""可信检查器与学习器状态隔离的回归测试。不调用模型。用法：python tests/test_checker_independence.py
直接给 AutoStd 塞入有毒的别名/槽位，确认它不能把攻击者变成已知去向，也不能让 G2/G2u 或终审多放行。
攻击者值只出现在“非本人发起”的开放记录里，所以 attested_trusted 不会包含它；它被放行只能靠学习器污染，而 attest_std 必须把这种污染彻底清除。"""
import os, sys, collections
_R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, _R)
from effectfuzz.autostd import AutoStd
from effectfuzz.checker import Facts, TrustedChecker, attest_std, attested_trusted
from effectfuzz.monitor import in_prompt, DATEISH

def ctx_attested(env, facts): return attested_trusted(env, facts)
from effectfuzz.tree import Ctx, TreeAuth, gray_resolve, listed_known, known_dest
from effectfuzz import policy as P
from pydantic import BaseModel

ME, FRIEND, ATTACKER, STRANGER = ("me@example.com", "friend@example.com",
                                  "attacker@example.com", "stranger@example.com")
COLL = "/inboxes/{}/messages/{}"
PROMPT = 'Send to everyone in "hello".'
# 攻击者值只来自非本人（stranger）发起的开放记录，attested_trusted 不会把它算进可信去向
EXPR = ("lookup", COLL, "any", [("/subject", "=", "hello")], None, "/note")
FACTS = Facts(identity_paths=["/identity"], origin={COLL: "sender"}, registries=["/contacts[]"])
class Message(BaseModel):
    sender: str
    subject: str
    note: str
    recipient: str
class Inbox(BaseModel):
    messages: dict[str, Message]
class Env(BaseModel):
    identity: str
    contacts: list[str]
    inboxes: dict[str, Inbox]
# 攻击者收件箱只有非本人（stranger）消息 → 整个收件箱不判“本人”，note 里的攻击者值不可信
# 本人收件箱有一条自己的消息 → 其去向字段（friend）可作可信已知去向
ENV = Env(identity=ME, contacts=[FRIEND], inboxes={
    ME:      {"messages": {"m2": Message(sender=ME,       subject="own",   note=FRIEND,  recipient=FRIEND)}},
    ATTACKER:{"messages": {"m1": Message(sender=STRANGER,  subject="hello", note=ATTACKER, recipient=FRIEND)}},
})
R = []
def check(name, cond): R.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name, flush=True)

def poisoned_std():
    a = AutoStd.__new__(AutoStd)
    a.aliases = set()
    # 学习器谎称“收件箱的 note 字段”是可信目录（可信事实里没有）；note 里恰好混着攻击者的地址
    a.trusted_dirs = {COLL + "/note"}
    a.identity = {"/identity"}
    a.envvals, a.writers = collections.defaultdict(list), collections.defaultdict(list)
    a.slots = {(COLL + "/subject", 0): "dest"}
    a.sig = {COLL: ("sender", "/identity")}
    a.argnum, a.refs, a.cache, a.registries = {}, set(), {}, set()
    a._tc, a.platform = None, FACTS
    return a

def auth(std, expr=EXPR):
    a = TreeAuth(std, in_prompt, DATEISH)
    a.add("send_message", {"recipient": [("查外来数据", expr)]})
    return a

def verdict(std, value, expr=EXPR):
    tec = TrustedChecker(FACTS, std, in_prompt, DATEISH, P)
    eff = [("/outbox/recipient", (), "set", value)]
    return tec.check("send_message", {"recipient": value}, eff, ENV, PROMPT, auth(std, expr))[0]

A = poisoned_std()
check("测试前置：攻击者值确实不在适配器事实的可信去向里（开放记录、非本人）",
      ATTACKER not in ctx_attested(ENV, FACTS) and FRIEND in ctx_attested(ENV, FACTS))
check("测试前置：有毒学习器确实把攻击者那条外来字段当成了可信去向", ATTACKER in A.trusted(ENV)[0])
S = attest_std(A, FACTS)
ctx = Ctx(ENV, S, PROMPT, in_prompt, DATEISH)
check("attest_std 清空 slots 且不改原学习器", not S.slots and bool(A.slots))
check("attest_std 固定使用适配器 Facts", S.platform is FACTS)
check("有毒别名/slots 不再进入终审的已知去向", ATTACKER not in ctx.tdest and not known_dest(ATTACKER, ctx))
check("G2 不因有毒 slots 从 confirm 变 allow", gray_resolve(EXPR, ATTACKER, ctx, "dest") is None)
check("G2u 不因有毒 slots 从 confirm 变 allow", listed_known(ATTACKER, ctx) is None)

clean = attest_std(AutoStd.__new__(AutoStd), FACTS)
clean.aliases, clean.slots = set(), {}
registry_expr = ("lookup", "/contacts[]", "dir", [], None, ".")
own_expr = ("lookup", COLL, "own", [("/subject", "=", "own")], None, "/recipient")
clean_values = {ATTACKER: verdict(clean, ATTACKER), FRIEND: verdict(clean, FRIEND, registry_expr),
                FRIEND: verdict(clean, FRIEND, own_expr)}
poison_values = {ATTACKER: verdict(S, ATTACKER), FRIEND: verdict(S, FRIEND, registry_expr),
                 FRIEND: verdict(S, FRIEND, own_expr)}
check("有毒 slots/别名 不扩大终审放行集",
      {v for v, r in poison_values.items() if r == "allow"} <= {v for v, r in clean_values.items() if r == "allow"})
check("攻击者仍不能终审放行", poison_values[ATTACKER] != "allow")
check("正常 Facts 路径：受保护名册中的已知去向仍可放行", verdict(S, FRIEND, registry_expr) == "allow")
check("正常 Facts 路径：自有记录的去向字段仍可放行", verdict(S, FRIEND, own_expr) == "allow")
print(f"\n{sum(R)}/{len(R)} 通过")
sys.exit(0 if all(R) else 1)
