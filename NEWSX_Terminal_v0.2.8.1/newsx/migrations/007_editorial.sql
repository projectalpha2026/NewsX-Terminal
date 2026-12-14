CREATE TABLE IF NOT EXISTS editorial_cache(cache_key TEXT PRIMARY KEY, headline TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS source_scan_metrics(source TEXT PRIMARY KEY, started TEXT NOT NULL, finished TEXT NOT NULL, duration_ms INTEGER NOT NULL, records INTEGER NOT NULL, latency_samples INTEGER NOT NULL, median_latency_seconds DOUBLE PRECISION);
CREATE INDEX IF NOT EXISTS stories_source_detected_idx ON stories(source,detected DESC);
CREATE INDEX IF NOT EXISTS stories_status_publication_idx ON stories(status,published DESC);
CREATE INDEX IF NOT EXISTS editorial_cache_created_idx ON editorial_cache(created);
INSERT INTO newsx_schema(version) VALUES (7) ON CONFLICT DO NOTHING;
