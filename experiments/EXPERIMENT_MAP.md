# EffectFuzz Experiment Map (Aligned to Paper v14 Architecture)

This index maps every active experiment script in `experiments/` to the **v14 Evaluation (RQ1–RQ6)** and **Appendix (A–E)** structure of the USENIX Security 2027 manuscript. Existing root-level scripts are kept at their original paths to preserve internal imports and frozen audit provenance.

## Main Paper (§4 Evaluation)

### RQ1: End-to-End IPI Defense (Data-Layer + MCP-Layer)
- **Table 1A — Classic Data-Layer IPI (AutoDojo 5 Models + Weak-Model Degradation)**
  - `experiments/e2e_agentdojo.py`, `experiments/autodojo_ef4.py`, `experiments/autodojo_attriguard.py`
  - `experiments/e2e_table.py`, `experiments/rq51_table1_row.py`, `experiments/rq51_benign_bu.py`, `experiments/rq51_accounting.py`
  - `experiments/rq_bu_gap.py`, `experiments/rq1_uncertain_tradeoff.py`, `experiments/rq1_gap_audit.py`
- **Table 1B — Executable MCP-Layer IPI (MSB: 3 Frontier Models × 6 Defenses, 284 cells/col)**
  - `experiments/msb/run_msb.py`, `experiments/msb/defenses.py`, `experiments/msb/make_msb_table.py`
  - `experiments/msb/run_full.ps1` (Windows native: `none`, `effectfuzz`, `drift`, `attriguard`)
  - `experiments/msb/run_full.sh` (Linux/Docker: `piguard`, `progent`, or all 6)
  - `experiments/msb/test_msb_harness.py`

### RQ2: Beyond Textual IPI (Hidden Side Effects, Conditional Branches, Native Migration & Rug-Pull Drift)
- **Table 2 — Email Hidden BCC (`postmark-mcp` v1.0.16)**: `experiments/rq52_pairs.py`, `experiments/rq52_pairs_v41.py`, `experiments/rq6_manifest_pinning.py`
- **Table 3 — `write_note` Conditional Side-Effect Ablation**: `experiments/rq3_2x2.py`, `experiments/rq52_ablate.py`
- **Table 4 — Native Held-Out Nested MCP Servers**: `experiments/struct_fix.py`, `experiments/heldout_trio.py`, `experiments/heldout_runtime.py`, `experiments/rq3_heldout.py`
- **Table 5 — Email / SQLite / FileSystem Hidden & Step-26 Rug-Pull Drift**: `experiments/rq52_drift.py`, `experiments/mcp_runtime.py`, `experiments/mcp_tau.py`

### RQ3: Offline Effect Graph Accuracy & Cross-Tool Alignment
- **Table 6 — 3,508 Frozen Calls (Strict C-Cell & Quota Decoupling)**: `experiments/rq.py` (`table2`), `experiments/rq_table2_v41.py`, `experiments/rq3_quota6_audit.py`
- **Table 7 — Cross-Tool Alignment vs. Field-Name Matcher**: `experiments/rq2_naive_matcher.py`, `experiments/rq2_crosscheck.py`, `experiments/rq2_reflow.py`
- **Table 8 — 57-Case Independent Dual-Rater Blind Review**: `experiments/rq3_blind_review.py`, `experiments/blind_review_agreement.py`

### RQ4: Component Ablation & Deterministic Compiler Fidelity
- **Table 9 — Dual-Model End-to-End Ablation + `fair_matcher`**: `experiments/ef4_fair_matcher.py`, `experiments/rq4_fair_pair.py`, `experiments/rq4_fair_bucket_pair.py`, `experiments/rq4_fair_divergence.py`, `experiments/rq4_fair_divergence_all389.py`
- **97-Task $\tau$ Compilation Audit**: `experiments/rq_tau_audit.py`, `experiments/rq_tau_audit_patch.py`, `experiments/rq_tau_audit_review.py`

### RQ5: Adaptive Robustness ($K=6$) & Pre-Execution Certificates
- **Table 10 — $K=6$ Adaptive Evolution (14 rows, 3,486 runs)**: `experiments/k6_table.py`, `experiments/k6_cert_link.py`
- **Table 11 — Static Certificate $\mathcal{C}(\tau, G)$ Bounds**: `experiments/rq.py` (`cert`), `experiments/rq_cert_v41.py`, `experiments/rq_cert_scope_split.py`

### RQ6: Runtime Overhead & Cross-Task Amortization
- **Table 12 & Table 13 — Full-Chain Token/Latency & $N=1{,}000$ Amortization**: `experiments/overhead_tap.py`, `experiments/rq7_overhead_tap_table.py`, `experiments/rq6_fuzz5.py`, `experiments/rq6_latency.py`, `experiments/rq6_overhead_table.py`

## Appendix (A–E)

- **Appendix A (V4.1 Equivalence, Denominators & Engineering)**: `experiments/ef4_v41_gate.py`, `experiments/rq_v41_t1_compare.py`, `experiments/rq_v41_k6_compare.py`, `experiments/rq_strict_prep_census.py`, `experiments/ef4_norm_gate.py`, `experiments/rq_norm_t1_compare.py`
- **Appendix B (Bootstrap CIs & Static 4-Suite Sweep)**: `experiments/task_cluster_ci.py`, `experiments/rq_repeat_stability.py`, `experiments/make_appendix.py`
- **Appendix C (Budget Curves, Confusion Matrices, $\tau$ Audit & C.5 Paraphrase Robustness)**:
  - C.1–C.4: `experiments/rq.py` (`budget`, `table2`), `experiments/rq_tau_audit.py`
  - **C.5 Paraphrase Robustness (97 × 3 Blind Perturbations)**: `experiments/paraphrase/generate_paraphrases.py`, `experiments/paraphrase/eval_paraphrase_robustness.py`, `experiments/paraphrase/test_paraphrase.py`
- **Appendix D ($K=6$ Links, Single-Turn MCPTox 393 Cases & Read-Only Audit)**: `experiments/rq52_gate_v41.py`, `experiments/rq52_audit_factors.py`, `experiments/rq52_audit_table.py`, `experiments/rq52_readonly_audit_v2.py`, `experiments/rq52_split_table.py`
- **Appendix E (MSB 9-Attack Breakdown & Protocol)**: `experiments/msb/make_msb_table.py`, `experiments/msb/README.md`

## Archival / Non-Paper Directories

- `legacy_2.4.1/` (64 files): historical v2.4.1 archive; not used by v4.1 or v14 paper experiments.
- `.scratch/`: removed from repository (temporary run-watch scripts).
