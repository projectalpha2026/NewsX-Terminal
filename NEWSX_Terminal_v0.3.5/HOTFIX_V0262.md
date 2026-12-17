# NEWSX v0.2.6.2 — Action feedback and news visibility

## Changes
- Visible persistent action response in the lower-right corner, with a separate message inside the story/weekly editor. Pending, successful, warning and failed responses are distinguished. Dismiss the response with ×.
- Prevent concurrent button actions and disable the active button while waiting. Settings edits display an unsaved notice. Save settings before arming; saves still disarm publishing. API errors are displayed; requests are not automatically retried.
- System & budget status on Overview and Settings: configured connection status, remaining local X and AI budget estimates, source error count, 80% and exhausted budget warnings. Actual account balances are not exposed by these checks; consult provider consoles. X 402 and 429 responses from the individual story publisher are identified as payment/rate-limit issues; uncertain delivery is never automatically retried.
- Overview and Live News now default to a 24-hour recent view, including GDELT discovery items with no original publication timestamp (shown as discovery, using detection time only for visibility). Older or future-dated articles, duplicates and rejected stories are not in that view. Fresh, all and other filters remain available. The publication freshness policy is unchanged. Sources shows 24-hour stored detections and last detection timestamp per feed; these are record counts, not a count of every fetched item.
- Existing OAuth, weekly scheduling, PostgreSQL, OpenAI, source rights, publishing rules and deployment settings are preserved. No schema migration and no new environment variables are required.

## Upgrade
Disarm publishing and back up PostgreSQL. Extract to a new directory. From PowerShell in the new directory, assuming it has no .git folder:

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

Inspect staged changes for secrets before committing. Then:

```powershell
git commit -m "NEWSX v0.2.6.2 action feedback and news visibility"
git push -u origin main
```

Allow CI to complete and redeploy on Railway. Keep existing variables and encryption key. Ctrl+F5 to reload cached assets. Verify the version and try Save configuration; a success or failure should appear near the bottom-right. Saving settings disarms publishing, by design. Check the Sources and Posts panels before rearming. No live calls or posts were performed in development.

## Validation
110 local tests passed (119 total, 9 skipped PostgreSQL tests). Chromium smoke tests passed for pending/disabled Save button, success and rejection messages, preserved news during slow/failed reads and weekly preview. JS syntax check passed. Production PostgreSQL and live providers remain unverified in this environment. This does not fix unavailable source endpoints, guarantee current news, or implement live credit-balance retrieval.
