# NEWSX Terminal v0.2.4 — Autonomous News Intelligence

Private six-page news intelligence dashboard for one operator. Event-driven, text-only X publishing with no internal daily quota. Live publishing disarmed at startup. PostgreSQL is mandatory for hosted mode; SQLite remains for local Windows development. Kalshi excluded.

**Read [UPGRADE_V024.md](UPGRADE_V024.md) first** for upgrade, configuration, editorial policy, new sources, cloud models, rollback, and limitations. [DEPLOY_RAILWAY.md](DEPLOY_RAILWAY.md) covers hosting. [UPGRADE_V023.md](UPGRADE_V023.md) is retained as historical reference for market provider settings.

## Run
- Windows: extract the folder and run `START_NEWSX.bat`; password-protected dashboard at http://127.0.0.1:8765. `CONFIGURE_X.bat` is optional (DPAPI credential storage); `RUN_TESTS.bat` runs tests.
- Railway: use existing Dockerfile and `railway.json`, one NEWSX instance and private PostgreSQL service. Set `DATABASE_URL`, `NEWSX_PASSWORD`, and origin as documented. No app volume required. Never commit real credentials.
- Test: `python -m unittest discover -s tests -v`; for PostgreSQL use a **dedicated test database** with `TEST_DATABASE_URL`. GitHub Actions provisions PostgreSQL 17. `python tests/browser_smoke.py` (Playwright + Chromium installed) and `python benchmark.py` are optional offline checks.

## Release scope
Preserves v0.2.3 UI, silent polling, market adapters, calendar and source controls. Adds narrow opt-in first-party corroboration, conservative conflict and near-duplicate matching, official macro observation and revision history, operator-entered pre-release forecasts, FOMC statement diffs, cloud draft adapters (Groq, Gemini, OpenAI), mandatory headline format, correction flags, persistent retry metadata, manual X reconciliation, supervised scanner recovery and additive PostgreSQL migration.

## Validation
75 local tests passed; 7 PostgreSQL integration tests skipped in the development environment. Chromium smoke test passed. No live X requests, cloud AI requests, real publishing, or API charges were made. See TEST_RESULTS.txt. Docker/Railway and live provider connectivity remain unverified. General autonomous news verification and broader macro/forecast coverage remain limited; see upgrade guide for precise boundaries. Keep live publishing disarmed until staging checks pass.
