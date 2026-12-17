# NEWSX Terminal — Rapid News Publishing Engine (0.3.5)

Read [UPGRADE_V035.md](UPGRADE_V035.md) first. Focused news profile, express trusted approval, optional independent market lane, rolling counters, and additive schema 13. Existing release sections below are historical.

# NEWSX Terminal — Autonomous Publishing Reliability (0.3.4.1)

Read [UPGRADE_V034.md](UPGRADE_V034.md) first. Live publishing button fix, expanded trusted-headline approval, official release reevaluation and live blocker diagnostics. No new migration or required variables. Earlier sections are historical.

# NEWSX Terminal — Editorial Intelligence (0.3.3)

Read [UPGRADE_V033.md](UPGRADE_V033.md) first. Includes schema-11 hotfix, additive schema 12, persistent conflict reconciliation, grouped evidence inspection and retained Fuel Loader. Earlier release sections below are historical.

# NEWSX Terminal — Boot Experience (0.3.2)

Read [UPGRADE_V032.md](UPGRADE_V032.md) first. Animated NEWSX startup with measured browser milestones, bounded reads and quiet refresh. Frontend-only; no new required variables or migrations. Earlier documentation below is historical.

# NEWSX Terminal — Multi-Asset Market Intelligence (0.3.1)

Read [UPGRADE_V031.md](UPGRADE_V031.md) first. Unified multi-asset monitoring, internal market signals, snapshot history and safer editorial handling. No new required secrets. Existing instructions below are historical.

# NEWSX Terminal — Global Financial Calendar & Market Intelligence (0.3.0)

See [UPGRADE_V030.md](UPGRADE_V030.md) for new calendar integrations, authorization, migration and tested limitations.

Read [UPGRADE_V029.md](UPGRADE_V029.md) first. Current release: trusted single-source approval, 24-hour global freshness ceiling, delayed-report time context and publisher rights controls. Existing Black Glass UI, OAuth, PostgreSQL and weekly schedules retained. Publishing starts disarmed. Older documentation below is historical.

# NEWSX Terminal — Editorial & Intelligent Freshness (0.2.8.1)

Read [UPGRADE_V0281.md](UPGRADE_V0281.md) first. Earlier sections are historical. No new required variables.

# NEWSX Terminal — Black Glass (0.2.8)

Current release: [UPGRADE_V028.md](UPGRADE_V028.md). Read this first for migration, deployment, editorial changes and test limitations. No new required environment variables. The following sections are historical guides.

# NEWSX v0.2.7 — Economic & Global News Intelligence

See [UPGRADE_V027.md](UPGRADE_V027.md) for the current upgrade, configuration, limitations and test instructions. Earlier guides below describe preserved functionality.

# NEWSX v0.2.6.2 — Action feedback and news visibility hotfix

See [HOTFIX_V0262.md](HOTFIX_V0262.md) for the new controls and upgrade steps.

# NEWSX Terminal v0.2.6.1 — Dashboard Hotfix

Private six-page news intelligence terminal. Existing v0.2.4 scanning, economic intelligence, TradFi providers and conservative verification retained. No Kalshi, no internal daily post quota. Text-only BREAKING: / JUST IN: headlines. Disarmed on startup.

**Start with [UPGRADE_V026.md](UPGRADE_V026.md).** For existing OAuth2 setup, see [UPGRADE_V025.md](UPGRADE_V025.md). The [Railway guide](DEPLOY_RAILWAY.md) documents hosted deployment; earlier upgrade guides remain as historical references.

## Run
- Railway: existing Dockerfile, railway.json, one worker and one replica, existing private PostgreSQL service. Add new OAuth variables; no application volume or extra service needed.
- Windows: START_NEWSX.bat; local SQLite development; CONFIGURE_X.bat is legacy-only. OAuth2 connection requires the hosted HTTPS origin.
- Tests: python -m unittest discover -s tests -v. Live PostgreSQL CI uses TEST_DATABASE_URL for a dedicated test database. Browser test requires Playwright + Chromium. Offline ingestion benchmark: python benchmark.py.

## Preserved v0.2.5 functionality
OAuth2 confidential client with S256 PKCE, session-bound one-use state, encrypted persistent tokens, account ID lock, guarded connect/disconnect, authenticated identity display, rotation recovery, Bearer posting, send identity receipts, priority queue, conservative duplicate synonyms, additional draft validation, cloud AI usage accounting and estimated budget. Existing selected AI provider remains unchanged on upgrade; OpenAI is the new default for fresh databases. Source rights and review controls remain mandatory.

No actual X or AI requests were sent in validation. Production OAuth, PostgreSQL, Docker and Railway must pass staged tests. General AI drafts still need editorial review. See TEST_RESULTS.txt and UPGRADE_V026.md for exact limitations.

## New in v0.2.6
Saturday Weekly Market Recap and Sunday Key Events This Week at noon Asia/Manila, independent draft and auto-publish controls (auto OFF by default), verified deterministic content, optional OpenAI ranking, authorized historical market calculations, preview/edit/history, separate weekly validator, long-form mode and safe thread fallback, persistent delivery receipts, shared budget and uncertainty protection. Additive PostgreSQL migration 005. No new environment variables. See the upgrade guide for limitations and operational instructions.


## v0.2.6.1 hotfix
Fixes duplicate PostgreSQL aggregate column names in the AI usage summary, and returns sanitized JSON for unexpected API errors. No new environment variables or migrations. Live publishing is disarmed at startup.

See [UPGRADE_V0341.md](UPGRADE_V0341.md) for the PostgreSQL automatic approval hotfix.
