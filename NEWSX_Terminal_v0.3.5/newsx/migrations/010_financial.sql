CREATE TABLE IF NOT EXISTS financial_events(id TEXT PRIMARY KEY,kind TEXT NOT NULL,time TEXT NOT NULL,source TEXT NOT NULL,payload TEXT NOT NULL,fetched TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS financial_events_kind_time ON financial_events(kind,time);
INSERT INTO newsx_schema(version) VALUES (10) ON CONFLICT DO NOTHING;
