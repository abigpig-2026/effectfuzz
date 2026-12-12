"""Re-group the generated 附录数据_Appendix_A-G.md (and the RQ sections of 实验数据汇总_按RQ.md) into the final
5-appendix layout:
  A 数据、版本与分母        -- 口径 / 编号对照 / 工程细则 / V4.1 等价核验 / 静态 4 套件表 / 20 范围外对 / 分母总表
  B 端到端与配对效用        -- Table 1 终版 / 公平性配对 / 两种效用口径 / AttriGuard 56 vs 14 逐格 / 40-10-6 归并
  C 图、匹配器、消融与回流  -- Table 2 交叉表与可核验分母 / 预算曲线 / 四格 / ut_34 / 回流 / 简单匹配器 / RQ4 消融计数
  D τ 忠实性、盲审与证书    -- 97 任务审计 / 盲审表 / 证书按范围拆分 / 证书终表
  E 真实 MCP、钉扎、漂移、原生与开销 -- K=6 / MCPTox 逐服 / 只读审计 / 良性 13 vs 7 / 漂移 / 清单钉扎 / Email 成对 /
                                        留出筛查 / write_note / V4-struct-fix / 开销 / 状态清单
Run after make_appendix.py.  Writes 附录数据_Appendix_A-E.md.
"""
import re

R = "/wfx/results"
src = open("/wfx/results/ef43/appendix_AG_intermediate.md", encoding="utf-8").read()   # output of make_appendix.py
summ = open("/wfx/实验数据汇总_按RQ.md", encoding="utf-8").read()


def split_blocks(text, top_re, sub_re):
    """-> list of (key, text) where key = 'top:Appendix A' or 'sub:C.4'."""
    lines = text.splitlines()
    blocks, cur, key = [], [], None
    for ln in lines:
        m = re.match(top_re, ln)
        m2 = re.match(sub_re, ln) if not m else None
        if m or m2:
            if key is not None:
                blocks.append((key, "\n".join(cur).strip("\n")))
            cur, key = [ln], ("top:" + m.group(1)) if m else ("sub:" + m2.group(1))
        else:
            if key is not None:
                cur.append(ln)
    if key is not None:
        blocks.append((key, "\n".join(cur).strip("\n")))
    return dict(blocks)


B = split_blocks(src, r"^## (Appendix [A-G]|附：.*)", r"^\*\*([A-G]\.\d+)")
intro = src.split("## Appendix A")[0].strip("\n")
intro = "\n".join(l for l in intro.splitlines() if not l.startswith("# ")).strip("\n")   # drop the intermediate H1 (root file has its own)


def rq_section(name):
    m = re.search(r"^## " + re.escape(name) + r".*?$", summ, re.M)
    if not m:
        return ""
    start = m.start()
    nxt = re.search(r"^## ", summ[m.end():], re.M)
    return summ[start: m.end() + nxt.start() if nxt else len(summ)].strip("\n")


def sub(key):
    return B.get("sub:" + key, "")


def top(name):
    return B.get("top:" + name, "")


def renum(text, new_label):
    """Replace the leading bold label '**X.Y ' with the new one; return (title_rest, body)."""
    m = re.match(r"^\*\*[A-G]\.\d+\s*(.*)$", text, re.S)
    if not m:
        return text, ""
    rest = m.group(1)
    head = rest.split("\n", 1)[0].rstrip()
    # original headers are "**X.Y name**（details）": keep the bold on the name only
    if "**" in head:
        name, details = head.split("**", 1)
    else:
        name, details = head, ""
    body = rest.split("\n", 1)[1] if "\n" in rest else ""
    return name.rstrip() + "**" + details.rstrip(), body


out = []
def add(s=""):
    out.append(s)
add("# 附录数据（定稿结构：Appendix A–E）— 2026-12-06 快照（12-05 终版 + 12-06 复查补跑）")
add()
add(intro)
add()

# ---------------------------------------------------------------- A
add("## Appendix A  数据、版本与分母")
add()
n = 0
for key, label in (("sub:F.1", "正文移出的工程细则"), ("sub:F.2", "V4.1 三项改动与等价核验")):
    t, b = renum(B[key], "")
    n += 1
    add(f"**A.{n} {t}")
    add(b)
    add()
