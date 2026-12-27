-- A routine can start when something happens instead of at a set time: {"kind": "email", "from": [...], "subject": [...], "words": [...]}
ALTER TABLE skills ADD COLUMN IF NOT EXISTS trigger JSONB NULL;
ALTER TABLE skills ADD COLUMN IF NOT EXISTS trigger_from TIMESTAMPTZ NULL;      -- only what happened after this counts
ALTER TABLE skills ADD COLUMN IF NOT EXISTS trigger_check_at TIMESTAMPTZ NULL;  -- when to look next

CREATE INDEX IF NOT EXISTS skills_trigger_idx ON skills (trigger_check_at) WHERE trigger IS NOT NULL AND NOT paused;

-- What each routine has seen, so nothing starts it twice. Only the event's id is kept, not what it says.
CREATE TABLE IF NOT EXISTS trigger_events (
    skill_id   UUID NOT NULL REFERENCES skills (id) ON DELETE CASCADE,
    key        TEXT NOT NULL,             -- such as Gmail's message id
    status     TEXT NOT NULL,
    found_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ NULL,
    PRIMARY KEY (skill_id, key),
    CONSTRAINT trigger_events_status_check CHECK (status IN ('waiting', 'started', 'skipped'))
);

-- What started the task, such as the email, already marked as written by other people.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS input TEXT NULL;
