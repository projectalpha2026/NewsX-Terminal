CREATE TABLE IF NOT EXISTS calendar_checks(source TEXT PRIMARY KEY, checked TEXT NOT NULL, error TEXT, count INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS calendar_changes(source TEXT NOT NULL, title TEXT NOT NULL, old_time TEXT NOT NULL, new_time TEXT NOT NULL, detected TEXT NOT NULL, PRIMARY KEY(source,title,old_time,new_time));
CREATE TABLE IF NOT EXISTS custom_feeds(id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL, format TEXT NOT NULL, interval INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS diagnostics(service TEXT PRIMARY KEY, status TEXT NOT NULL, detail TEXT NOT NULL, checked TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS auto_drafts(story BIGINT PRIMARY KEY, at TEXT NOT NULL, status TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS stories_detected_status_idx ON stories(detected DESC,status);
CREATE INDEX IF NOT EXISTS calendar_time_idx ON calendar(time);
CREATE INDEX IF NOT EXISTS logs_at_idx ON logs(at);
INSERT INTO newsx_schema(version) VALUES (6) ON CONFLICT DO NOTHING;
