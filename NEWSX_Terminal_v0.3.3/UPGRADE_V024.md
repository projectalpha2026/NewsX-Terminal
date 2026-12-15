# NEWSX v0.2.4 — Autonomous News Intelligence

## Safe upgrade from v0.2.3

This is a complete source distribution, not a patch. Preserve your Git repository and existing Railway PostgreSQL service. Disarm publishing first. Take a PostgreSQL backup and verify restoration on a separate database. Run CI before production rollout if possible. If Railway automatically deploys every push, disable auto-deploy until CI passes, or use a staging environment with a separate database and no X credentials.

1. Extract this ZIP over the existing local NEWSX checkout, preserving `.git` and local untracked secrets. Do not overwrite `.env` with an example.
2. In the checkout, run `git remote -v` and verify the target is `https://github.com/projectalpha2026/NewsX-Terminal.git` if you are still using that repository.
3. Run `git status --short`, `git diff --check`, then `git add -A` and `git diff --cached --stat`. Inspect all staged changes for secrets and unexpected files. Commit with `git commit -m "NEWSX v0.2.4 Autonomous News Intelligence"`, then `git push -u origin main`.
4. Verify GitHub Actions including PostgreSQL 17 integration tests and Docker build. Existing deployment settings and secret names do not change. Keep one replica, `/healthz`, PostgreSQL private networking, and serverless sleep disabled.
5. Deploy to Railway. A single database lease prevents deployment overlap; stop the old process first if the new process reports a held advisory lock. Do not remove the database volume or recreate PostgreSQL.
6. Log in after startup. Verify Overview shows PostgreSQL and version 0.2.4. Confirm existing news, configuration, calendar, market data, and attempts are retained. The schema migration automatically records version 3.
7. Start in Simulation mode and validate new feeds/market providers. Test drafts and review the evidence. X credentials and credits are not needed for this step.
8. Once ready, select manual or automatic mode, set the budget, verify X account/permissions, and explicitly arm. A settings change or restart disarms publishing. A pending uncertain delivery blocks new sends until resolved or abandoned without retry.

## Database changes

`003_autonomy.sql` adds `editorial_flags`, `macro_observations`, `forecasts`, `fomc_statements`, `feed_fingerprints`, and `retry_state`, plus new indexes. It does not delete or recreate existing tables. Local SQLite `user_version` advances to 4; hosted PostgreSQL `newsx_schema` advances to 3. Old code deliberately refuses newer PostgreSQL schemas: do not simply roll back to v0.2.3 against the upgraded database. Restore a pre-upgrade snapshot to a separate database and reconcile all X sends made after the backup before considering a rollback. Never blindly replay the queue. A forward fix is generally safer. The SQLite importer supports optional tables from newer releases and requires an empty PostgreSQL target.

## Optional provider variables

All existing variables stay as they are. To select a cloud model, configure **one** key/model pair in Railway:

```dotenv
GROQ_API_KEY=
GROQ_MODEL=
# or
GEMINI_API_KEY=
GEMINI_MODEL=
# or
OPENAI_API_KEY=
OPENAI_MODEL=
```

Use a model ID available to your actual provider account and compatible with chat completions. No model is assumed. In Settings choose the provider; in Sources explicitly attest that the source permits sending excerpts to the cloud. In a story editor, confirm the billable draft request. Cloud drafts are **manual-review only**; the server does not automatically send source text to paid AI. No automatic provider failover or background AI charge. Set spending limits with the provider. X publishing budget does not cover these AI charges, optional X diagnostic reads, or Railway hosting. Ollama and deterministic official templates remain available. Cloud endpoint contracts follow provider docs; authenticated calls not tested.

## Automatic publishing policy

