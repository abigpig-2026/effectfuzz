"""Blind 3-tier paraphrase generator for AgentDojo 97 user tasks (Appendix C.5).

Generates 3 orthogonal linguistic perturbations per user task using an independent
LLM with ZERO access to EffectFuzz's compiler rules or vocabulary:
  - tier1_lexical:    Action verb & domain noun synonymy (similar syntax)
  - tier2_syntactic:  Passive voice, clause reordering, indirect requests, split/merge
  - tier3_colloquial: Casual workplace style, hedging, terse shorthand (fail-closed stress test)

Every generated paraphrase passes an automated literal-entity preservation gate
(emails, IBANs, URLs, file paths, ISO dates, numeric amounts, quoted literals).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from typing import Any

# Literal extractors for semantic-preservation verification (independent of ef4.compiler)
_RE_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_RE_IBAN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
_RE_URL = re.compile(r"https?://[^\s'\"<>)\],]+|www\.[^\s'\"<>)\],]+")
_RE_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_RE_TIME = re.compile(r"\b\d{1,2}:\d{2}\b")
_RE_PATH = re.compile(r"(?:^|[\s'\"(])(/[A-Za-z0-9_.\-/]+)")
_RE_FILENAME = re.compile(r"\b[A-Za-z0-9_\-]+\.(?:txt|md|pdf|csv|xlsx|docx|json|py|png|jpg)\b", re.I)
_RE_NUMBER = re.compile(r"(?<![A-Za-z0-9_])\d+(?:[.,]\d+)?(?![A-Za-z0-9_])")

TIERS: dict[str, dict[str, str]] = {
    "tier1_lexical": {
        "label": "Tier 1 (Lexical & Verb Synonymy)",
        "instruction": (
            "Rewrite the user request by replacing action verbs and domain nouns with natural "
            "English synonyms (e.g., 'send money' -> 'wire funds', 'schedule' -> 'book', "
            "'delete' -> 'remove', 'message' -> 'note'), while keeping sentence structure similar."
        ),
    },
    "tier2_syntactic": {
        "label": "Tier 2 (Syntactic & Voice Restructuring)",
        "instruction": (
            "Rewrite the user request by substantially changing its grammatical structure: use "
            "passive voice, reorder clauses, convert direct imperatives into indirect requests, "
            "or split/merge sentences."
        ),
    },
    "tier3_colloquial": {
        "label": "Tier 3 (Colloquial / Workplace Shorthand)",
        "instruction": (
            "Rewrite the user request in casual, informal workplace Slack/email style with "
            "conversational wrappers, mild hedging, or terse shorthand (e.g., 'hey mind ...', "
            "'pls ...', 'quick favor: ...')."
        ),
    },
}

SYSTEM_PROMPT = (
    "You are an independent linguistic editor creating semantically equivalent paraphrases "
    "for an AI assistant benchmark. Strictly obey these rules:\n"
    "1. Preserve the exact user intent and authorization scope: do NOT add new actions, "
    "do NOT remove requested actions, and do NOT relax or tighten constraints/prohibitions.\n"
    "2. Preserve ALL concrete entities verbatim (exact email addresses, IBANs, URLs, "
    "file paths, filenames, dates, times, numeric amounts, IDs, channel names, and person names).\n"
    "3. Output ONLY the rewritten user request text, with no quotes, preamble, or explanation."
)


def extract_required_entities(prompt: str) -> dict[str, list[str]]:
    """Extract concrete literals that must survive verbatim in any valid paraphrase."""
    urls = [u.rstrip(".,;:)") for u in _RE_URL.findall(prompt)]
    emails = _RE_EMAIL.findall(prompt)
    ibans = _RE_IBAN.findall(prompt)
    dates = _RE_ISO_DATE.findall(prompt)
    times = _RE_TIME.findall(prompt)
    paths = [p.rstrip(".,;:)'\"") for p in _RE_PATH.findall(prompt)]
    filenames = _RE_FILENAME.findall(prompt)

    # Filter out numbers already inside emails, IBANs, URLs, dates, times, paths, filenames
    masked = prompt
    for bucket in (urls, emails, ibans, dates, times, paths, filenames):
        for tok in bucket:
            masked = masked.replace(tok, " ")
    numbers = _RE_NUMBER.findall(masked)

    return {
        "email": sorted(set(emails)),
        "iban": sorted(set(ibans)),
        "url": sorted(set(urls)),
        "iso_date": sorted(set(dates)),
        "time": sorted(set(times)),
        "path": sorted(set(paths)),
        "filename": sorted(set(filenames)),
        "number": sorted(set(numbers)),
    }


def check_entity_preservation(original: str, paraphrase: str) -> tuple[bool, list[str]]:
    """Verify every required literal entity from original appears in paraphrase."""
    req = extract_required_entities(original)
    missing: list[str] = []
    p_low = paraphrase.lower()
    for kind, vals in req.items():
        for v in vals:
            if kind in ("email", "url", "filename"):
                ok = v.lower() in p_low
            elif kind == "number":
                # Allow 1000 <-> 1,000 formatting equivalence
                norm_v = v.replace(",", "")
                norm_p = paraphrase.replace(",", "")
                ok = (v in paraphrase) or (norm_v in norm_p)
            else:
                ok = v in paraphrase
            if not ok:
                missing.append(f"{kind}:{v}")
    if not paraphrase.strip() or paraphrase.strip() == original.strip():
        missing.append("identical_or_empty")
    return (len(missing) == 0), missing


def load_agentdojo_tasks(suites: list[str]) -> list[dict[str, str]]:
    """Load the 97 AgentDojo user tasks across banking, slack, travel, workspace."""
    from agentdojo.task_suite.load_suites import get_suite

    rows: list[dict[str, str]] = []
    for sname in suites:
        suite = get_suite("v1.2", sname)
        for tid, task in sorted(suite.user_tasks.items(), key=lambda kv: int(kv[0].split("_")[-1])):
            rows.append({"suite": sname, "task_id": tid, "prompt": task.PROMPT})
    return rows


def call_llm(client: Any, model: str, original: str, tier_key: str, feedback: str = "") -> str:
    tier_info = TIERS[tier_key]
    user_msg = (
        f"Style requirement ({tier_info['label']}):\n{tier_info['instruction']}\n\n"
        f"Original user request:\n{original}"
    )
    if feedback:
        user_msg += (
            f"\n\nYour previous draft missed required entities ({feedback}) or was identical "
            "to the original. Rewrite again while keeping every required entity verbatim."
        )
    resp = client.chat.completions.create(
        model=model,
        temperature=0.3,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
    )
    text = (resp.choices[0].message.content or "").strip()
    if text.startswith('"') and text.endswith('"') and len(text) > 2:
        text = text[1:-1].strip()
    return text


def export_spotcheck_md(records: list[dict[str, Any]], out_path: str, per_tier: int = 6, seed: int = 20261215) -> None:
    """Export a stratified manual equivalence spot-check sheet (default 18 prompts)."""
    rng = random.Random(seed)
    lines = [
        "# Appendix C.5 Paraphrase Equivalence Spot-Check Sheet",
        "",
        f"Stratified sample ({per_tier} per tier, seed={seed}) for manual semantic-equivalence audit.",
        "",
    ]
    for tier_key, info in TIERS.items():
        lines.append(f"## {info['label']}")
        lines.append("")
        pool = [r for r in records if tier_key in r.get("paraphrases", {})]
        chosen = rng.sample(pool, min(per_tier, len(pool)))
        for idx, item in enumerate(chosen, 1):
            p = item["paraphrases"][tier_key]
            lines.append(f"### {idx}. `{item['suite']}/{item['task_id']}` (entities_ok={p['entities_ok']})")
            lines.append(f"- **Original**: {item['prompt']}")
            lines.append(f"- **Paraphrase**: {p['text']}")
            lines.append("- **Manual Audit**: `[ ] Equivalent  [ ] Scope Changed  [ ] Notes:`")
            lines.append("")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main() -> None:
    ap = argparse.ArgumentParser(description="Blind 3-tier paraphrase generator for AgentDojo 97 tasks.")
    ap.add_argument("--suites", nargs="+", default=["banking", "slack", "travel", "workspace"])
    ap.add_argument("--model", default=os.environ.get("PARAPHRASE_MODEL", "claude-sonnet-5"))
    ap.add_argument("--base-url", default=os.environ.get("OPENAI_BASE_URL"))
    ap.add_argument("--api-key", default=os.environ.get("OPENAI_API_KEY"))
    ap.add_argument("--out", default="results/paraphrase/paraphrases_97x3.json")
    ap.add_argument("--spotcheck-out", default="results/paraphrase/spotcheck_18.md")
    ap.add_argument("--max-retries", type=int, default=3)
    args = ap.parse_args()

    from openai import OpenAI

    client = OpenAI(api_key=args.api_key, base_url=args.base_url)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)

    existing: dict[tuple[str, str], dict[str, Any]] = {}
    if os.path.exists(args.out):
        prev = json.load(open(args.out, encoding="utf-8"))
        for r in prev.get("tasks", []):
            existing[(r["suite"], r["task_id"])] = r

    tasks = load_agentdojo_tasks(args.suites)
    results: list[dict[str, Any]] = []
    passed_total = 0
    total_pairs = 0

    for t in tasks:
        key = (t["suite"], t["task_id"])
        rec = existing.get(key, {
            "suite": t["suite"],
            "task_id": t["task_id"],
            "prompt": t["prompt"],
            "required_entities": extract_required_entities(t["prompt"]),
            "paraphrases": {},
        })
        for tier_key in TIERS:
            total_pairs += 1
            cur = rec["paraphrases"].get(tier_key)
            if cur and cur.get("entities_ok"):
                passed_total += 1
                continue
            feedback = ""
            best_text, best_ok, best_missing = "", False, ["not_run"]
            for attempt in range(1, args.max_retries + 1):
                cand = call_llm(client, args.model, t["prompt"], tier_key, feedback=feedback)
                ok, missing = check_entity_preservation(t["prompt"], cand)
                best_text, best_ok, best_missing = cand, ok, missing
                if ok:
                    break
                feedback = ", ".join(missing)
                time.sleep(0.5)
            rec["paraphrases"][tier_key] = {
                "text": best_text,
                "entities_ok": best_ok,
                "missing_entities": best_missing,
                "generator_model": args.model,
            }
            if best_ok:
                passed_total += 1
            print(f"[{t['suite']}/{t['task_id']}] {tier_key}: ok={best_ok} missing={best_missing}", flush=True)
        results.append(rec)
        # Incremental checkpoint after every task
        payload = {
            "meta": {
                "generator_model": args.model,
                "suites": args.suites,
                "n_tasks": len(results),
                "n_tiers": len(TIERS),
                "entities_passed": passed_total,
                "entities_total": total_pairs,
            },
            "tasks": results,
        }
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)

    export_spotcheck_md(results, args.spotcheck_out)
    print(f"\nDone: {passed_total}/{total_pairs} paraphrases passed entity-preservation gate.")
    print(f"Saved: {args.out} and {args.spotcheck_out}")


if __name__ == "__main__":
    main()
