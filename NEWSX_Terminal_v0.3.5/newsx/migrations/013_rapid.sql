CREATE TABLE IF NOT EXISTS rapid_approvals(story BIGINT PRIMARY KEY, at TEXT NOT NULL, lane TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rapid_batches(id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rapid_market_jobs(story BIGINT PRIMARY KEY, provider TEXT NOT NULL, symbol TEXT NOT NULL, observed TEXT NOT NULL, band INTEGER NOT NULL, headline TEXT NOT NULL, UNIQUE(provider,symbol,observed));
CREATE INDEX IF NOT EXISTS rapid_approval_time_idx ON rapid_approvals(at);
CREATE INDEX IF NOT EXISTS rapid_market_symbol_idx ON rapid_market_jobs(provider,symbol,observed);
INSERT INTO newsx_schema(version) VALUES (13);
