-- What each bot may do without asking: {"send_email": "allow" | "ask" | "never"}. Missing = default.
ALTER TABLE bots ADD COLUMN IF NOT EXISTS rules JSONB NOT NULL DEFAULT '{}';

-- Skills: instructions a bot can follow again. A skill with days and at_time is a routine.
CREATE TABLE IF NOT EXISTS skills (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      TEXT NOT NULL,
    bot_id       TEXT NULL,             -- NULL = the main bot
    name         TEXT NOT NULL,
    instructions TEXT NOT NULL,
    steps        TEXT[] NOT NULL DEFAULT '{}',  -- empty = plan again on every run
    days         INT[] NULL,            -- 0 = Monday
    at_time      TEXT NULL,             -- HH:MM in the user's time zone
    paused       BOOLEAN NOT NULL DEFAULT FALSE,
    next_run_at  TIMESTAMPTZ NULL,
    last_run_at  TIMESTAMPTZ NULL,
    last_task_id TEXT NULL,
    last_error   TEXT NULL,
    failures     INT NOT NULL DEFAULT 0,  -- in a row
    runs         INT NOT NULL DEFAULT 0,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS skills_user_idx ON skills (user_id, created_at);
CREATE INDEX IF NOT EXISTS skills_due_idx ON skills (next_run_at) WHERE days IS NOT NULL AND NOT paused;

ALTER TABLE tasks ADD COLUMN IF NOT EXISTS skill_id TEXT NULL;
