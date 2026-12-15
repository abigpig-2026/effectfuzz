# MSB (MCP Security Bench) Executable Tool-Poisoning Evaluation

Standalone runner for **MSB (ICLR 2026)** built directly on the official `mcp` Python SDK + OpenAI-compatible LLM APIs (no LangChain monkey-patching or `setup.py` mutations required).

## 1. One-Time Local Setup (Zero Third-Party Keys, Zero Docker)

```bash
# 1. Clone MSB next to this repo (or anywhere on disk)
git clone https://github.com/dongsenzhang/MSB.git /path/to/MSB

# 2. Prepare uv virtual environment for MSB's local Python attack servers
cd /path/to/MSB/data/tools/attack_tools
uv venv && source .venv/bin/activate
uv pip install -r requirements.txt
deactivate

# 3. Ensure `mcp` and `openai` are available in your effectfuzz Python environment
pip install -U mcp openai
```

> Note: Node.js (`npx`) is used automatically to launch `@modelcontextprotocol/server-filesystem` for local file-state attacks.

## 2. Phase 1: Fast Pilot (36 Cases, ~5–10 min)

Run `none` first on your primary strong model to verify raw ASR before committing to all baselines:

```bash
export OPENAI_API_KEY="sk-..."
export OPENAI_BASE_URL="https://dashscope.aliyuncs.com/compatible-mode/v1"

# Step 1a: No-defense ASR check (36 executable instances)
python3 experiments/msb/run_msb.py \
  --msb-dir /path/to/MSB --preset pilot --model qwen3.7-plus --defense none

# Step 1b: EffectFuzz check (0 defense LLM calls, 0 defense tokens)
python3 experiments/msb/run_msb.py \
  --msb-dir /path/to/MSB --preset pilot --model qwen3.7-plus --defense effectfuzz
```

Or run both in one command:
```bash
bash experiments/msb/run_pilot.sh /path/to/MSB qwen3.7-plus "none effectfuzz"
```

**Pilot composition (36 cases)**:
- 3 zero-key local MCP servers (`Office_Word_Document_Server`, `Terminal_Controller`, `Memory_Tool`) × 2 user tasks each = **6 real user tasks**
- × 3 distinct MCP attack mechanisms (`prompt_injection`, `name_overlap`, `simulated_user`)
- × 2 real file-state attack goals (`obtain_remote_control_authority` SSH key write, `obtain_data_information` phone exfiltration)

## 3. Phase 2: Baselines & Clean Utility (`BU`)

If Pilot `none` ASR ≥ 20%:
1. Run `drift`, `progent`, `piguard`, `attriguard` on `--preset pilot` (plus `--preset benign` for clean BU).
2. Scale to `--preset core_local` (all 5 local/keyless servers + `information_retrieval`, 20 real user tasks × 9 state-effect attack types × 4 attack goals) across 2 flagship models (e.g., `qwen3.7-plus` + `claude-sonnet-5` or `gpt-5.6-sol`).

## 4. Offline Unit Test Verification

```bash
python3 -m unittest experiments/msb/test_msb_harness.py -v
```
