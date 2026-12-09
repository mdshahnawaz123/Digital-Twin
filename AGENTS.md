# Agents working in this repository

- Hard rules: section 0 of `docs/prompts/NEXT_PHASES_M1_TO_G1.md` (database, confidential data, tests, local-only).
- Task board shared by Claude and Antigravity: `docs/bridge/` (protocol in `docs/bridge/README.md`; Antigravity's
  always-on instructions in `.agents/rules/bridge.md`, the `/bridge` workflow in `.agents/workflows/bridge.md`).
- Tests: `node scripts/run_tests.mjs fast` (FAST, isolated) and `scripts/run_real_data_tests.ps1` (REAL-DATA, read-only, owner's PC).
- Safety guard: mutating `data/db/masterplan.sqlite` directly is prohibited; ad-hoc scripts must set `MT_DATA_DIR` to a temp folder; only `start.ps1` sets `MT_ALLOW_REAL_DB_WRITE`.
