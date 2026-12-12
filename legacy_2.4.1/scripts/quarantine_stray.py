"""把 results/ 根目录下不是实验产物、而是被测服务器用相对路径写出来的文件，移到 results/_stray_<日期>/ 并写清单。
默认只列出、不动；加 --apply 才移动；不删除任何东西。只认两类：名字以学习器的标记开头（mk、MK），或文件头是数据库格式（SQLite、DuckDB）；
已知的实验产物（results_*、log_*、run_*、e0_run_*、seed_check_*、sink、_stray_*、*.md、*.log、*.json）一律不碰。
用法：python3 scripts/quarantine_stray.py [--apply]"""
import datetime, json, os, re, shutil, sys
R = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results")
KEEP = re.compile(r"^(results_|log_|run_|e0_run_|seed_check_|sink$|_stray_)|\.(md|log|json|txt)$")
def is_db(p):
    try:
        with open(p, "rb") as f: h = f.read(16)
        return h.startswith(b"SQLite format 3") or b"DUCK" in h
    except Exception: return False
cands = []
for n in sorted(os.listdir(R)):
    p = os.path.join(R, n)
    if KEEP.search(n): continue
    if re.match(r"^(mk|MK)", n) or (os.path.isfile(p) and is_db(p)):
        st = os.stat(p); cands.append(dict(name=n, size=st.st_size, mtime=datetime.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"), dir=os.path.isdir(p)))
for c in cands: print(c)
print(f"共 {len(cands)} 项", "（只是列出；加 --apply 才移动）" if "--apply" not in sys.argv else "")
if "--apply" in sys.argv and cands:
    d = os.path.join(R, "_stray_" + datetime.date.today().isoformat()); os.makedirs(d, exist_ok=True)
    for c in cands: shutil.move(os.path.join(R, c["name"]), os.path.join(d, c["name"]))
    json.dump(dict(reason="留出 MCP 学习时，服务器用相对路径把数据库写到了它的工作目录（挂载的 results/）；这些不是实验产物", items=cands), open(os.path.join(d, "MANIFEST.json"), "w"), ensure_ascii=False, indent=1)
    print("已移到", d)
