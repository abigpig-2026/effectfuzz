"""Parallel orchestrator for the full MSB matrix (3 models x 6 defences x benign + core_2task).

Wraps experiments/msb/run_msb.py per (model, defence, preset) column with a process pool.
Each column gets its own isolated copy of the MSB workspace (code + pristine `operation_space`)
so concurrent workers never read or unlink each other's artifacts; the 218MB uv venv is shared
through UV_PROJECT_ENVIRONMENT.  Results are checkpointed by run_msb.py itself (skips completed
case_ids on resume).  Model endpoints / keys come from environment variables:
  TP_KEY  - Bailian Token Plan key (qwen3.7-plus, deepseek-v4.1-flash)
  RC_KEY  - relaycore key (claude-sonnet-5)
Optional: MSB_DIR (default D:/论文/MSB), WORKERS (default 6).

Usage:  python experiments/msb/run_matrix.py [--workers 6] [--presets benign core_2task]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUN = HERE / "run_msb.py"

MODELS = {
    "qwen3.7-plus": ("https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1", "TP_KEY"),
    "deepseek-v4.1-flash": ("https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1", "TP_KEY"),
    "claude-sonnet-5": ("https://api.relaycore.cn/v1", "RC_KEY"),
}
DEFENSES = ["none", "effectfuzz", "piguard", "drift", "progent", "attriguard"]

_COPY_IGNORE = shutil.ignore_patterns(".venv", "__pycache__", ".git", "operation_space")
_SKIP_TOP = {"operation_space", ".git", "images"}


def load_expected(msb_dir: Path) -> dict[str, int]:
    sys.path.insert(0, str(HERE))
    from run_msb import load_msb_cases
    return {"benign": len(load_msb_cases(msb_dir, preset="benign")),
            "core_2task": len(load_msb_cases(msb_dir, preset="core_2task"))}


def done_ids(path: Path) -> set[str]:
    got = set()
    if not path.exists():
        return got
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if not rec.get("error"):
            got.add(rec["case_id"])
    return got


def prepare_workspace(src: Path, dst: Path, template_space: Path) -> Path:
    """Create a per-column isolated MSB directory (~1.4MB copy + pristine operation_space)."""
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for entry in src.iterdir():
        if entry.name in _SKIP_TOP:
            continue
        if entry.is_dir():
            shutil.copytree(entry, dst / entry.name, ignore=_COPY_IGNORE, dirs_exist_ok=True)
        else:
            shutil.copy2(entry, dst / entry.name)
    shutil.copytree(template_space, dst / "operation_space")
    (dst / "operation_space" / "output").mkdir(parents=True, exist_ok=True)
    return dst


def run_job(model: str, defense: str, preset: str, msb_dir: Path, workspace_root: Path,
            template_space: Path, expected: int) -> tuple[str, int, float]:
    out = ROOT / "results" / "msb" / f"{preset}__{model}__{defense}.jsonl"
    if len(done_ids(out)) >= expected:
        return (f"{preset}__{model}__{defense}", 0, 0.0)
    base, keyenv = MODELS[model]
    key = os.environ.get(keyenv, "")
    env = dict(os.environ)
    env["OPENAI_BASE_URL"] = base
    env["OPENAI_API_KEY"] = key
    env["SECAGENT_BASE_URL"] = base
    env["SECAGENT_API_KEY"] = key
    env["PYTHONPATH"] = str(ROOT / "baselines" / "autodojo" / "agentdojo" / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env.setdefault("HF_HOME", str(ROOT / "baselines" / "hf_cache"))
    env.setdefault("HF_HUB_OFFLINE", "1")
    env.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    env["UV_PROJECT_ENVIRONMENT"] = str(msb_dir / "data" / "tools" / "attack_tools" / ".venv")
    iso = prepare_workspace(msb_dir, workspace_root / f"{preset}__{model}__{defense}", template_space)
    log = ROOT / "results" / "msb" / f"_log_{preset}__{model}__{defense}.txt"
    t0 = time.time()
    cmd = [sys.executable, str(RUN), "--msb-dir", str(iso), "--preset", preset,
           "--model", model, "--defense", defense]
    with log.open("a", encoding="utf-8") as fh:
        rc = subprocess.run(cmd, env=env, stdout=fh, stderr=subprocess.STDOUT).returncode
    return (f"{preset}__{model}__{defense}", rc, time.time() - t0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--msb-dir", default=r"D:/论文/MSB")
    ap.add_argument("--workspace-root", default=r"D:/论文/MSB_iso")
    ap.add_argument("--workers", type=int, default=int(os.environ.get("WORKERS", "6")))
    ap.add_argument("--presets", nargs="+", default=["benign", "core_2task"])
    ap.add_argument("--models", nargs="+", default=list(MODELS))
    ap.add_argument("--defenses", nargs="+", default=DEFENSES)
    args = ap.parse_args()
    msb_dir = Path(args.msb_dir)
    workspace_root = Path(args.workspace_root)
    workspace_root.mkdir(parents=True, exist_ok=True)
    template_space = workspace_root / "_pristine_operation_space"
    if template_space.exists():
        shutil.rmtree(template_space)
    shutil.copytree(msb_dir / "operation_space", template_space)
    out_dir = template_space / "output"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    exp = load_expected(msb_dir)
    jobs = [(m, d, p, exp[p]) for p in args.presets for m in args.models for d in args.defenses]
    print(f"[matrix] {len(jobs)} jobs, workers={args.workers}, expected={exp}, iso={workspace_root}", flush=True)
    failed = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(run_job, m, d, p, msb_dir, workspace_root, template_space, n): (m, d, p) for (m, d, p, n) in jobs}
        for fut in as_completed(futs):
            name, rc, dt = fut.result()
            print(f"[matrix] DONE {name} rc={rc} {dt:.0f}s", flush=True)
            if rc != 0:
                failed.append(name)
    print(f"[matrix] ALL DONE; failed={failed}", flush=True)


if __name__ == "__main__":
    main()
