# v0.3.5 deployment update

Follow [UPGRADE_V035.md](UPGRADE_V035.md) first. Root Directory `/NEWSX_Terminal_v0.3.5`; Railway Config File `/NEWSX_Terminal_v0.3.5/railway.json`. Back up the existing PostgreSQL database; additive migration 013 upgrades it to schema 13. Keep the existing variables and encryption key. Publishing starts disarmed.

# v0.3.4.1 deployment update

Follow [UPGRADE_V0341.md](UPGRADE_V0341.md) first. Root Directory `/NEWSX_Terminal_v0.3.4.1`, Railway Config File `/NEWSX_Terminal_v0.3.4.1/railway.json`. Existing schema 12 and settings retained. No new migrations or variables. Back up PostgreSQL and keep the encryption key. Live publishing starts disarmed.

# v0.3.3 deployment update

Follow [UPGRADE_V033.md](UPGRADE_V033.md) first. Root Directory `/NEWSX_Terminal_v0.3.3`, Railway Config File `/NEWSX_Terminal_v0.3.3/railway.json` for nested version folders. Back up the database; migration 012 is additive. Retain PostgreSQL, OAuth encryption key and environment variables. Live publishing starts disarmed.

# v0.3.2 deployment update

Follow [UPGRADE_V032.md](UPGRADE_V032.md) first. Root Directory `/NEWSX_Terminal_v0.3.2`, Railway Config File `/NEWSX_Terminal_v0.3.2/railway.json` for nested version-folder repositories. No new migration or variables; retain existing PostgreSQL, encryption key and credentials.

# v0.3.1 deployment update

Follow [UPGRADE_V031.md](UPGRADE_V031.md) first. Set Root Directory `/NEWSX_Terminal_v0.3.1`, Railway Config File `/NEWSX_Terminal_v0.3.1/railway.json` for nested version-folder repositories. Keep PostgreSQL, encryption key and existing credentials; migration 011 is additive. No new required variables.

# v0.3.0 deployment update

Follow [UPGRADE_V030.md](UPGRADE_V030.md) first; existing v0.2.9 instructions below remain historical. Use `/NEWSX_Terminal_v0.3.0` and `/NEWSX_Terminal_v0.3.0/railway.json` for version-folder repositories. Only new optional secret: TRADING_ECONOMICS_API_KEY.

# v0.2.9 deployment update

Read [UPGRADE_V029.md](UPGRADE_V029.md) for current deployment and trusted publisher setup. No new environment variables. Existing database, credentials, encryption key and domain must be retained. For a repository containing versioned subdirectories, set Root Directory to the new application subdirectory and set the Railway config file path separately.

# v0.2.8.1 deployment update

Follow [UPGRADE_V0281.md](UPGRADE_V0281.md) for additive migration 008 and the one-time category settings update. Keep the existing PostgreSQL database, OAuth credentials and encryption key.

# v0.2.8 deployment update

Follow [UPGRADE_V028.md](UPGRADE_V028.md). Additive migration 007, existing PostgreSQL and credentials, no additional required variables or services. Back up before deployment and keep one replica.

# v0.2.7 deployment update

Follow [UPGRADE_V027.md](UPGRADE_V027.md) before the historical deployment instructions below. No new required variables. Optional `NEWSX_FEED_HOSTS` enables approved custom public feed hosts. Migration 006 is additive; back up PostgreSQL before deploying.

# NEWSX v0.2.6 — Railway deployment

**Existing deployments: follow [UPGRADE_V026.md](UPGRADE_V026.md) first.** The existing OAuth setup is in [UPGRADE_V025.md](UPGRADE_V025.md). No new weekly environment variables or services. The remaining instructions below are retained v0.2.4 infrastructure guidance; OAuth 1.0a details are legacy-only and superseded by the v0.2.5 guide for new X applications.

# Upgrade notice

For v0.2.4 changes, new optional variables, upgrade/rollback steps, editorial policy and validation, read [UPGRADE_V024.md](UPGRADE_V024.md) first.

# NEWSX v0.2.4 — PostgreSQL on Railway

## Architecture
One NEWSX Docker service (one replica, one worker) plus a PostgreSQL service in the same Railway project. The database service owns its persistent volume. NEWSX needs no application volume in hosted mode. PostgreSQL is mandatory for `python -m newsx.server`; there is no SQLite fallback. The Windows launcher continues to use local SQLite for development only.

## 1. GitHub
Extract the ZIP. Create a private, empty GitHub repository and upload this directory (including hidden files). Do not upload actual credentials, `.env`, database files or backups.

```powershell
git init -b main
git add .
git status --short
git commit -m "NEWSX v0.2.4 PostgreSQL"
git remote add origin https://github.com/YOUR_USERNAME/NEWSX-Terminal.git
git push -u origin main
```
For an existing repository, commit the new files on its existing branch instead of running `git init` again. Review GitHub Actions: CI includes PostgreSQL 17 integration tests and a Docker build.

