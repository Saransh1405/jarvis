-- What each bot has already told the user, so its next report can lead with what is new.
CREATE TABLE IF NOT EXISTS findings (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    TEXT NOT NULL,
    bot_id     TEXT NULL,             -- NULL = the main bot
    task_id    TEXT NOT NULL,
    skill_id   TEXT NULL,             -- set when a skill or routine found it
    text       TEXT NOT NULL,
    url        TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS findings_bot_idx ON findings (user_id, bot_id, created_at DESC);
CREATE INDEX IF NOT EXISTS findings_task_idx ON findings (task_id);
CREATE INDEX IF NOT EXISTS tasks_reports_idx ON tasks (user_id, bot_id, finished_at DESC) WHERE goal IS NOT NULL;
