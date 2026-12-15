# NEWSX v0.2.9 — Autonomous Publishing Intelligence

## What changed
- Extended category freshness defaults: FOMC/economics 720 min; stock markets/commodities 360; crypto 720; corporate/global/politics/geopolitics/technology/trending 1440. Global cap 1440, importance threshold 70. Explicit per-source caps are retained and still win if stricter. The one-time `freshness_v029` configuration migration applies the requested defaults, including automatic drafting, trusted-source approval and automatic editorial approval. Existing X/AI budgets, OAuth, weekly settings and source rights are retained.
- New trusted-source lane for ordinary, declarative news. Trusted official feeds and Reuters/Bloomberg/Associated Press/CNBC delivered by Finnhub can qualify without a second publisher when enabled and authorized. Metadata and the original HTTPS domain must agree. Known Finnhub redirect URLs can be resolved without following the redirect to external sites, at most three per scan, with shared pacing; other unresolved aggregators stay in review. A source name in headline text is not sufficient.
- Rights are not granted by software. Confirm both your provider and publisher terms authorize automated public reporting, and separately confirm AI processing permission before enabling cloud drafting. The software does not claim to independently fact-check a single publisher's report or verify a license.
- The new worker reevaluates eligible REVIEW rows every five seconds in bounded batches (up to 100). Held rows get a 45-second review backoff. Successful approvals are persisted as READY with trusted evidence and revalidated before sending. Historical STALE, rejected, failed, unknown or published rows do not reenter this lane. Existing REVIEW records may be eligible if still fresh and source metadata has been observed.
- Delayed eligible reports explicitly include their original report time (UTC) in public headlines. BREAKING is reserved for urgent recent developments. Delayed current-price claims without updated observations are held; dated historical market reports can qualify. Corrections, known newer source versions, conflicting reports and sensitive/uncertain claims are held. No comprehensive real-world contradiction or current-event verification is implied.
- OpenAI drafting remains budgeted and source-rights gated. The trusted lane attempts at most one AI request per pass, under the existing shared cooldown; it uses a deterministic source-grounded fallback if AI is unavailable, budget-limited or the proposed wording is not a narrowly validated equivalent of the source assertion. Constrained grammar/article and evidence-supported ticker formatting are accepted; free paraphrases and unsupported changes stay out of autonomous publication. Existing manual drafting remains available. Automatic AI drafting may incur AI charges even with X publishing disarmed.
- Finnhub news polling floor and cache TTL changed from 300 to 60 seconds, subject to provider pacing, cooldowns and configured intervals. No claim of real production latency improvement until measured on Railway.
- Existing weekly schedules, independent weekly publishing controls, X OAuth/account locking, encrypted tokens, publishing receipts, shared budget checks, Black Glass UI, six pages, no internal daily quota, and no Kalshi remain in place. Weekly recaps can include eligible historical trusted assertions after revalidation.
- Additive database migration `009_trusted.sql` introduces `publisher_metadata`, `trusted_checks`, and a review priority index. No destructive schema operations. Back up first. SQLite dev schema user_version=10; PostgreSQL schema version=9.

## Deploy safely
1. Disarm live publishing on the current app. Back up PostgreSQL and preserve your encryption key. Do not delete the database or rotate OAuth encryption secrets. Do not change environment variables unless necessary.
2. Extract the zip to `C:\NewsX\NEWSX_Terminal_v0.2.9`. Check that `Dockerfile`, `railway.json`, `requirements.txt`, `newsx/` are directly inside that folder. Do not commit secrets, database files, ZIP archives or temporary files.
3. Your existing repository may have versioned subdirectories (the previous Railway build error showed this). If `C:\NewsX` is the repository root and the remote is correct, use PowerShell:

```powershell
Set-Location C:\NewsX
git rev-parse --show-toplevel
git remote -v
git status --short
git add -- NEWSX_Terminal_v0.2.9
git diff --cached --stat
git diff --cached --check
git commit -m "NEWSX v0.2.9 Autonomous Publishing Intelligence"
git push origin main
```

