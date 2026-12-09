# Masterplan Twin - Project Rules

- Runs locally only: the server binds to 127.0.0.1, port 8810. No public hosting, no sign-in yet.
- The AI assistant may call ONE cloud LLM provider (allowed providers = anthropic | openai | google) from the BACKEND only. The browser never calls any external host. API keys come only from environment variables (MT_ANTHROPIC_API_KEY / MT_OPENAI_API_KEY / MT_GOOGLE_API_KEY), never in code, git, logs, API responses or the frontend. Everything else stays local.
- No paid APIs, no telemetry, no CDN at runtime. Every JS/WASM/worker file is served locally.
- Never modify C:\3EH\rea_spacio or C:\3EH\ExpoDesignAI - Copy.
- The IFC GlobalId is the permanent key of every element across viewer, database and API.
- Every feature ships with an automated test. A task is not done until all tests pass.
- Never say something works unless a test or a captured screenshot proves it. List anything unverified under "NOT VERIFIED" in the task report.
- At the end of every task write docs/reports/STEP_<n>_REPORT.md: what was built, files changed, exact commands to run, test output (pasted), timings, known limitations, NOT VERIFIED list.
- Commit at the end of each task with a clear message.
