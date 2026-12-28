-- What the user added while the task was already going: [{"text": "...", "at": "..."}]. Only ever added to.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS notes JSONB NOT NULL DEFAULT '[]';
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS notes_read INT NOT NULL DEFAULT 0; -- how many of them the task has taken in
