-- A task can sleep until someone answers an email. check_at is when to look next.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS check_at TIMESTAMPTZ NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'tasks_status_check' AND conrelid = 'tasks'::regclass
          AND pg_get_constraintdef(oid) LIKE '%watching%'
    ) THEN
        ALTER TABLE tasks DROP CONSTRAINT IF EXISTS tasks_status_check;
        ALTER TABLE tasks ADD CONSTRAINT tasks_status_check
            CHECK (status IN ('queued', 'running', 'waiting', 'watching', 'done', 'failed', 'cancelled'));
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS tasks_check_idx ON tasks (check_at) WHERE status = 'watching';
