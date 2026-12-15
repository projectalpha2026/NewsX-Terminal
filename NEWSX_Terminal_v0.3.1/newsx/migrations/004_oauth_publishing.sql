CREATE TABLE IF NOT EXISTS x_account(slot INTEGER PRIMARY KEY CHECK(slot=1),uid TEXT NOT NULL,username TEXT NOT NULL,name TEXT NOT NULL,client_hash TEXT NOT NULL,cipher TEXT NOT NULL,expires BIGINT NOT NULL,status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS x_attempt_identity(attempt BIGINT PRIMARY KEY,story BIGINT NOT NULL,uid TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS x_attempt_story_idx ON x_attempt_identity(story);
CREATE TABLE IF NOT EXISTS ai_usage(request_id TEXT PRIMARY KEY,at TEXT NOT NULL,provider TEXT NOT NULL,model TEXT NOT NULL,input_tokens BIGINT,output_tokens BIGINT,estimated_cost DOUBLE PRECISION,reserved_cost DOUBLE PRECISION NOT NULL,status TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ai_usage_at_idx ON ai_usage(at);
CREATE INDEX IF NOT EXISTS stories_priority_idx ON stories(status,score DESC,published,id);
INSERT INTO newsx_schema(version) VALUES (4) ON CONFLICT DO NOTHING;
