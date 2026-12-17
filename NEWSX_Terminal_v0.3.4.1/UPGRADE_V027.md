# NEWSX v0.2.7 — Economic & Global News Intelligence

## Upgrade an existing Railway service

1. Disarm publishing and back up your existing PostgreSQL service. Do not delete the database or rotate the token encryption key.
2. Extract this package into a new directory, e.g. `C:\NewsX\NEWSX_Terminal_v0.2.7`. Do not copy secrets into this directory.
3. Open PowerShell there and run:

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

Inspect staged changes and ensure no private files or credentials are included. Then:

```powershell
git commit -m "NEWSX v0.2.7 Economic and Global News Intelligence"
git push -u origin main
```

Keep one Railway replica, the existing Dockerfile configuration and PostgreSQL connection. If automatic deployments are enabled, the push can deploy before CI completes; disable automatic deployments while testing if necessary. Wait for successful GitHub Actions and Railway healthcheck. Migration 006 adds tables and indexes without intentionally removing existing data. The hosted service starts disarmed. Never force push or roll back the binary to an older incompatible schema without a tested database restore plan.

Keep all existing Railway secrets, including DATABASE_URL, NEWSX_PASSWORD, NEWSX_PUBLIC_ORIGIN, NEWSX_TOKEN_ENCRYPTION_KEY, X_CLIENT_ID, X_CLIENT_SECRET, OPENAI_API_KEY, OPENAI_MODEL and optional market keys. No new required variables. Verify the OAuth identity and refresh before arming; X write access still requires a confirmed send. Provider credit balances are not available in NEWSX; estimates are not invoices.

## New controls

- Calendar: date range, impact, Manila time, countdown, source check and schedule-change history. Impact is rule-based. Actual/forecast/previous period are only shown for recorded observations with matching series/units. Prior vintage is a revision of the same period, not a previous reporting period. No automated consensus forecast provider. Date-only sources have no invented time.
- Census schedule: official list-view table parser, Eastern timezone with DST. Bank of Canada schedule: explicit year/date from published tables; date-only. BLS/BEA/FOMC/FRED retained. Calendar failures retain cached entries but mark source health and remove weekly eligibility. Schedule changes compare matching titles where exactly one old/new time differs, not all cancellations or renamed events.
- Sources: new Fed testimony, Fed banking policy, SEC suspensions and SEC statements feeds start disabled. Review automated collection and public reporting rights before enabling. Existing source selections remain unchanged. These documented endpoints have not been live-tested in this build.
- Custom feeds: optionally set `NEWSX_FEED_HOSTS` in Railway to a comma-separated list of exact approved public hostnames. Restart to apply. Add a source via Sources with a public HTTPS endpoint, format `xml` (RSS/Atom) or `json` (JSON Feed or array with title/url/summary/published). No query, embedded credentials, custom port, fragment or redirects; no authenticated custom APIs. DNS addresses must be public; connections are pinned to the validated IP while checking TLS for the requested hostname. New feeds start disabled. Enable only with permission. Public reporting and cloud processing are separate attestations. Custom feeds do not count as trusted first-party independent evidence. Unknown timestamps are never manufactured.
- System diagnostics: Test All Connections or individual checks. Results queued and updated as workers run, no posting. X identity reads may cost credits; OpenAI model metadata check does not prove generation; market checks may reuse cached observations, not proof of a fresh provider connection. Calendar checks refresh schedules. Resume scanning to run checks. Interrupted checks must be requested again.
- OpenAI drafting: Sources has opt-in automatic OpenAI drafting. Requires source publication and cloud processing rights, fresh news above threshold, configured OpenAI and remaining estimated budget. One attempted draft per story. Output stays in review. The existing deterministic official release and narrowly corroborated first-party automatic publishing rules remain. No unrestricted model-driven automatic publishing. Manual approval is still required for general AI drafts. Model input never receives secrets. Prompt-based verification is not independent evidence.
- Semantic review suggestions: local financial synonym/concept normalization supplements existing lexical matching; no embeddings or model semantic verifier. It does not grant publication eligibility. Related story suggestions can have false positives.
- Market watchlist: added default US stocks, ETF proxy and FX pairs. Existing customized watchlists are retained; edit them explicitly in Sources. Actual market support and delays depend on provider plan. No new global index, ETF flow or historical gold/silver provider in this release.
- Weekly content: Saturday recap and Sunday events remain scheduled at noon Asia/Manila. Optional Census and Bank of Canada entries can be enabled in Posts after rights review. Existing BLS/BEA/FOMC completeness gate remains. FRED entries remain optional. Sunday list includes more retail/durable goods events. Weekly news counts remain dynamic. No automatic Fed speaker counts, OPEC, corporate earnings or government hearing adapter yet. Long posts/threads require live capability testing. No Kalshi.
- Publishing diagnostics: use Check publishing eligibility in a news editor to see preliminary freshness, headline format, rights and arming status. Final publisher performs its existing stricter checks. Individual headlines still require BREAKING: or JUST IN:, no links/hashtags/emojis, no internal daily posting cap. Weekly formats remain explicit exceptions. Clear page-local stale feedback on navigation.

## Tests and limitations

`python -m unittest discover -s tests -v`; `node --check newsx/static/app.js`; `python tests/browser_smoke.py` (requires Playwright and Chromium). Local suite and mocked browser passed. Real PostgreSQL tests need TEST_DATABASE_URL on a dedicated disposable instance (CI is configured for PostgreSQL 17). No actual X posts or authenticated AI requests were made. Docker and Railway are untested. Provider rights, availability, quotas and costs must be checked. Do not use production database for tests. Some selected scope remains incomplete: full global calendar coverage, complete independent general news verification, unrestricted autonomous AI posting, advanced semantic embeddings, all-market coverage, automatic weekly ETF flows, deep source watchdog/recovery, actual credits and production load testing. Existing recovery and retries remain; new watchdog flags overdue feeds rather than restarting servers.

## Documented source references
- https://www.census.gov/economic-indicators/calendar-listview-2026.html
- https://www.census.gov/economic-indicators/calendar-listview.html
- https://www.bankofcanada.ca/core-functions/monetary-policy/key-interest-rate/
- https://www.federalreserve.gov/feeds/feeds.htm
- https://www.sec.gov/about/rss-feeds
- https://developers.openai.com/api/reference/chat-completions/overview
