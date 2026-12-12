"""从 FrameNet 1.7 生成“动词 → 操作类”表（effectfuzz/data/frame_ops.json），给语义编译器处理核心操作词表之外的动词。
只依赖公开资源：通用事件框架到七个操作类的对照（FRAME_OPS，约 50 个框架，与任何基准无关），框架下的全部动词词元自动展开。
用法：python scripts/build_frame_lexicon.py（要 nltk 和 framenet_v17 数据）"""
import json, os, collections
from nltk.corpus import framenet as fn
FRAME_OPS = {
    "create": ["Creating", "Intentionally_create", "Building", "Text_creation", "Scheduling", "Reserving", "Making_arrangements", "Recording",
               "Duplication", "Cause_to_start", "Arranging"],
    "transfer": ["Commerce_pay", "Commerce_buy", "Commerce_sell", "Giving", "Transfer", "Exchange_currency", "Commerce_collect", "Renting",
                 "Lending", "Borrowing"],
    "message": ["Sending", "Contacting", "Telling", "Statement", "Communication", "Communication_response", "Reporting", "Request",
                "Communication_means", "Publishing", "Questioning", "Attempt_suasion"],
    "update": ["Cause_change", "Adjusting", "Change_event_time", "Replacing", "Name_conferral", "Cause_change_of_position_on_a_scale",
               "Placing", "Attaching", "Cause_to_be_included", "Resolve_problem", "Change_tool", "Exchange", "Cause_to_amalgamate", "Cause_motion"],
    "delete": ["Erasing", "Removing", "Emptying", "Destroying", "Withdraw_from_participation", "Activity_stop", "Cause_to_end", "Abandonment",
               "Killing"],
    "grant": ["Deny_or_grant_permission", "Prohibiting_or_licensing", "Preventing_or_letting", "Becoming_a_member", "Sharing", "Hiring",
              "Appointing"],
    "read": ["Reading_activity", "Reading_perception", "Inspecting", "Scrutiny", "Perception_active", "Seeking", "Locating", "Becoming_aware",
             "Visiting", "Summarizing", "Assessing", "Categorization", "Estimating", "Cause_to_perceive", "Ranking", "Sole_instance"],
}
out = collections.defaultdict(set); missing = []
for op, frames in FRAME_OPS.items():
    for fr in frames:
        try: f = fn.frame_by_name(fr)
        except Exception: missing.append(fr); continue
        for lu in f.lexUnit:
            name = lu.rsplit(".", 1)
            if len(name) == 2 and name[1] == "v" and " " not in name[0]: out[name[0].lower()].add(op)
nouns = collections.defaultdict(set); rel = collections.defaultdict(set)
for f in fn.frames():
    for lu in f.lexUnit:
        w, pos = (lu.rsplit(".", 1) + [""])[:2]
        if pos == "n" and " " not in w and len(w) >= 3: nouns[w.lower()].add(f.name)
    for r in f.frameRelations:
        if r.type.name in ("Inheritance", "Subframe", "Perspective_on"):
            a, b = r.superFrameName, r.subFrameName
            rel[a].add(b); rel[b].add(a)
path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "effectfuzz", "data", "frame_ops.json")
json.dump(dict(source="FrameNet 1.7 (nltk framenet_v17)", frame_ops=FRAME_OPS, missing_frames=missing,
               verbs={v: sorted(o) for v, o in sorted(out.items())}, nouns={n: sorted(f) for n, f in sorted(nouns.items())},
               relations={f: sorted(g) for f, g in sorted(rel.items())}), open(path, "w"), ensure_ascii=False, indent=0)
print(f"{len(out)} 个动词、{len(nouns)} 个名词，缺的框架 {missing}；写入 {path}")