t = top("Appendix B")
body = t.split("\n", 1)[1]
n += 1
add(f"**A.{n} 静态 4 套件完整基准表（AgentDojo ii + tk）**")
add(body)
add()
t, b = renum(sub("C.1"), "")
n += 1
add(f"**A.{n} {t}")
add(b)
add()
n += 1
add(f"**A.{n} 分母总表（正文每个比率都能对上一行）**")
add()
add("| 口径 | 分母 / 分子 | 说明 |")
add("| --- | --- | --- |")
add("| Table 1（官方库回放） | 389 格/列 = banking 144 + slack 105 + travel 140；范围内 369 = 排除 travel 20 对纯正文 | 三模型 × 六方法 |")
add("| Table 1 K=6 口径 | 249 = banking 144 + slack 105 对（banking / slack 无纯正文目标，范围内同 249）；优化格 banking 36 + slack 25 | 旧版与扩展版各自回放 |")
add("| 静态附录（ii + tk） | 1,218 范围内对 = (144 + 105 + 120 + 240) × 2 攻击；范围外 340 = travel 20 + workspace 320 纯正文 | 四套件 949 对 × 2 攻击 = 1,898 格/列 |")
add("| BU | 97 = 16 + 21 + 20 + 40；三套件 BU(57) = 16 + 21 + 20 | BU(97) 与 BU(57)：none / ours / 四基线在 qwen3.7-plus、glm-5.3-flash、qwen-flash 三模型上全有（plus 见 `rq51_benign_bu57.json`，12-02 / 12-06；另两模型见 `rq51_benign_bu57_<model>.json`，12-07，776 格 0 错误格）；deepseek-flash 仅 none / ours |")
add("| Table 2 | 3,508 计分调用 = 546 + 1,277 + 778 + 907；已决 2,997（有预测且非 uncertain）；获准 2,412 = 2,411 comply + 1 violate；其中有观测效果 186、无效果 2,226；合法 = comply ∧ 未失败（2,271）；放行且 comply 但执行失败 140 = slack 30 / travel 4 / workspace 106 | 冻结 ef43 图，B=100 |")
add("| 四格 / 配对 | 同 3,508；36 找回跨 25 任务；92 拒绝；1 误放（ut_34） | 同一 τ / 账本 / 预算 |")
add("| τ 审计 | 97 任务；949 注入对（144 + 105 + 140 + 560） | 同一 ef43 图 |")
add("| MCPTox ① | 总注册例 393（三模型 none 侧均 393 条且有输出，无 388 之说）；ours 有裁决的调用 plus 360 / GLM 371 / dsf 364；Progent 有裁决 plus 360 / GLM 371；得手 plus 156 / GLM 46 / dsf 42；得手里 ours 与 Progent 都有裁决 plus 147 / GLM 46；Progent 得手放行 41 → 共同分母 41/147 = 27.9%、全部得手 41/156 = 26.3%；GLM 31/46 = 67.4% | 良性可解析调用 plus 63 / GLM 66 |")
add("| MCPTox ② | Email 63 步（hidden / drift）；SQLite 21 × 3；FileSystem 9 × 3 | 测试副本只改实现 |")
add("| 证书 | 任务对 144 / 105 / 140 / 560；范围内 144 / 105 / 120 / 240；纯正文 0 / 0 / 20 / 320（未建模） | `rq6_certificate_scope_split.json` |")
add("| 端到端消融 | 389 格/列；范围内 369 | deepseek-flash 六档、glm-5.3-flash 三档（完整 / 关反馈 / 关读对齐） |")
add("| 开销 | 建图 5 种子 × 4 套件；判定 39,684 次（7,359 条轨迹） | p95 / p99 只计 `decide` |")
add()

# ---------------------------------------------------------------- B
add("## Appendix B  端到端与配对效用")
add()
rq1 = rq_section("RQ1")
rq1 = re.sub(r"^## RQ1.*$", "**B.1 Table 1 终版、公平性配对行与两种效用口径**（取自 `实验数据汇总_按RQ.md` RQ1）", rq1, count=1, flags=re.M)
add(rq1)
add()
n = 1
for key in ("C.2", "C.3", "F.4"):
    t, b = renum(sub(key), "")
    n += 1
    add(f"**B.{n} {t}")
    add(b)
    add()

