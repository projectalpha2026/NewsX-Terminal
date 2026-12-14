# v0.2.6.1 dashboard hotfix

Root cause found in v0.2.6: the AI usage summary SELECT uses four unnamed COALESCE columns. PostgreSQL returns duplicate column names and the custom mapping row factory overwrites them, leading to IndexError on positional access. SQLite did not reproduce this in the original tests. Unique aliases and named access fix the query. A new test simulates PostgreSQL result naming with the actual row adapter. Unexpected API failures now return sanitized JSON and log exception type and code location, and the browser reports non-JSON HTTP responses without discarding existing content.

Disarm live publishing and back up PostgreSQL before updating. No database migration or variable changes are required. For a full package extracted to a fresh folder, initialize git, add the existing origin, fetch origin/main, and reset --mixed origin/main to attach existing history without overwriting files. Review changes and secrets before committing; never force push. Wait for GitHub CI and Railway deployment. Verify version 0.2.6.1 and sign in again if required. If an error persists, inspect Railway deployment logs for NEWSX API failure; redact secrets.

Validation: 109 local tests passed, 9 live PostgreSQL tests skipped (no live server/driver); Chromium smoke test passed, JS syntax checked. No live API calls or deployment performed.