Verify root and remote before running `git add`; these commands assume that `C:\NewsX` already is the correct Git repository and `main` is the current branch. If not, stop and inspect the actual repository. No force push, reset or new `git init` is needed in this layout.

Railway: Root Directory `/NEWSX_Terminal_v0.2.9`; Config File `/NEWSX_Terminal_v0.2.9/railway.json`; Dockerfile builder; start `python -m newsx.server`; health `/healthz`; one replica. For a flat repository with app files at the root, use `/` and `/railway.json` instead. Nested GitHub Actions workflow files are not automatically discovered: if using a versioned-subdirectory repo, put a reviewed workflow at the repo root `.github/workflows/` with `defaults.run.working-directory: NEWSX_Terminal_v0.2.9` (under the test job), or run the tests manually. The packaged workflow works as-is if the app is at repository root.

4. Deploy, inspect logs and reload with Ctrl+F5. No new Railway variables are required. Use `/healthz` or Railway health checks and dashboard Settings diagnostics to confirm startup. Migration is automatic. The software version is internal, not on the dashboard.

## Enable trusted publishing
1. Sources → Finnhub market news → enable only if authorized for automated monitoring. Click `Review only` in its Publication column to attest publication rights when applicable. Under Trusted publishers, click `Reuters: Review only` (and any other publisher only if licensed), confirm the attestation. This changes the button to Authorized. For cloud rewriting, separately allow Cloud AI for that source if terms permit transfer. These settings do not create licenses. Unrecognized publishers, nonoriginal domains, or missing provider source fields stay in review. Existing official Fed/BLS/BEA rights behavior is preserved. Other official sources can be enabled and authorized individually.
2. Settings: automatic mode, trusted single-source approval, automatic editorial approval and AI drafting. Global freshness 1440 minutes; expand category caps. Sources may retain a shorter explicit cap from an older deployment; adjust individually if appropriate. Importance 70. Save. Automatic OpenAI drafts can be toggled in Sources. Settings saves disarm X publishing by design.
3. Verify OpenAI and X connections. Check actual API credits in provider consoles; the dashboard amounts are estimated configured budget ceilings, not credit balances. Do not arm until you know the connected X account is correct.
4. Wake the scanner. Check Live News details and Publishing eligibility. Eligible ordinary stories should transition REVIEW → READY. `trusted_policy_reason` explains blocked publisher identity, permission, category, freshness or evidence conditions. READY is not a confirmed post.
5. Arm live publishing explicitly with `ENABLE LIVE` after reviewing a sample of actual READY headlines and the authorized rights. A live test may incur X and AI charges. The system rechecks current rules and automatically sends eligible READY news in automatic mode. An X success receipt is required for PUBLISHED. Payment failure, uncertain sends, authentication failures and X rate limits retain conservative disarm/reconciliation behavior; operator intervention can still be needed. No automatic resends of uncertain delivery. Provider fetch errors retain automatic cooldown/recovery. Do not expect automatic rearming after a restart.
6. Weekly: Saturday recap and Sunday key events at 12:00 PM Asia/Manila. Their independent auto publishing controls and historical records are unchanged. Configure weekly data rights and format separately; long-form requires account eligibility.

## Validation and limitations
Local tests use SQLite and mocked provider responses. Chromium uses simulated HTTP responses. No real X posts, AI calls, Finnhub redirect calls or production connections were made in tests. PostgreSQL integration tests are included for a dedicated TEST_DATABASE_URL and GitHub Actions but not executed locally; Docker/Railway build and live credentials also remain untested. Review actual provider terms and API quota. Trust is rule-based, not general semantic truth verification; advanced embeddings, automated unrestricted rewriting, comprehensive supersession detection and general independent verification remain incomplete. Unknown sources and serious disputed claims remain held. This is not a fully validated production release.

Run:

```sh
python -m unittest discover -s tests -v
python -m compileall -q newsx
node --check newsx/static/app.js
python tests/browser_smoke.py # Playwright + Chromium required
python benchmark.py
python benchmark_weekly.py
python benchmark_trusted.py
```

See TEST_RESULTS.txt for measured local results. No additional server service is needed; keep one application replica with the existing PostgreSQL database.