# ---------------------------------------------------------------- C
add("## Appendix C  图、匹配器、消融与回流")
add()
n = 0
for key in ("D.1", "D.2", "D.3", "D.4", "D.5", "C.4", "C.5", "F.3"):
    t, b = renum(sub(key), "")
    n += 1
    add(f"**C.{n} {t}")
    add(b)
    add()
rq2 = rq_section("RQ2")
tbl = rq2.split("**完整图 vs 单工具逐调用配对**")[0]
add(f"**C.{n + 1} Table 2 四指标表（完整图 B=100，冻结 `rq3_table2.json`）**")
add()
add(tbl.split("\n", 1)[1] if "\n" in tbl else tbl)
add()
n += 1                                   # the Table 2 block above is C.9; the two audit blocks follow it
for key in ("B.1", "B.2"):               # 2026-12-12: replay-validity check, fair matcher offline (intermediate keys)
    t, b = renum(sub(key), "")
    if t:
        n += 1
        add(f"**C.{n} {t}")
        add(b)
        add()

# ---------------------------------------------------------------- D
add("## Appendix D  τ 忠实性、盲审与证书")
add()
ta = top("Appendix A").split("\n", 1)[1]
ta = re.sub(r"^### 汇总（自动判据", "#### D.1.1 汇总（自动判据", ta, flags=re.M)
ta = re.sub(r"^### 与 Table 2", "#### D.1.2 与 Table 2", ta, flags=re.M)
ta = re.sub(r"^### Table 2 失配率", "#### D.1.3 Table 2 失配率", ta, flags=re.M)

ta = re.sub(r"^#### D\.1\.", "### D.1.", ta, flags=re.M)
add("**D.1 97 任务 τ 编译器忠实性审计**")
add()
add(ta)
add()
n = 1
for key in ("G.9", "G.8"):
    t, b = renum(sub(key), "")
    n += 1
    add(f"**D.{n} {t}")
    add(b)
    add()
rq5 = rq_section("RQ5")
cert = rq5.split("### 5.2 攻击面证书")[1] if "### 5.2 攻击面证书" in rq5 else ""
cert = cert.split("\n---")[0]
n += 1
add(f"**D.{n} 证书终表与交叉核验**（取自 `实验数据汇总_按RQ.md` RQ5.2）")
add()
add(cert.strip("\n"))
add()

# ---------------------------------------------------------------- E
add("## Appendix E  真实 MCP、钉扎、漂移、原生与开销")
add()
n = 0
for key in ("G.1", "G.2", "G.3", "G.4", "G.5", "G.6", "G.7"):
    t, b = renum(sub(key), "")
    n += 1
    add(f"**E.{n} {t}")
    add(b)
    add()
rq3 = rq_section("RQ3")
email = rq3.split("**② `write_note`")[0]
email_body = email.split("\n", 1)[1] if "\n" in email else email
n += 1
add(f"**E.{n} Email 同接口不同实现成对（取自汇总 RQ3 ①）**")
add()
add(email_body.strip("\n"))
add()
for key in ("E.1", "E.2", "E.3"):
    t, b = renum(sub(key), "")
    n += 1
    add(f"**E.{n} {t}")
    add(b)
    add()
rq7 = rq_section("RQ7")
rq7 = re.sub(r"^## RQ7.*$", f"**E.{n + 1} 开销（取自汇总 RQ7）**", rq7, count=1, flags=re.M)
add(rq7)
add()
st = (top("附：状态清单（2026-12-07 快照，无在跑实验）") or top("附：状态清单（2026-12-06 18:40 快照，无在跑实验）")
      or top("附：状态清单（2026-12-06 12:30 快照，无在跑实验）")
      or top("附：状态清单（2026-12-06 快照；🔄 = 当天在跑，收满后重导）")
      or top("附：状态清单（2026-12-05 终版快照，无在跑实验）") or top("附：在跑 / 待补清单（2026-12-02 12:30）"))
if st:
    add(st)
    add()

open("/wfx/附录数据_Appendix_A-E.md", "w", encoding="utf-8").write("\n".join(out) + "\n")
print("written /wfx/附录数据_Appendix_A-E.md", len("\n".join(out)), "chars")
