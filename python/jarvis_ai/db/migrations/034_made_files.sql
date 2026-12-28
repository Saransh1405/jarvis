-- Files Jarvis makes. Making one again under the same name adds a version; the old one stays.
ALTER TABLE files ADD COLUMN IF NOT EXISTS task_id TEXT NULL;                -- the background task that made it
ALTER TABLE files ADD COLUMN IF NOT EXISTS version INT NOT NULL DEFAULT 1;
ALTER TABLE files ADD COLUMN IF NOT EXISTS content JSONB NULL;               -- what it was made from, to change it later
-- Every file here runs on every start, so a new source is added to this list, never in a later file.
ALTER TABLE files DROP CONSTRAINT IF EXISTS files_source_check;
ALTER TABLE files ADD CONSTRAINT files_source_check CHECK (source IN ('upload', 'telegram', 'made', 'email'));

CREATE INDEX IF NOT EXISTS files_task_idx ON files (task_id) WHERE task_id IS NOT NULL;
