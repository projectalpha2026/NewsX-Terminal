# NEWSX 0.2.8 — Editorial Intelligence & Black Glass

Incremental release from 0.2.7. The version is tracked in `newsx/__init__.py` and API metadata; it is no longer displayed in the dashboard. Six pages, existing OAuth2 account lock, encrypted tokens, PostgreSQL, market providers, weekly schedules and budget safeguards are retained. No Kalshi or new required environment variables.

## Changes
- Black Glass styling: predominantly black, monochrome gradients, translucent panels, subdued silver borders, responsive layout, reduced-motion support, concise labels, fewer redundant credential tables. Existing action notifications remain available; the duplicate top-level banner is hidden. Refresh keeps existing content visible and avoids unnecessary navigation redraws.
- Imported known publisher suffixes are normalized. Redundant first-party agency suffixes can be removed when the source matches the known official origin. Secondary attribution is kept in natural wording (for example, `, Reuters reports.`). Unknown suffixes are retained. Original title, URL, summary, evidence and published/approved headlines remain unchanged. Existing review-only headlines are cleaned in the display response, not silently approved or changed in the database.
- Cloud drafts use tightened editorial instructions, basic numerical and polarity/uncertainty checks, source attribution checks and optional supported ticker formatting (only where name and ticker appear in evidence). General AI drafts still require human review. Existing verified deterministic official news / eligible first-party corroboration can still publish automatically.
- Cached cloud drafts are keyed by source, original title, summary, provider, model and style. Current source cloud rights and valid provider configuration are required on every cache access; the cache does not authorize publishing. Cached hits use no new AI credits. Uncached calls still reserve against the AI budget. Cache entries older than seven days are pruned hourly while scanning is active.
- Separate bounded worker pools for priority official feeds, other news, background tasks, weekly content and short-news publishing. Source cooldowns and single publishing lock are preserved. This reduces competition for workers, not a guarantee of faster live provider delivery.
- Source scan telemetry shows last run duration, new records, median publication-to-detection delay, sample count and finish time. No timestamps are fabricated; unknown delays display unavailable. This is the observed end-to-end delay, not isolated provider latency or an SLA.
- Settings: optional per-category freshness caps in minutes; blank inherits the global cap. Global, source and category caps combine using the strictest applicable cap, never widen the global publishing window. Freshness is rechecked before publication, including retries and independent corroboration.
- Additional lexical/concept matching is a review signal, not a factual or semantic verification model. Existing exact/near-duplicate safeguards remain. The Live News page includes a breaking-headline filter and more source/time details. Story eligibility diagnostics report additional account, flags, rights, freshness and budget checks; final publishing revalidates.
- Weekly recap formatting applies the conservative publisher/monetary formatting; original evidence is retained. Existing Sunday chronological calendar logic, Saturday recap, long-post/thread fallback and schedules remain intact. No newly invented event or market data.
- PostgreSQL migration 007 adds `editorial_cache`, `source_scan_metrics` and three indexes. Existing records are not removed. Local SQLite schema version 8 is additive. PostgreSQL advisory lock and one-replica deployment remain mandatory.

## Deploy
1. Disarm publishing on existing NEWSX. Create a database backup in Railway and keep it until the upgrade is validated.
2. Extract this package into a NEW empty folder, including hidden files. From that folder in PowerShell:

```powershell
git init -b main
git remote add origin https://github.com/projectalpha2026/NewsX-Terminal.git
git fetch origin main
git reset --mixed origin/main
git status --short
git diff --check
git add -A
git diff --cached --stat
```

Review staged files and ensure no keys, `.env`, database backups or secrets are staged. Then:

```powershell
git commit -m "NEWSX v0.2.8 Editorial Intelligence and Black Glass UI"
git push -u origin main
```

Do not force push. If folder already contains `.git`, verify the remote first; do not initialize a second repository. GitHub Actions runs regression, PostgreSQL 17 integration tests and a Docker build. Prefer staging or disabling Railway automatic deploy until CI passes, then redeploy. One replica, existing PostgreSQL, `/healthz`, existing Dockerfile and `python -m newsx.server` remain unchanged. Do not change the OAuth callback or encryption key. Live publishing starts disarmed.

## Verify after deployment
- Confirm server health and that schema migration 007 completed. Use Railway logs if any startup or migration error occurs. No new service or variable needed.
- Ctrl+F5 the dashboard. Sidebar should show NEWSX without a version. Confirm six tabs and the black glass appearance.
- Inspect Sources after scans; new measured rows appear only for sources that actually run. Check `Test All Connections` (read requests may cost credits). Confirm X identity and token status, OpenAI model access, and provider freshness. Model access is not a generation test.
- Review a real story. Verify original title and publisher still appear in evidence, and check cleaned headline, eligibility and age. Test a cloud draft only with source authorization. Repeat an identical draft to observe no extra model call if cached. Do not approve uncertain content.
- Verify both weekly jobs, Saturday and Sunday at noon Manila. Their independent settings remain unchanged. Check a real preview and rights before arming. Never use sample data as actual news.
- Check actual provider credits in their consoles. Local budget is an estimate, not a live balance. Confirm first real controlled publication before arming for continuous operation.

## Validation and limitations
See `TEST_RESULTS.txt`. All tests were run against offline local SQLite or mocks except the browser test, which rendered the actual frontend in Chromium against simulated API responses. PostgreSQL integration tests require a dedicated live test database and driver; they were skipped locally and are configured in CI. Live provider responses, OAuth renewal, X posting, OpenAI generation, Docker and Railway were not verified. No real posts or API calls were sent during tests. Additional source concurrency and indexes are structural improvements only; synthetic ingestion throughput decreased versus the prior reported benchmark and actual production latency is unknown. No complete semantic embeddings, general automatic AI publication, automated consensus forecast, comprehensive global calendars or live ETF flow adapter added. Category/source freshness caps are operator-configured, not automatically relaxed. Secondary publisher attribution remains when appropriate; AI validation does not independently establish fact accuracy or licensing rights. Actual X and OpenAI credit balances remain unavailable. All existing v0.2.7 restrictions apply. The earlier schema-aware releases reject newer database schema versions, so do not redeploy an old build against schema 7 without restoring a compatible database backup or preparing a backward-compatible patch.
