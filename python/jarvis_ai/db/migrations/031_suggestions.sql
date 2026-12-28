-- What Jarvis offers to do. Nothing happens until the user says yes.
CREATE TABLE IF NOT EXISTS suggestions (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    TEXT NOT NULL,
    bot_id     TEXT NULL,               -- NULL = the main bot
    topic      TEXT NOT NULL,           -- email, calendar, tasks or routine: what "less of this" is about
    key        TEXT NOT NULL,           -- what it is about, so the same thing is offered once
    title      TEXT NOT NULL,
    text       TEXT NOT NULL,           -- why it is offered
    request    TEXT NOT NULL,           -- the task or routine a yes starts, shown to the user
    about      TEXT NOT NULL DEFAULT '',-- for the task: the thing itself, other people's words marked as such
    days       JSONB NULL,              -- a routine's schedule
    at_time    TEXT NULL,
    status     TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'accepted', 'dismissed', 'less')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at TIMESTAMPTZ NULL,
    UNIQUE (user_id, key)
);
