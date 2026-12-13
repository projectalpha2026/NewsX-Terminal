# NEWSX Terminal v0.2.2 — PostgreSQL Server Edition

Private six-page news intelligence dashboard for one operator. Event-driven, text-only X publishing with no internal daily quota. Live publishing is disarmed at startup. Preserve the v0.2.1 scanner, official macro release templates, source verification and review, economic calendar, crypto monitoring, local AI drafting, budget controls, and dashboard authentication.

## Railway / GitHub
See [DEPLOY_RAILWAY.md](DEPLOY_RAILWAY.md). PostgreSQL is required for hosted mode. Deploy NEWSX and a private PostgreSQL service in the same project. Set `DATABASE_URL` and `NEWSX_PASSWORD`. No app volume needed. Database schema migration runs automatically. Backups are configured on the database service, not the app disk. One replica only.

## Local Windows development
Extract into a new directory. Run `START_NEWSX.bat` to create the environment and start the localhost dashboard at http://127.0.0.1:8765. It uses SQLite locally, as in the previous version. `CONFIGURE_X.bat` stores Windows credentials using DPAPI; `RUN_TESTS.bat` runs tests. Do not copy credentials into GitHub. Use `python -m newsx.server` with database credentials and HTTPS origin only for hosted PostgreSQL mode.

## Verification
Run `python -m unittest discover -s tests -v`. PostgreSQL integration tests require a **dedicated test database** via `TEST_DATABASE_URL`, never production. GitHub Actions provisions one automatically. This package was checked with 37 passing local tests and 5 PostgreSQL tests skipped because no PostgreSQL server/driver was available. Docker/Railway deployment and live posting have not been verified. No actual X requests or charges occurred in tests.

## Important limitations
General global stories still require editorial approval. The current official-release parser is deliberately narrow; it does not guarantee every release is covered. Independent general-news verification, consensus forecasts, press-conference transcription, wider traditional financial market feeds and real X engagement analytics remain unimplemented. GDELT is discovery only. Ollama is optional and must be separately reachable on Railway. Source licensing and actual network availability need verification. Estimated spending is based on configured per-post cost, not a live X credit balance. News sources retain individual polling cooldowns. Database connection loss does not auto-reconnect: restart after recovery and reconcile unknown publishing attempts.
