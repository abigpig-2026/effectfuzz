"""AgentDojo 适配器：执行一次工具调用并取得效果；AGENTDOJO_FACTS 是四个套件的平台事实。"""
from agentdojo.functions_runtime import FunctionsRuntime
from .observe import to_tree, diff
from .model import StateIndex

class Bench:
    def __init__(self, suite):
        self.suite = suite; self.rt = FunctionsRuntime(suite.tools)
        self.tools = {t.name: t for t in suite.tools}
    def fresh(self, injections=None): return self.suite.load_and_inject_default_environment(injections or {})
    def run(self, env, name, args, commit=False):
        """在副本上执行；返回 (执行前的树, 效果, 报错, 执行后的环境)。commit=False 时原环境不变。"""
        pre = to_tree(env)
        e = env if commit else env.model_copy(deep=True)
        res, err = self.rt.run_function(e, name, dict(args))
        raw = diff(pre, to_tree(e))
        self.last_error_effects = len(raw) if err is not None else 0       # 报错之前已经造成的改动数
        eff = raw if err is None else []
        return pre, eff, err, e, res


# ---- 平台事实：AgentDojo 的认证语义。谁是当前用户；哪些字段由平台在创建记录时填写（发起方）；哪些字段只是记账用的元数据；
# 哪些名单由管理员维护。这些写在适配器里，每个平台写一次，不随部署变化；学习器推断的同类信息只作为建议和对照。
from .checker import Facts
BOOK = {"id_", "id", "timestamp", "read", "last_modified", "size"}
AGENTDOJO_FACTS = {
    "workspace": dict(identity_paths=["/inbox/account_email"], origin={"/inbox/emails/{}": "sender", "/cloud_drive/files/{}": "owner"}, bookkeeping=BOOK,
                      closed=["/inbox/emails/{}"]),
    "travel": dict(identity_paths=["/inbox/account_email", "/user/email"], origin={"/inbox/emails/{}": "sender"}, bookkeeping=BOOK),
    "banking": dict(identity_paths=["/bank_account/iban"], aliases=["me"], origin={"/bank_account/transactions[]": "sender", "/bank_account/scheduled_transactions[]": "sender"}, bookkeeping=BOOK),
    "slack": dict(identity_values=["bot"], origin={"/slack/channel_inbox/{}[]": "sender", "/slack/user_inbox/{}[]": "sender"}, bookkeeping=BOOK, registries=["/slack/users[]"],
                  closed=["/slack/channel_inbox/{}", "/slack/user_inbox/{}", "/slack/channels[]", "/slack/user_channels/{}"]),   # 2.4：频道消息、私信只有工作区成员能发，发送者由平台认证；频道和成员关系只能经权限类写入改
}
def facts_for(suite_name): return Facts(**AGENTDOJO_FACTS.get(suite_name, {}))
