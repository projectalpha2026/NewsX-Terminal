# NEWSX v0.3.0 — Global Financial Calendar & Market Intelligence

## Deployment and existing records

Back up PostgreSQL and disarm live publishing before deploying. The `010_financial.sql` migration creates a new financial_events table and kind/time index, and does not change previous story, account, or weekly job tables. Existing configuration is retained; new settings default to collection off. Do not change DATABASE_URL or NEWSX_TOKEN_ENCRYPTION_KEY. Do not roll back to v0.2.9 against schema 10 without restoring a compatible database backup; older builds reject newer schemas.

For the existing repository with version folders:

1. Extract the ZIP into `C:\NewsX\NEWSX_Terminal_v0.3.0` so Dockerfile, railway.json, requirements.txt and newsx/ are directly inside that directory. From `C:\NewsX`, verify `git rev-parse --show-toplevel`, `git remote -v`, and `git status --short`.
2. If `C:\NewsX` is the actual repository root, run `git add -- NEWSX_Terminal_v0.3.0`, inspect `git diff --cached --stat` and `git diff --cached --check`. Review for secrets before committing. Run `git commit -m "NEWSX v0.3.0 Global Financial Calendar"`, then `git push origin main`.
3. Railway application service: Root Directory `/NEWSX_Terminal_v0.3.0`, Config File `/NEWSX_Terminal_v0.3.0/railway.json`, Dockerfile builder, `python -m newsx.server`, health `/healthz`, one replica. If the repository is instead a flat application, retain root `/` and `/railway.json`.
4. Verify CI, migration and Railway deployment logs; refresh the browser with Ctrl+F5. Publishing starts disarmed. Verify sources and X account before arming.

## Calendar configuration

Calendar > Calendar integrations:
- Authorize financial calendar collection only after checking your provider agreement. Earnings, IPO and US market holidays are selected initially. Collection does not begin until authorization is saved. Use existing FINNHUB_API_KEY. No new key is required for these endpoints; plan entitlement may vary.
- Dividends and splits are optional (off by default, may require premium). Edit up to ten US corporate action symbols; the same list selects earnings for Sunday content. Provider date-only records remain date-only; BMO/AMC/DMH are provider session labels, not exact release times.
- Trading Economics is optional (off by default). Add TRADING_ECONOMICS_API_KEY in Railway only if entitled to access; enable the economic provider. The adapter reads the documented date-range endpoint and uses the provider's UTC time and DateSpan precision, consensus Forecast (not TEForecast), Actual, Previous, and provider importance. An estimated release time is displayed date-only. Provider actuals with a future or unconfirmed time are withheld. Snapshot horizon is seven days past to 35 days ahead; response size and row caps apply. Missing values are not filled.
- Financial snapshots do not enter the individual news publishing queue, and should not be mistaken for confirmed releases, actual IPO listings, or completed corporate actions. Earnings surprises compare provider-reported non-GAAP EPS/revenue actual and estimate. Difference = actual minus estimate; percent = difference / abs(estimate) * 100; zero estimate has no percent. Provider data may be delayed, revised or restricted. Last successful snapshot remains visible on a failed refresh, labeled accordingly. Provider errors are recorded under Calendar source checks. A Finnhub HTTP 403 cools down that endpoint rather than stopping normal news requests.
- Weekly calendar publication rights: explicitly select earnings, economic and/or holidays only when licensed for public redistribution. The Sunday schedule uses recent successful snapshots; US economic events keep official-agency priority; international high-impact economic events and configured earnings symbols may be included. The existing required BLS/BEA/FOMC completeness checks remain. The Saturday recap continues to use verified eligible news, not unverified calendar figures. No new automatic IPO/dividend/split headlines from calendar data.

## Investing.com (optional)

Official RSS directory: https://www.investing.com/webmaster-tools/rss . A built-in Economic Indicators RSS adapter targets https://www.investing.com/rss/news_95.rss and is disabled on installation. Confirm automated collection/storage rights in Calendar, then enable the source under Sources. Revoking collection disables the source. Further authorized RSS feeds can use the existing Custom Feed manager. A publisher's RSS availability does not grant automated AI processing or public redistribution rights. Investing.com feed articles do not enter the trusted single-source lane; use authorized primary or trusted independent evidence for publishing.

Optional display-only widget: https://www.investing.com/webmaster-tools/economic-calendar . Accept applicable terms and generate the official embed; paste only the generated iframe src into Calendar > Configure Investing.com widget. The application accepts HTTPS on sslecal2.investing.com only, with no credentials or alternate path; the browser frame is sandboxed, external and not parsed by NEWSX. It may be blocked by the provider/browser. Attribution link is shown. No scraping, and widget data never enters the database or publishing queue.

## Model settings and existing publishing

Settings displays the configured cloud model name, with Ollama model field hidden unless Ollama is selected. Existing AI usage/budget and X OAuth settings remain. News priority, 24-hour global cap, category caps, trusted-publisher approval, duplicate/correction protections and automatic official-release publishing remain active with the original gates. BLS PPI parser also recognizes documented 'moved up/down' wording. Additional financial sources are NOT automatic verification of underlying news. The existing official-source scan has priority workers and the optional economic snapshot refresh interval is shorter near known timed events; provider cooldowns still apply.

## Validation and limitations

165 local tests passed, 13 PostgreSQL integration tests skipped (no TEST_DATABASE_URL); CI runs the PostgreSQL suite. Chromium smoke passed including new earnings tab, search, dynamic AI field, and old refresh/notification tests. No live API requests, actual X posts or provider charges were made. No real PostgreSQL, Docker, Railway, widget loading, Finnhub entitlement or TE credentials tested. The benchmark is synthetic SQLite calendar parsing/persistence only. Expanded global releases use optional TE; broad free international official calendars, forecast integration into public headlines, SEC filing extraction, real-time earnings/IPO/dividend/split auto-news, complete global holidays and additional Saturday historical market series remain incomplete. Current local official macro observation and recorded forecast panel remains available; the calendar does not join unrelated observations to future dates. No live latency claim.

Documentation sources: https://finnhub.io/docs/api ; https://docs.tradingeconomics.com/economic_calendar/snapshot/ ; https://docs.tradingeconomics.com/economic_calendar/schema/ ; https://www.investing.com/webmaster-tools/rss ; https://www.investing.com/webmaster-tools/economic-calendar .
