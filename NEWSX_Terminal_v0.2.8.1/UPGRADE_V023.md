# NEWSX v0.2.3 — existing Railway deployment

## Upgrade without replacing PostgreSQL

1. Disarm publishing in the existing dashboard. Set Simulation mode while testing.
2. Back up PostgreSQL using the database service's backup mechanism. Do not delete the existing database or create a new Railway project. Keep one application replica.
3. Download the ZIP, close the old local scanner, and extract its contents over your **existing local Git working directory**, not a nested directory. Do not remove `.git`, your existing `.env`, or local database/backups. The release archive contains no actual credentials or database data.
4. In PowerShell from your existing Git working directory:

```powershell
git remote -v
git status --short
git diff --check
git add -A
git diff --cached --stat
# Review staged files; never commit actual secrets or local database files.
git commit -m "NEWSX v0.2.3 Performance and Market Intelligence"
git push -u origin main
```

5. GitHub Actions runs local tests, real PostgreSQL integration tests against a disposable PostgreSQL 17 service, and a Docker build. Inspect the results. Railway may auto-deploy before CI completes; disable auto-deploy temporarily if you want to gate the migration on CI.
6. Keep the same Railway PostgreSQL service and existing `DATABASE_URL`, `NEWSX_PASSWORD`, `NEWSX_PUBLIC_ORIGIN` and X variables. The startup migration `002_market_intelligence.sql` creates new tables/indexes; it does not drop prior tables. Existing configuration, publishing history and attempt/budget records remain. Legacy nonconforming *unpublished* headline drafts are converted and their approval is cleared; previously published text is preserved.
7. If the new deploy reports that another worker owns the database, stop the old NEWSX instance and retry. Never run two replicas against the same database. The separate advisory-lock connection is not returned to the pool. Restart after lease loss; reconcile unknown X sends manually.
8. Inspect `/healthz` and logs, sign in, verify the Sources page and new records in Simulation. If necessary refresh the browser once (the JS asset URL is versioned). Live publishing is **disarmed after every restart**. Do not arm until source, license, budget and X permissions are verified.
9. Optional variables (set in **NEWSX**, not PostgreSQL):

```dotenv
FINNHUB_API_KEY=
TWELVE_DATA_API_KEY=
FRED_API_KEY=
EIA_API_KEY=
```

Do not put actual API keys in GitHub. Treasury and NY Fed adapters use public read endpoints without a key. Missing provider keys do not prevent startup. Check applicable data licensing, including whether cloud-based personal monitoring is permitted, before enabling any provider. Providers may reject symbols, restrict coverage, delay data or impose different limits by plan.

## What to check after deploy

- Overview retains existing data during background updates. If an API request fails, prior data stays visible and an error is displayed. No SSE is required.
- Live News defaults to **fresh**, sorted by publication time. Choose **all**, **stale**, or **discovery** to inspect history. Discovery timestamps are not publication times. GDELT ranking counts related publisher domains, not independent confirmation. For an undated item, verify its actual source publication timestamp before approving. Never enter detection time as publication time.
- Sources: edit provider symbols, toggle providers, set per-symbol percent or basis-point movement thresholds, inspect observation and fetch timestamps and provider errors. The initial reading establishes a baseline; subsequent changes between threshold bands produce internal alerts, not automatic posts. Date-only observations are labeled. FRED series and Treasury/NY Fed rates are not streaming market quotes.
- Per-source publication controls and freshness windows are under Sources. Global freshness is an upper bound. Official deterministic releases can qualify for auto-publishing; general stories need editorial approval and publication rights. New posts must start exactly `BREAKING: ` or `JUST IN: `, with no URL or hashtag. Old published posts are never rewritten.
- Settings → X API & budget shows each credential's presence without exposing its value. The optional connection test requires explicit confirmation and calls `/2/users/me`, which may consume credits. It cannot establish write permission or account credit balance. Inspect X Developer Console for those.
- Calendar retains BLS/BEA timed releases and FOMC dates; FRED adds selected date-only release schedules. No forecasts or exact release times are inferred.

## Rollback

Take a verified PostgreSQL backup before migrating. Schema version 2 is additive, but v0.2.2 deliberately rejects newer schemas. A simple old-code redeploy may not work. To roll back safely, disarm publishing, stop NEWSX, restore the pre-upgrade backup to a separate database and deploy the old code against that restored database; manually reconcile any posts made after the backup before publishing again. Do not decrement the schema version or drop production tables casually.

## Provider defaults

| Provider | Default watchlist / data | Minimum scheduled job period |
|---|---|---|
| Finnhub | US equity and ETF quotes; optional general news | 300 s |
| Twelve Data | EUR/USD, USD/JPY, GBP/USD, XAU/USD, XAG/USD | 1800 s |
| FRED | US indices, VIX, yields, broad USD index, energy observations | 3600 s |
| EIA | weekly US crude stocks and WTI series | 3600 s |
| Treasury | 2-, 10-, 30-year daily par yields | 3600 s |
| New York Fed | SOFR and EFFR reference rates | 3600 s |

The ETF prices (SPY/QQQ/DIA/IWM) are **ETF proxies**, not index levels. FRED's broad dollar index is **not ICE DXY**. The FRED indices are dated observations, not live quotes. Custom symbols are subject to provider coverage. No synthetic substitutions. Twelve Data pacing defaults to 8 seconds per request, other new adapters to 2 seconds, and a conservative 700-request UTC-day in-memory cap for Twelve Data (resets on process restart; not a guaranteed account-level quota). Successful response cache uses a TTL; failures cool down for five minutes except symbol-specific 400/404 errors. Actual provider limits and costs take precedence. Legacy RSS ETag/Last-Modified behavior is retained. No real-time TradFi redistribution or market headline auto-post is enabled by these adapters. General news remains manual-review only.

## Validation and remaining work

See `TEST_RESULTS.txt`. Provider tests use deterministic fixtures, not paid APIs. Actual provider credentials, PostgreSQL 17 runtime, Docker build and Railway deployment have not been validated in the development container. The Chromium test uses the real frontend DOM with mocked fetch responses. Independent fact verification, real-time consensus forecasts, live press conference transcription and comprehensive global exchange data remain outside this release. News freshness is source timestamp-based; RSS feeds and discovery data can be delayed. No changes were pushed to your repository automatically.

## Official API documentation

- https://finnhub.io/docs/api
- https://twelvedata.com/docs
- https://fred.stlouisfed.org/docs/api/fred/series_observations.html
- https://fred.stlouisfed.org/docs/api/fred/releases_dates.html
- https://www.eia.gov/opendata/documentation.php
- https://home.treasury.gov/treasury-daily-interest-rate-xml-feed
- https://markets.newyorkfed.org/static/docs/markets-api.html
