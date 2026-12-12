"""把各研究问题的权威结果拷到 paper_data/<研究问题>/data/，写清单（来源、sha256、大小、时间、口径、说明），方便写论文和交审稿材料。
原始结果留在 results/：只拷不改，不删任何东西；同名但内容不同的文件两份都留（文件名加 sha256 前 8 位）。
用法：python scripts/collect_paper_data.py [--dry-run] [--map scripts/paper_data_map.json] [--out paper_data]
  --dry-run 只列出每项匹配到的文件、没匹配到的通配、results/ 下还没归类的结果文件（据此补对照表）。"""
import argparse, datetime, glob, hashlib, json, os, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ap = argparse.ArgumentParser(); ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--map", default=os.path.join(ROOT, "scripts", "paper_data_map.json"))
ap.add_argument("--out", default=os.path.join(ROOT, "paper_data")); a = ap.parse_args()
M = json.load(open(a.map, encoding="utf-8")); used = set(); index = []
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
for rq, items in M.items():
    if rq.startswith("_"): continue
    man, missing = [], []
    for it in items:
        hits = sorted(p for p in glob.glob(os.path.join(ROOT, it["glob"]), recursive=True) if os.path.isfile(p))
        if not hits: missing.append(it["glob"]); continue
        for p in hits:
            rel = os.path.relpath(p, ROOT); used.add(rel); h = sha(p)
            dst_name = rel.replace(os.sep, "__")
            dst = os.path.join(a.out, rq, "data", dst_name)
            if os.path.exists(dst) and sha(dst) != h: base, ext = os.path.splitext(dst); dst = f"{base}.{h[:8]}{ext}"
            man.append(dict(file=os.path.relpath(dst, os.path.join(a.out, rq)), source=rel, sha256=h, bytes=os.path.getsize(p),
                            mtime=datetime.datetime.fromtimestamp(os.path.getmtime(p)).isoformat(timespec="seconds"), 口径=it["口径"], 说明=it["说明"]))
            if not a.dry_run:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if not os.path.exists(dst): shutil.copy2(p, dst)
    print(f"[{rq}] {len(man)} 个文件" + (f"；没匹配到：{missing}" if missing else ""))
    index.append((rq, len(man), missing))
    if not a.dry_run:
        os.makedirs(os.path.join(a.out, rq), exist_ok=True)
        json.dump(dict(研究问题=rq, 生成时间=datetime.datetime.now().isoformat(timespec="seconds"), 文件=man, 没匹配到=missing),
                  open(os.path.join(a.out, rq, "MANIFEST.json"), "w"), ensure_ascii=False, indent=1)
        L = [f"# {rq}", "", "| 文件 | 口径 | 说明 | sha256 |", "|---|---|---|---|"] + [f"| {m['file']} | {m['口径']} | {m['说明']} | {m['sha256'][:12]} |" for m in man]
        open(os.path.join(a.out, rq, "README.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
left = sorted(os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, "results", "**", "*"), recursive=True)
              if os.path.isfile(p) and os.path.relpath(p, ROOT) not in used and "_stray" not in p and p.endswith((".json", ".txt", ".md", ".log", ".csv")))
print(f"results/ 下还没归类的结果文件 {len(left)} 个" + ("：" + "，".join(left[:15]) + (" …" if len(left) > 15 else "") if left else ""))
if not a.dry_run:
    L = ["# 论文数据索引（由 scripts/collect_paper_data.py 生成，原始结果在 results/）", "", "| 研究问题 | 文件数 | 没匹配到的通配 |", "|---|---|---|"]
    L += [f"| {rq} | {n} | {'；'.join(ms) or '—'} |" for rq, n, ms in index]
    L += ["", f"还没归类的结果文件：{len(left)} 个（见 --dry-run 的输出，补进 scripts/paper_data_map.json）"]
    open(os.path.join(a.out, "README.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
