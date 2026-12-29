-- Live reports: a page kept as blocks of data, which tasks and routines bring up to date.
CREATE TABLE IF NOT EXISTS reports (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    TEXT NOT NULL,
    bot_id     TEXT NULL,               -- NULL = the main bot
    name       TEXT NOT NULL,
    blocks     JSONB NOT NULL,          -- see reports/blocks.py
    how        TEXT NOT NULL DEFAULT '', -- the bot's note to itself: how to bring it up to date
    skill_id   TEXT NULL,               -- the skill or routine that wrote it last
    task_id    TEXT NULL,               -- the task that wrote it last
    share_key  TEXT NULL UNIQUE,        -- the end of the link that anyone can open. NULL = not shared
    version    INT NOT NULL DEFAULT 1,  -- goes up with every change
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX IF NOT EXISTS reports_name_idx ON reports (user_id, COALESCE(bot_id, ''), LOWER(name));
CREATE INDEX IF NOT EXISTS reports_task_idx ON reports (task_id) WHERE task_id IS NOT NULL;

-- What the user wrote on a report, for its bot.
CREATE TABLE IF NOT EXISTS report_comments (
    id         BIGSERIAL PRIMARY KEY,
    report_id  UUID NOT NULL REFERENCES reports (id) ON DELETE CASCADE,
    about      TEXT NOT NULL DEFAULT '', -- the title of a chart or table. '' = the whole report
    text       TEXT NOT NULL,
    done       BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS report_comments_idx ON report_comments (report_id, id);
