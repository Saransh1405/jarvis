-- A shared skill can be used by every bot. files = what belongs to a skill, as a message names it: [{"id", "name", "mime", "pages"}].
ALTER TABLE skills ADD COLUMN IF NOT EXISTS shared BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE skills ADD COLUMN IF NOT EXISTS files JSONB NOT NULL DEFAULT '[]';

-- It was put in a skill once, so it isn't cleaned up as an upload that nobody sent.
ALTER TABLE files ADD COLUMN IF NOT EXISTS kept BOOLEAN NOT NULL DEFAULT FALSE;
