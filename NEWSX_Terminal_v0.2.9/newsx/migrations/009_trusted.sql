CREATE TABLE IF NOT EXISTS publisher_metadata(story BIGINT PRIMARY KEY,publisher TEXT NOT NULL,origin_url TEXT);
CREATE TABLE IF NOT EXISTS trusted_checks(story BIGINT PRIMARY KEY,checked TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS stories_review_priority_idx ON stories(status,score DESC,published DESC);
INSERT INTO newsx_schema(version) VALUES (9) ON CONFLICT DO NOTHING;