## 2. Railway
1. Create a project and add a PostgreSQL service using Railway's PostgreSQL template. Leave its database volume attached. Keep PostgreSQL private.
2. Add a service from the private GitHub repository. Name it NEWSX. Generate an HTTPS public domain for the app (not the database).
3. In NEWSX service Variables, add `DATABASE_URL` referencing the database service's **private** connection URL. For a service named `Postgres`, use `${{Postgres.DATABASE_URL}}` (adjust the service name to match). Confirm the database variable resolves to an internal Railway host. If the template exposes a public URL under that name, use its private URL variable or construct an internal URL from its connection variables instead.
4. Add `NEWSX_PASSWORD` with a unique random 32+ character password (allowed length 16–256). Do not use the example value.
5. Railway normally supplies `RAILWAY_PUBLIC_DOMAIN`; if needed set `NEWSX_PUBLIC_ORIGIN=https://your-domain.up.railway.app` (no trailing slash). No `NEWSX_DATA` setting or application volume is required. Remove obsolete app volume checks/config from previous deployment. Do not delete any old volume until its data is safely migrated or deliberately abandoned.
6. Deploy the app. The included `railway.json` and Dockerfile configure the server entry point, one replica, and `/healthz`. Use one replica only; disable serverless/sleep. Confirm the logs show `NEWSX server initialized; publishing disarmed` and healthcheck succeeds. Sign into the HTTPS dashboard. The Overview shows PostgreSQL.
7. Set mode to Simulation while testing. Verify source fetch results; a healthy server does not guarantee all external feeds are reachable. X credentials are optional until ready to publish.

Example app variables (Railway Raw Editor, replace password):

```dotenv
DATABASE_URL=${{Postgres.DATABASE_URL}}
NEWSX_PASSWORD=REPLACE_WITH_YOUR_UNIQUE_RANDOM_PASSWORD
```

Optional X publishing variables (set privately in Railway):

```dotenv
X_API_KEY=
X_API_SECRET=
X_ACCESS_TOKEN=
X_ACCESS_SECRET=
```

The X account must grant user-context write access and have sufficient credits. Arm publishing explicitly through the dashboard after verifying the source permissions, headlines, configuration and budget. Restarts disarm live publishing. An unresolved send is marked unknown and is never retried automatically. Daily internal quota is unlimited, but source/platform limits and budget still apply.

## 3. Database migration and backup
On startup the application applies `newsx/migrations/001_initial.sql` `002_market_intelligence.sql` and `003_autonomy.sql` transactionally and records its version in `newsx_schema`. A PostgreSQL session-level advisory lock prevents two NEWSX workers from owning the same database. A dedicated locked connection owns the lease; a bounded pool of up to five separate connections handles transactions. The lease never reconnects automatically. Restart the service after resolving a database outage. During deploy overlap, the new process may fail until the old one exits; stop the old process before redeploying if necessary.

Enable scheduled backups on the **PostgreSQL service** and verify restoration. PostgreSQL mode does not write daily SQLite backups to app disk. Use Railway's backup functionality or `pg_dump` stored outside the app service. A volume alone is not a backup. Keep credentials out of command-line history and logs.

### Optional import of existing SQLite history
Skip this for a fresh installation. Do this before the first NEWSX hosted startup: stop both the old scanner and the new app, take an SQLite backup (including WAL contents; use SQLite backup API or a clean shutdown), and connect to a dedicated empty target database from an environment with access to it. Use `DATABASE_URL` as a secure environment variable. Run:

```text
python -m newsx.import_sqlite /path/to/newsx.db --confirm-empty-target
```

The importer validates v0.2.x table/column names, refuses a nonempty target, copies all records in a transaction, advances identity counters and marks interrupted sends unknown. It will not overwrite an already initialized deployment (including default config records). Never erase production data merely to make the import work. Keep the original file. Use an authorized private connection, temporary secure tunnel or Railway CLI connection as appropriate. Test on a disposable database first; the live importer integration test is provided but not executed in the development container.

## 4. Optional AI
For hosted Ollama, deploy a separate private service with the model installed and set `NEWSX_OLLAMA_URL=http://ollama.railway.internal:11434`. A local Windows Ollama instance is not reachable automatically. Official templates and manual drafts work without it. Optional cloud drafting supports Groq, Gemini and OpenAI; see UPGRADE_V024.md. General global news remains in editorial review unless the narrow first-party matching rule is explicitly enabled and every gate passes.

## 5. Troubleshooting
- Missing DATABASE_URL: application refuses to start rather than writing to ephemeral SQLite.
- Connection error: verify the private service reference, database status and same project/environment.
- Lock held: one active NEWSX instance per database; stop the old instance before retrying.
- Invalid host/origin: match the exact HTTPS app domain.
- Database lost during operation: publishing fails closed; inspect logs and restart after recovery, then reconcile or abandon without retry any unknown sends before arming.
- Healthcheck failure: inspect service logs; `/healthz` checks running scanner and database access. Railway's deploy healthcheck is not a continuous external monitor.

## Official references
- https://docs.railway.com/databases/postgresql
- https://docs.railway.com/databases/build-a-database-service
- https://railway.com/guides/postgres-backups-restores
