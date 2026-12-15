# NEWSX v0.3.3 — Editorial Intelligence & Autonomous Conflict Resolution

## Upgrade safely

This release starts from v0.3.2 including the schema-11 hotfix. Back up PostgreSQL using your Railway/database backup workflow; disarm live publishing and stop the old replica before applying the upgrade. Retain the existing DATABASE_URL, encrypted OAuth credentials, token encryption key, password, domain, OpenAI settings and provider keys. No new secrets or paid service is required. Use one replica only. Do not reset the database or change the migration ledger manually.

PostgreSQL migration 012 adds two tables (`editorial_resolutions`, `editorial_checks`), three indexes and an active-alert view. Existing `editorial_flags`, stories, publication attempts, receipts and OAuth data are retained. Bundled migration numbers and declarations must be contiguous; the database ledger is also validated. A newer unsupported schema or gap stops startup rather than downgrading data. SQLite local schema advances from 12 to 13. PostgreSQL schema 12 cannot be reopened by earlier schema-11 builds; use a compatible forward fix or a verified backup restore if rollback is needed. Restoring a backup can lose newer publication receipts; keep live publishing disarmed until reconciling X history.

## Editorial rules and historical reconciliation

The engine classifies narrow, explicit contexts before applying the existing lexical similarity and contradiction checks. It recognizes:

- Retired, exactly formatted, generated Coinbase observations from the internal Coinbase source. Conflicts between two such records are archived. Unsent generated quote stories become duplicates; published receipts and uncertain sends remain intact.
- Explicit simple economic headline claims with one country/region, one supported metric, one explicit month/year or quarter/year, one numeric value and comparable units. Different reporting periods or regions and forecast-versus-actual comparisons are distinct contexts.
- Precisely formatted market observations with a stated UTC date/time and matching symbol/basis but different observation timestamps.
- Narrow single-company earnings headlines with explicit name, cashtag, fiscal quarter/year, metric and monetary scale. Distinct issuers, fiscal periods and forecast/actual roles can be separated. No inferred ticker mapping.

Ambiguous headlines, same-context numerical disagreements, missing dates/units, mixed clauses, corrections, retractions, revisions, feed changes and publisher metadata changes are not automatically cleared. These rules establish different claim contexts, not truth. Similarity alone is not confirmation. A new official same-period extracted revision may supersede an older **unsent** official vintage (if the same source and a strictly later publication time); the revision alert remains active. The new revision is not automatically approved. No mass deletion or blanket approval.

The background worker checks up to 200 conflict relationships every 15 seconds when scanning is active. Previously checked unresolved pairs are revisited after one hour; unprocessed pairs take priority. Original alerts stay in `editorial_flags`; resolutions store rule, reason, state and timestamp. Reconciliation is transactional and repeat-safe. Legacy records can take multiple batches to clear. Existing manual or trusted publishing approval is not restored by the resolver itself. Reconsideration uses the existing rights/identity/freshness/importance/format/evidence checks; a valid prior deterministic extraction may be revalidated. Active alerts now block both automatic and manual sends, including manually approved stories, until evidence is resolved. This stricter behavior is deliberate; no generic manual override of unresolved alerts is included. The scheduler records task transitions; prolonged pending tasks are diagnostic, not automatic retries of uncertain sends.

## Where to inspect the results

1. Open **Posts → Editorial Intelligence**. Active shows unresolved relationships grouped by story; Resolved and Archived keep the audit history. All combines them. Search by original or related title/reason; use Previous/Next alerts. Click a title to compare source headlines, timestamps, evidence excerpts, original URLs and resolution reasons. The relationship detail view paginates 100 at a time.
2. **Preview reconciliation** performs a read-only dry run of the next eligible batch (not a whole-database preview). Automatic reconciliation runs separately while scanning; pause the scanner before reviewing a stable dry-run sample. No alert or story is modified by the preview.
3. **Overview → Editorial health** shows recorded relationship counts (all time), current status of today's detections and detection-to-confirmed-send latency for up to 1,000 of today's published individual stories. No fake counts. Worker states are process-local and reset at restart.
4. **Live News → Inspect** shows active eligibility blockers. A resolved alert does not grant rights, relax freshness, make a source verified, or guarantee that the story will be published. Source and trusted publisher permissions remain necessary. Enable live publishing only after checking the queue, source rights, and X connectivity.

## Deployment (existing nested-folder repository)

Extract the ZIP contents into `C:\NewsX\NEWSX_Terminal_v0.3.3` (Dockerfile and railway.json directly within that folder). From PowerShell:

```powershell
cd C:\NewsX
git status --short
git add -- NEWSX_Terminal_v0.3.3
git diff --cached --stat
git diff --cached --check
```

Review staged files for secrets and unrelated changes. Run separately:

```powershell
git commit -m "NEWSX v0.3.3 Editorial Intelligence"
git push origin main
```

Railway service: Root Directory `/NEWSX_Terminal_v0.3.3`, Railway Config File `/NEWSX_Terminal_v0.3.3/railway.json`, Dockerfile builder, start `python -m newsx.server`, health `/healthz`, one replica. For a flat repository root use `/` and `/railway.json`. Existing database and environment variables remain unchanged. Verify logs and successful startup, refresh the browser (Ctrl+F5), inspect active/archived alerts and check the worker diagnostics. A nested `.github/workflows/ci.yml` is not automatically discovered by GitHub Actions; copy a reviewed workflow to the repository root with a correct version-folder working directory if using CI.

## Local validation and limitations

See `TEST_RESULTS.txt` for actual results; run `RUN_TESTS.bat` or `python -m unittest discover -s tests -v`. For browser checks install Playwright and Chromium, then run `python tests/browser_smoke.py`, `python tests/browser_boot.py`, and `python tests/browser_editorial.py`. Set `CHROMIUM_PATH` if needed. Set `TEST_DATABASE_URL` only to a disposable PostgreSQL database: the integration tests create/drop dedicated test schemas. `python benchmark_editorial.py` runs a synthetic SQLite benchmark.

This release does not include general semantic event extraction, broad correction/supersession recognition, an LLM adjudication engine, or a new independent-source verification service. Unknown context remains held; genuine conflicting claims are not auto-resolved. Existing X unknown-delivery recovery remains manual/receipt-based, not an automatic retry. No automatic market-signal posting or lifetime all-time-high claims were added. Actual PostgreSQL, Docker, Railway, Windows launcher and authenticated provider/X integrations are not validated in the local environment unless explicitly noted in test results. No live API calls or GitHub pushes were made during this build. Prior v0.3.2 limits remain. All previous weekly schedules, dashboard pages, Fuel Loader, market monitoring, calendar, authorized source policy and startup-disarmed behavior are retained.
