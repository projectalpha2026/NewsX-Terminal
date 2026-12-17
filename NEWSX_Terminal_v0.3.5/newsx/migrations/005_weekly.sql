CREATE TABLE IF NOT EXISTS weekly_jobs(job TEXT PRIMARY KEY,kind TEXT NOT NULL,due TEXT NOT NULL,status TEXT NOT NULL,body TEXT NOT NULL,evidence TEXT NOT NULL,edited INTEGER NOT NULL DEFAULT 0,approved INTEGER NOT NULL DEFAULT 0,parts TEXT NOT NULL DEFAULT '[]',receipts TEXT NOT NULL DEFAULT '[]',uid TEXT,reason TEXT NOT NULL DEFAULT '',updated TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS weekly_due_idx ON weekly_jobs(status,due);
CREATE TABLE IF NOT EXISTS weekly_attempts(request_id TEXT PRIMARY KEY,job TEXT NOT NULL REFERENCES weekly_jobs(job),part INTEGER NOT NULL,at TEXT NOT NULL,text TEXT NOT NULL,uid TEXT NOT NULL,cost DOUBLE PRECISION NOT NULL,result TEXT NOT NULL,xid TEXT,cooldown TEXT);
CREATE INDEX IF NOT EXISTS weekly_attempts_at_idx ON weekly_attempts(at);
CREATE INDEX IF NOT EXISTS weekly_attempts_job_idx ON weekly_attempts(job,part);
CREATE TABLE IF NOT EXISTS weekly_calendar_health(source TEXT PRIMARY KEY,at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS weekly_ai_runs(job TEXT PRIMARY KEY REFERENCES weekly_jobs(job),at TEXT NOT NULL);
INSERT INTO newsx_schema(version) VALUES (5) ON CONFLICT DO NOTHING;
