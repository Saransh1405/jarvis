-- One row per cloud browser session, to enforce plan hours and to find a task's open browser.
CREATE TABLE IF NOT EXISTS browser_sessions (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    TEXT NOT NULL,
    task_id    TEXT NOT NULL,
    remote_id  TEXT NULL,             -- the provider's id; NULL while it is starting
    started_at TIMESTAMPTZ NOT NULL,
    ends_by    TIMESTAMPTZ NOT NULL,  -- the provider closes it by then at the latest
    idle_by    TIMESTAMPTZ NULL,      -- set while it waits for the user
    ended_at   TIMESTAMPTZ NULL
);

-- One open browser per user, whichever process asks.
CREATE UNIQUE INDEX IF NOT EXISTS browser_sessions_open_idx ON browser_sessions (user_id) WHERE ended_at IS NULL;
CREATE INDEX IF NOT EXISTS browser_sessions_user_idx ON browser_sessions (user_id, started_at);
