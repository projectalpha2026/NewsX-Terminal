# NEWSX v0.2.5 upgrade and OAuth setup

## Before deployment

Disarm live publishing; make a verified backup of the existing PostgreSQL database, including the ability to restore it. Keep existing service, `DATABASE_URL`, `NEWSX_PASSWORD`, `NEWSX_PUBLIC_ORIGIN`, provider keys and OpenAI variables unchanged. Back up encryption key separately from database. Deploy one NEWSX replica only. No application volume required. Schema version 4 is additive: x_account, x_attempt_identity, ai_usage and indexes. Older app binaries deliberately reject a newer schema; do not roll back binaries alone. Restore a compatible pre-upgrade snapshot to a separate database if rollback is required, and reconcile any post-upgrade sends before arming.

## X developer application

Use the confidential Web App / Automated App or Bot type. Set Read and Write access where offered. Set website URL to `https://newsx-terminal-production.up.railway.app` and exact callback to:

```
https://newsx-terminal-production.up.railway.app/auth/x/callback
```

Substitute the real domain if changed. No trailing slash on `NEWSX_PUBLIC_ORIGIN`. X documentation: https://docs.x.com/fundamentals/authentication/oauth-2-0/authorization-code . Scopes requested: tweet.read, tweet.write, users.read, offline.access. No app-only bearer token. Client secret is NOT the old access-token secret.

## Railway variables

Set in the NEWSX application (not PostgreSQL):

```
X_CLIENT_ID=<client ID from X>
X_CLIENT_SECRET=<client secret from X>
NEWSX_TOKEN_ENCRYPTION_KEY=<stable Fernet key>
# Optional: X_EXPECTED_ACCOUNT_ID=<numeric X user ID>
```

PowerShell key generation (run locally and store securely; retain the trailing equals sign):

```powershell
$bytes = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($bytes)
[Convert]::ToBase64String($bytes).Replace('+','-').Replace('/','_')
$rng.Dispose()
```

Never commit actual values. Once any OAuth2 variable is set or a stored OAuth2 identity exists, NEWSX refuses silent fallback to legacy. Remove obsolete OAuth1 credentials after connection succeeds; no need to remove before migration. A missing/incorrect Fernet key blocks publishing. Do not rotate without planned migration or disconnect/reconnect. First successful connection pins the numeric user ID; disconnection does not erase the pin. Optional expected ID strengthens initial protection. Account change requires deliberate operator database migration after backup and reconciliation; there is no casual reset button.

## GitHub update from a freshly extracted directory

```powershell
cd "C:\NewsX\NEWSX_Terminal_v0.2.5"
git init -b main
git remote add origin https://github.com/projectalpha2026/NewsX-Terminal.git
git fetch origin main
git reset --mixed origin/main
git status --short
git diff --check
git add -A
git diff --cached --stat
git commit -m "NEWSX v0.2.5 OAuth2 and production publishing"
git push -u origin main
```

Only use this recipe in a newly extracted folder. If a Git repository already exists, verify its remote and use normal commit/push. Stop on failed fetch or reset; do not force push. Review staged files for secrets. Prefer private repo. Review GitHub Actions PostgreSQL integration and Docker build before promotion. Railway auto-deployment may run before CI if enabled; disable it during staging or use a protected deployment workflow. Use a database backup and disarm before updating.

## First connection and staged validation

1. Redeploy. Sign in to the HTTPS dashboard after adding all three OAuth2 variables (new login needed for OAuth callback cookie behavior). Confirm PostgreSQL and scanner healthy.
2. Settings → X API & budget → Connect / reconnect X. Confirm the account at X and grant the requested scopes. Identity lookup can incur X read charges. Callback returns to Settings. If denied or failed, check callback URL, scopes, credentials, session and intended account. Callback code is one use and expires quickly; restart the connection if needed.
3. Verify displayed username, account name and numeric user ID. The connection is disarmed. Identity lookup verifies authentication, not real write ability or actual credit balance. Token expiry and scopes are displayed. Automatic refresh runs when scanning and due, including disarmed operation; refresh uses an identity lookup, which may incur read charges. Manual Refresh token is available and disarms publishing.
4. Set OpenAI under Settings and ensure existing `OPENAI_API_KEY` and `OPENAI_MODEL` are correct and supported. Only source excerpts explicitly authorized for cloud processing may be drafted. New installations default to OpenAI; upgrade preserves selected provider. Configure the monthly AI budget and per-million token estimates for your selected model/provider. The defaults are illustrative assumptions (input $0.10, output $0.50 per million), not verified prices. Cloud drafts require operator consent and review. Usage is taken from provider-reported prompt/completion tokens; provider charges may differ. If usage is unknown, retain a conservative reservation (65,536 input and 512 completion tokens). Set provider-side hard limits separately. No automated AI requests by default.
5. Test live feed freshness in simulation mode. Approve one real, authorized, fresh news story after fact checking, change to manual mode, then arm explicitly and publish one controlled post only after checking X credits. Do not test with false BREAKING news. Verify receipt on X and local database. Switch to automatic only when the test succeeds and explicitly rearm. No internal daily quota; priority ordering prefers BREAKING then score and timestamp. General AI drafts still require review. Independent verification remains narrow, opt-in and source-authorized.
6. Restart once and verify tokens persist and publishing is disarmed. Check a token renewal (may incur read charges), disconnect and reconnect with the same account only when appropriate. If remote revocation fails, revoke the app from X settings; local token deletion does not guarantee immediate remote access-token revocation.

## Failure and recovery

- OAuth state is one-use, session-bound, 10-minute pending lifetime, in-memory only; restart invalidates pending flows. Tokens stored with authenticated Fernet encryption; key must survive deploys. Callback URL query values are not logged by application server (host/proxy logs are outside its control); no-referrer and redirect to clean URL. HTTPS hosted session uses SameSite=Lax only when OAuth variables are set, so X redirect can carry session; non-GET API routes continue to require same-origin and CSRF header.
- Renewals persist refreshing state before rotating. On timeout, rejection, mismatch or restart mid-rotation, reconnect manually; do not replay potentially consumed refresh token. Invalid account is blocked. A periodic renewal does not arm publishing.
- X publishing retains reservation, priority queue, duplicate and uncertain-send blocks. 401 triggers reconnect, 402 disarms, 429 enforces cooldown. Uncertain send is never automatically retried. Reconciliation only uses exact text matching on the same recorded OAuth account; old legacy sends without account records require manual inspection. No match is not proof of non-delivery.
- OAuth1 remains optional if no OAuth2 settings or persisted account exist. Explicit arming checks identity and locks credential fingerprint for the process; configure expected ID for cross-restart protection. Legacy remains unsuitable for new X apps and will be retired by X according to its current documentation.
- Estimated X cost reservations are not invoices or actual credits. AI cost tracking also uses estimates and configured prices. Actual write permission, API balances, live vendor connectivity, PostgreSQL runtime, Docker and Railway still need staging verification.

## Scope and limitations

Preserves minimal six-page UI, silent polling, TradFi and official feeds, existing source permissions, PostgreSQL history, editorial controls and no Kalshi. Duplicate improvements use lexical similarity and a small domain synonym table, not embeddings. Advanced draft validation is heuristic; AI output never counts as an independent factual source. Full unsupervised general news publishing, streaming press conferences, licensed real-time data and automated consensus forecasts are not delivered. Authentication tests use mocked HTTP responses; no real X or AI calls or API charges during development. See test results for exact pass/skip counts.
