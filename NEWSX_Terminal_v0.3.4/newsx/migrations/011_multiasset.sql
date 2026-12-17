CREATE TABLE IF NOT EXISTS market_snapshots(provider TEXT NOT NULL,symbol TEXT NOT NULL,observed TEXT NOT NULL,price DOUBLE PRECISION NOT NULL,change DOUBLE PRECISION,unit TEXT NOT NULL,basis TEXT NOT NULL,fetched TEXT NOT NULL,PRIMARY KEY(provider,symbol,observed));
CREATE INDEX IF NOT EXISTS market_snapshots_observed ON market_snapshots(observed);
CREATE TABLE IF NOT EXISTS market_signals(provider TEXT NOT NULL,symbol TEXT NOT NULL,observed TEXT NOT NULL,band INTEGER NOT NULL,priority INTEGER NOT NULL,message TEXT NOT NULL,kind TEXT NOT NULL,PRIMARY KEY(provider,symbol,kind));
CREATE TABLE IF NOT EXISTS market_sessions(provider TEXT PRIMARY KEY,state TEXT NOT NULL,fetched TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS market_cap_observations(symbol TEXT NOT NULL,day TEXT NOT NULL,currency TEXT NOT NULL,value DOUBLE PRECISION NOT NULL,fetched TEXT NOT NULL,PRIMARY KEY(symbol,day,currency));
INSERT INTO newsx_schema(version) VALUES (11) ON CONFLICT DO NOTHING;