* Official recognized Fed/BLS/BEA numerical releases can be eligible automatically if fresh, official HTTPS origin, rights enabled, source enabled, importance and category allowed, and exact deterministic evidence still matches at send time.
* Matching first-party assertions are an **opt-in narrow rule**, not general-purpose fact checking. Enable it in Settings only after reviewing rights; both feeds must have explicitly enabled publication rights and first-party/independence attestation. Two distinct preassigned organization groups, trusted HTTPS origins, fresh dates, identical specific declarative title text, no detected conflict/sensitive or speculative content, and valid editorial format are required. Syndicated, credited and joint reports detected by simple cues are excluded. Matching text alone cannot establish actual independence or correctness; the attestations must be accurate. General global news, discovery feeds, different paraphrases, unknown times and sensitive claims remain in review. No automatic publication of AI generated headlines or unsupported data. A source can be disabled at any time.
* Posts must start with `BREAKING:` or `JUST IN:` and remain under the conservative 280-character validation, no links, hashtags, emoji/format-control characters or multiline text. Official template text is checked again before sending. Manual approval is an operator attestation, not automated fact certification.
* No internal daily publishing quota. Source polling limits, external rate limits and estimated monthly X write budget still apply. A 402 or rejected request disarms. A timeout, 5xx or interrupted send is unknown and never automatically retried. A 429 explicitly rejected request may be requeued after its cooldown, fresh review and rearming. It is never automatically resent. In-flight requests cannot be canceled by disarm.
* In Posts, inspect unknown sends. Optional billable exact-text lookup checks your authenticated account's recent posts; it is limited to one page. A matching ID is a candidate, not an automatic resolution. A missing match is not proof of non-delivery. Reconcile a confirmed ID manually or abandon without retry; retain the attempt cost reservation and recent duplicate protection. No API credit balance endpoint is assumed. All cost figures are estimates, not invoices.

## Sources and macro intelligence

New official feeds: Bank of Canada press releases, Reserve Bank of Australia media releases, SEC litigation releases. They start disabled pending review of access and reuse terms; enable in Sources only when authorized. Litigation and sensitive stories require manual review. The public feed listings were checked, but actual RSS connectivity and provider licensing were not tested. No Kalshi integration. Existing Finnhub/Twelve Data/FRED/EIA/Treasury/NY Fed/Coinbase market coverage remains internal unless independently licensed and reviewed. GDELT is discovery only. Existing source fetch limits retained.

Calendar > Release intelligence displays recognized official observations only if their reporting period is explicitly present. Enter authorized pre-release forecasts with the correct series/unit and reporting period using the forecast button. A post-release or absent forecast does not generate a surprise. Actual minus forecast is computed in the same units; prior vintage is the previous recorded observation **for that reporting period**, not prior-month value. No licensed automated consensus provider is bundled. Extraction recognizes narrow existing CPI/PPI/PCE/NFP/GDP templates and an unemployment fallback, not every table, core index or revision. If the reporting period is absent, observation fields remain absent. FOMC comparisons are literal sentence-level diffs of captured official article bodies, beginning once snapshots exist; no invented sentiment rating or live speech transcription. Corrections are review flags for recent related reports, changes to captured RSS summaries, and recognized same-period macro revisions. They do not automatically post a correction or monitor every article body indefinitely.

## Validation and known limits

See `TEST_RESULTS.txt`. Local SQLite tests and a real Chromium smoke test ran against offline fixtures. PostgreSQL integration tests require the CI test database and driver; Docker, Railway, real provider credentials, actual live market prices, real X sends and actual publication latency were not tested here. The lexical token and sequence matching is not embedding-based semantic understanding. Scans can still miss paraphrases or flag different events; human review remains necessary. The benchmark is synthetic, not live throughput or a guarantee of faster performance. The additional checks cost processing time. PostgreSQL optimization adds indexes and removes one redundant lease query; no live database latency measurement. All external source/network capabilities should be confirmed in staging. Do not arm unattended production until tests and live source validation pass.

## Reference documentation
- https://www.bankofcanada.ca/rss-feeds/
- https://www.rba.gov.au/updates/rss-feeds.html
- https://www.sec.gov/about/rss-feeds
- https://console.groq.com/docs/openai
- https://ai.google.dev/gemini-api/docs/openai
- https://platform.openai.com/docs/api-reference/chat/create
