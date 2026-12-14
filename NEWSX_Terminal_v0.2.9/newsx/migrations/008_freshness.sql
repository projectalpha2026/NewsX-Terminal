CREATE INDEX IF NOT EXISTS stories_source_url_status_idx ON stories(source,url,status);
CREATE INDEX IF NOT EXISTS stories_category_published_idx ON stories(category,published DESC);
INSERT INTO newsx_schema(version) VALUES (8) ON CONFLICT DO NOTHING;
