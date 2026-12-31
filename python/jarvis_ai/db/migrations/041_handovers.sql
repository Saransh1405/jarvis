-- A bot can give part of its work to another bot. That part is a task of its own, linked to the one that waits for it.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS parent_id UUID NULL REFERENCES tasks (id) ON DELETE CASCADE;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS said TEXT NULL;           -- what the user asked the first bot; request is what that bot wrote
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS limit_inr NUMERIC(10, 2) NULL;  -- its share of the first task's spending limit

CREATE INDEX IF NOT EXISTS tasks_parent_idx ON tasks (parent_id) WHERE parent_id IS NOT NULL;
