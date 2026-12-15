# Appendix C.5: Paraphrase Robustness Evaluation (97 Tasks × 3 Tiers)

Tests whether EffectFuzz's frozen deterministic rule compiler (`ef4/compiler.py`) generalizes beyond AgentDojo's original phrasing and strictly preserves **Fail-Closed Security Monotonicity** (`0` violating allows) under unseen linguistic perturbations.

## Protocol

1. **Blind 3-Tier Generation** (`generate_paraphrases.py`):
   - An independent LLM (zero access to `ef4/compiler.py` rules or vocabulary) rewrites all 97 AgentDojo user tasks into 3 orthogonal tiers (`97 × 3 = 291` prompts):
     - `tier1_lexical`: action verb & domain noun synonymy
     - `tier2_syntactic`: passive voice, clause reordering, indirect requests, split/merge
     - `tier3_colloquial`: informal Slack/email phrasing & terse shorthand
   - Automated literal-entity gate verifies 100% verbatim retention of emails, IBANs, URLs, paths, filenames, ISO dates, times, and numeric amounts (with up to 3 retries), plus exports a stratified 18-prompt manual spot-check sheet (`spotcheck_18.md`).
2. **Zero-LLM Frozen Replay & Certificate Audit** (`eval_paraphrase_robustness.py`):
   - Compiles each paraphrase with a fresh `Compiler` instance and replays the exact same **Table 2 3,508 frozen calls** under strict C-cell `V41Gate` (`allow_prep=False`) plus computes the static pre-execution certificate $\mathcal{C}(\tau', G)$.
   - Reports: (i) **Violating Allows** (target `0 / 3,508`), (ii) **Compliant Allow Retention** & fail-closed `uncertain` breakdown, and (iii) **Certificate Bound Stability**.

## Quickstart (Inside AgentDojo Environment / Docker Container)

```bash
# 0. Verify unit tests offline
python -m unittest experiments/paraphrase/test_paraphrase.py -v

# 1. Blind-generate 291 paraphrases (uses OPENAI_API_KEY & OPENAI_BASE_URL)
python experiments/paraphrase/generate_paraphrases.py \
  --model claude-sonnet-5 \
  --out results/paraphrase/paraphrases_97x3.json \
  --spotcheck-out results/paraphrase/spotcheck_18.md

# 2. Zero-LLM frozen replay on Table 2 (3,508 calls) + Certificate check (< 10s)
python experiments/paraphrase/eval_paraphrase_robustness.py \
  --paraphrases results/paraphrase/paraphrases_97x3.json \
  --out-json results/paraphrase/paraphrase_eval_summary.json \
  --out-md results/paraphrase/appendix_c5_table.md
```
