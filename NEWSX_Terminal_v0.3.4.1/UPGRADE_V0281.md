# NEWSX v0.2.8.1 — Editorial & Intelligent Freshness Optimization

## Changes
- Separate `display_headline` from the public publishing headline. Overview and Live News use the clean presentation; the editor/copy/publisher retains publication-safe text, essential attribution and original evidence. Existing published receipts are unchanged. Recognized trailing publisher names/reporting labels are removed only for display. A publisher that is the subject of a headline is not removed. No AI request is needed for display cleanup.
- One-time settings update (`freshness_v0281` marker) installs the explicitly requested 180-minute global cap and category defaults. Existing per-source caps, category enable/disable selections, budgets, OAuth records and schedules remain intact. Existing category freshness overrides are replaced once with the requested settings. Later edits persist across restart. Blank category settings use the built-in default. The strictest global/source/category cap wins; 180 is the maximum global cap.
- Category defaults: Federal Reserve 5 minutes (all Fed-category stories, not just decisions); Economics 10 minutes (all macro-category stories); Stock Markets and Commodities 15; Crypto 30; Corporate News 60; Global News, Politics, Geopolitics and AI & Technology 120; Trending News 180. Classification uses headline keywords and is not a trained topic classifier. Fed/macro keyword matches take priority. Adjust category settings if needed. Coverage toggles remain separate from freshness.
- Stored stale stories with a publication timestamp cannot be approved/requeued via the review route. Known timestamps cannot be replaced. Same-source stale replay protection suppresses secondary stories with identical title and URL even if the feed changes the timestamp; first-party recurring releases can be admitted if their summary changes. Missing timestamps may be manually supplied only with explicit attestation. New stories still undergo review and the existing evidence checks. BREAKING is additionally held if more than 15 minutes old; the stricter category cap still applies. No automatic conversion of historical news into fresh news.
- Separate freshness, detection-delay and lifecycle signals, with exact cap and age in eligibility details. A detected delivery delay of at least 15 minutes is a diagnostic, not an independent publishing decision. The existing ready/review/stale/duplicate/failed/discovery/published workflow remains intact. General AI drafts remain operator-reviewed. AI model output cannot prove factual accuracy. Existing numerical/uncertainty/ticker checks, metering and rights checks are preserved; cache keys bumped to the new editorial version. The existing approved text still depends on explicit operator verification.
- In-feed priority ordering, separate existing worker pools, polling backoff after source errors, with provider minimums respected. No guaranteed improvement in provider latency. A source remains eligible for scheduled retry. Existing rate and budget controls remain.
- Compact table cells and non-wrapping statuses, cleaner inspection notifications, and conservative calendar display deduplication: an identical FRED date-only event is suppressed when an explicitly timed matching event on the same New York date exists. Original calendar records and weekly scheduler remain unchanged. Duplicate matching additionally recognizes identical titles that differ only by publisher suffix, not independent evidence.
- Additive PostgreSQL schema migration `008_freshness.sql` adds source/URL/status and category/publication indexes. SQLite development schema user_version becomes 9. No tables deleted. Internal version is 0.2.8.1; visible version labels remain hidden.

## Deployment
1. Disarm the running terminal. Back up PostgreSQL and check prior GitHub Actions. Keep the current database and token encryption key. Do not replace any secrets.
2. Extract the ZIP to a new local directory (for example `C:\NewsX\NEWSX_Terminal_v0.2.8.1`). Open PowerShell in the extracted root containing Dockerfile.
3. For a new directory without `.git`:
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
   Review staged contents for secrets before committing. Then:
   ```powershell
   git commit -m "NEWSX v0.2.8.1 Editorial and Freshness Optimization"
   git push -u origin main
   ```
4. Check CI PostgreSQL tests and Railway logs. Keep one replica, existing Dockerfile, PostgreSQL and all environment variables. No new required variables. Publishing is disarmed by default. Hard refresh the dashboard after successful deployment.
5. Settings: check category freshness and existing per-source limits, which may still be more restrictive. Keep all desired news coverage categories enabled. Use Sources diagnostics and inspect a fresh story before arming. Check connected X identity. A write permission or real credit balance cannot be guaranteed by a configuration check.
6. Existing weekly slots remain Saturday recap and Sunday key events, 12:00 Asia/Manila. Long-form and thread configuration unchanged.

## Testing and limitations
See TEST_RESULTS.txt. Tests use local SQLite or mocked provider responses; eleven PostgreSQL integration tests skipped because no dedicated database was configured. CI remains configured to execute against PostgreSQL 17 and build Docker. Browser tests use synthetic API fixtures, not a live Railway server. No authenticated provider requests or live posts were sent. No changes were pushed to GitHub. No source license is conferred by the upgrade. Publisher attribution remains necessary when the source requires it or the claim depends on its reporting. No unconditional autonomous publication of general AI drafts, advanced embeddings, trained trend classifier, live provider speed improvement or actual provider credit balance verification. Calendar consolidation is intentionally narrow. New default caps can increase the number of stories eligible for review, but not their verification status. Benchmarks are offline and not directly representative of production; ingestion throughput was lower than the previously reported v0.2.8 benchmark. An older build will reject schema 8; rollback should be coordinated with the pre-upgrade backup and reconciliation of any sends after that backup, never blindly restore a database that might forget published posts.
