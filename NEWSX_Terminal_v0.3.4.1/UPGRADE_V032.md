# NEWSX v0.3.2 — Boot Experience

A frontend-only incremental upgrade based on the complete v0.3.1 package. No new dependencies, environment variables, database migrations, services or changes to the scanner, source rights, publication authorization, OpenAI/OAuth, calendar, market intelligence, or weekly schedules. The existing server still starts disarmed. Earlier release limitations still apply.

## Experience

- Initial page load checks the authenticated session. The full-screen black loader uses the same NEWSX wordmark text/font/weight as the existing interface, scaled up. It does not trace or redraw the low-resolution screenshot. A monochrome silver fill rises through the letters with a subtle animated surface, followed by a white X pulse and a 200 ms fade. No image/video assets, third-party requests or artificial minimum loading duration.
- On a fresh login, the loader runs after password submission. An unauthenticated session check reveals the normal login form. Refresh with a valid session runs the loader again. The lock-session action remains unchanged.
- Progress measures completed browser initialization milestones, not real-time upstream provider synchronization, byte-level progress or percentage of all provider data available. The current backend returns configuration, cached markets, calendar and other dashboard data in one `/api/state` response, so they are intentionally not shown as separate fake milestones.

| Milestone | Actual completion |
|---|---|
| 0% | Checking session / login |
| 20% | Authenticated session established |
| 70% | Dashboard state response received |
| 90% | Recent stories request completed or failed explicitly (Overview only) |
| 100% | Initial page committed to the DOM |

The OAuth-return Settings page skips the separate stories request and advances directly from state to completion. Fast responses may skip visible intermediate stages. The fill interpolates between the measured milestones. A small NEWSX shimmer appears in the header during navigation; background refresh does not display either loader.

## Resilience and accessibility

- Read requests and password login are bounded by a 10-second browser-side AbortController deadline per request (including JSON body). Existing publishing/mutation requests retain their original timeout semantics. A client abort does not necessarily cancel backend work.
- A session or initial state connection failure presents a retry action, not fabricated zero metrics or an authenticated dashboard without state. A failed initial recent-news read renders the rest of the dashboard with an explicit unavailable-news message; ordinary automatic refresh retries it. A 401 returns to the lock screen. Market data availability is determined by existing provider/status logic.
- Application controls are inert during startup. The status is announced through an ARIA live region and a native progress element. Focus returns to the page title or password/retry button. Reduced-motion preferences disable wave, pulse, shimmer and visual transitions. No inline script/style changes or weakening of CSP.
- No polling, new provider requests, publishing, approval, settings saves or source authorization are triggered by the animation itself. Initial data requests are the existing session/state/stories reads; login remains the existing authenticated POST. No new persisted settings.

## Deployment

Disarm live publishing and back up PostgreSQL before redeployment. Extract into `C:\NewsX\NEWSX_Terminal_v0.3.2` if using the established version-folder repository. From `C:\NewsX`, stage that folder only, check staged changes and credentials, commit, then push main. Set Railway Root Directory `/NEWSX_Terminal_v0.3.2` and Railway Config File `/NEWSX_Terminal_v0.3.2/railway.json`. Keep the existing Dockerfile builder, one replica, `/healthz`, PostgreSQL database, encryption key and other variables. The database schema remains 011. After the deployment succeeds, hard-refresh the browser (Ctrl+F5); authenticate and check Overview, Sources and Posts. Review the READY queue before deliberately rearming.

## Tests

`python -m unittest discover -s tests -v` runs the inherited regression suite. With Playwright and Chromium installed, run `python tests/browser_smoke.py` and `python tests/browser_boot.py`. `CHROMIUM_PATH` can override the local browser executable. Browser fixtures are synthetic; they never call live financial or X APIs. See TEST_RESULTS.txt for measured results. PostgreSQL, Docker, Windows and Railway deployment are not live-tested here.
