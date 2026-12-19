# Track 8C.1 — Remaining Work & Genuine Scope Limits

All acceptance gates are evaluated strictly from disk receipts in `reports/track8c1_evidence_registry.jsonl`. The following items remain genuinely pending or scoped beyond this run:

1. **Gate Z (`PENDING_REAL_PHYSICAL_PRINT`):** A newly initiated physical print by Ryan was not started during this session. Historical `aero-glider` feedback (`pp-5b49975a25b9`) remains preserved locally.
2. **Gate J (`browser_workflow`):** Live HTTP 4-thread retry and distinct-occurrence tests passed (`200, 200, 200, 200`), but automated Playwright browser trace evidence was not emitted during this run.
3. **Gate T (`contoured_handle_regression`):** Counterfactual fresh multi-material handle replay traces remain pending.
4. **Full 41-case real Bambu Studio population & 43 historical Track 7D.3 slices:** Real Bambu Studio `02.09.02.65` verified 5/5 probe slices (`clip_probe.stl`, `brim_probe.stl`) and the isolated detached `git worktree` of `7f9213402ca1c98dddb3d78a9ceb285eb34ec211` was integrity-verified. Expanding to all 41 cases and the remaining 43 historical slices can run overnight via the same harness.
5. **Single-frame live vision comparison:** `qwen3.5:9b`, `qwen3-vl:8b-instruct`, and `qwen3-vl:4b-instruct` were benchmarked on one genuine live 1680×1080 H2D frame without labeled defect ground truth; defect detection accuracy cannot be claimed from unlabeled frames.
