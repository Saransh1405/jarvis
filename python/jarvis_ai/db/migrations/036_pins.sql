-- What the user pinned on the Files screen: files, and what tasks wrote.
ALTER TABLE files ADD COLUMN IF NOT EXISTS pinned BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS pinned BOOLEAN NOT NULL DEFAULT FALSE;
CREATE INDEX IF NOT EXISTS tasks_pinned_idx ON tasks (user_id) WHERE pinned;
