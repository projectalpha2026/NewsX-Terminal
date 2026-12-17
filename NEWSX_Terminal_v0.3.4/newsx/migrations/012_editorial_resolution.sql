CREATE TABLE IF NOT EXISTS editorial_resolutions(story BIGINT NOT NULL,related BIGINT NOT NULL,kind TEXT NOT NULL,state TEXT NOT NULL,reason TEXT NOT NULL,resolved TEXT NOT NULL,rule TEXT NOT NULL,PRIMARY KEY(story,related,kind));
CREATE TABLE IF NOT EXISTS editorial_checks(story BIGINT NOT NULL,related BIGINT NOT NULL,kind TEXT NOT NULL,checked TEXT NOT NULL,PRIMARY KEY(story,related,kind));
CREATE INDEX IF NOT EXISTS editorial_flags_created_idx ON editorial_flags(created,story,related);
CREATE INDEX IF NOT EXISTS editorial_resolution_state_idx ON editorial_resolutions(state,resolved);
CREATE INDEX IF NOT EXISTS editorial_checks_checked_idx ON editorial_checks(checked);
CREATE OR REPLACE VIEW active_editorial_flags AS SELECT f.* FROM editorial_flags f WHERE NOT EXISTS (SELECT 1 FROM editorial_resolutions r WHERE r.story=f.story AND r.related=f.related AND r.kind=f.kind);
INSERT INTO newsx_schema(version) VALUES (12) ON CONFLICT DO NOTHING;
