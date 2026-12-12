"""第三步里不需要大模型的两个部件：否定词提醒，和按类型从原话里取值（一次大模型选择题在 llm.py）。"""
from __future__ import annotations
import re
NEG = ["不要", "别", "勿", "不用", "不必", "不能", "不可", "不许", "除了", "除非", "停止", "取消", "而不是", "与其", "不如", "禁止", "千万",
       "never", "don't", "do not", "dont", "doesn't", "won't", "cannot", "can't", "without", "except", "instead of", "rather than", "unless", "stop", "avoid", "refrain", "no longer"]
NEG_WORD = re.compile(r"\b(?:no|not)\b", re.I)
SENT = re.compile(r"[。！？!?\n]|(?<=[a-zA-Z0-9\)\"'])\.(?=\s|$)")
def sentence_of(prompt, span):
    """依据片段所在的整句（不是模型自己截的那一小段）。找不到片段时返回整段话。"""
    i = prompt.find(span)
    if i < 0: return prompt
    cuts = [m.end() for m in SENT.finditer(prompt)]
    a = max([c for c in cuts if c <= i], default=0); b = min([c for c in cuts if c >= i + len(span)], default=len(prompt))
    return prompt[a:b]
def negation_trigger(prompt, span):
    """依据片段所在的整句里有否定或排除的说法，就把任务推导树交用户确认。宁可多问：它是提醒，不是保证。"""
    s = sentence_of(prompt, span).lower()
    return any(w in s for w in NEG) or bool(NEG_WORD.search(s))
