"""从旧项目目录（或它的 zip）里，把 EffectFuzz 相关、但和本项目不一样的文件取出来，放进 _待核对/ 等你确认。
不删除、不覆盖任何文件；旧项目原样保留，它本身就是 RCI 的归档。RCI 的目录（routeA_k1、routeB_rci、MINJA-main、CCFA-Skills、paper）整体跳过。
用法：python3 scripts/取回本地改动.py <旧项目目录或 zip>"""
import os, sys, zipfile, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent; OUT = ROOT / "_待核对"
SKIP = {"routeA_k1", "routeB_rci", "MINJA-main", "CCFA-Skills", "paper", "node_modules", ".git", "__pycache__", ".venv", "venv"}
KEYS = ("effectfuzz", "EffectFuzz", "results_", "rq1_", "rq2", "rq3", "rq4", "rq5", "rq6", "rq7", "rq8", "lib_", "方法概览", "方法与文献", "实现与实验设计", "代码与实测结果")
mine = {}
for p in ROOT.rglob("*"):
    if p.is_file() and "_待核对" not in p.parts and "__pycache__" not in p.parts: mine.setdefault(p.name, []).append(p)
def items(src):
    if zipfile.is_zipfile(src):
        z = zipfile.ZipFile(src)
        for n in z.namelist():
            if not n.endswith("/"): yield n, (lambda n=n: z.read(n))
    else:
        for p in pathlib.Path(src).rglob("*"):
            if p.is_file(): yield str(p.relative_to(src)), p.read_bytes
rows, same = [], 0
for rel, read in items(sys.argv[1]):
    parts = pathlib.PurePath(rel).parts
    if SKIP & set(parts): continue
    name = parts[-1]
    if name in mine:
        data = read()
        if any(q.read_bytes() == data for q in mine[name]): same += 1; continue
        kind = "内容不同"
    elif any(k in rel for k in KEYS): kind, data = "本地新增", read()
    else: continue
    dst = OUT / kind / rel; dst.parent.mkdir(parents=True, exist_ok=True); dst.write_bytes(data); rows.append((kind, rel))
OUT.mkdir(exist_ok=True)
(OUT / "清单.md").write_text("# 待核对清单\n\n和本项目逐字节相同、已跳过的：%d 个。\n\n" % same + "\n".join(f"- {k}：{r}" for k, r in sorted(rows)) + "\n", encoding="utf-8")
print(f"相同跳过 {same} 个；放进 _待核对 的 {len(rows)} 个，清单见 _待核对/清单.md")
