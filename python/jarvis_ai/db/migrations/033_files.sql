-- Files people attach. The contents are in private storage; this is the record of each one.
CREATE TABLE IF NOT EXISTS files (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         TEXT NOT NULL,
    bot_id          TEXT NULL,               -- NULL = the main bot, or not in a chat yet
    conversation_id TEXT NULL,               -- NULL = not in a chat yet
    name            TEXT NOT NULL,
    mime            TEXT NOT NULL,
    size            BIGINT NOT NULL CHECK (size > 0),
    pages           INT NOT NULL DEFAULT 1,  -- an image is one page
    source          TEXT NOT NULL DEFAULT 'upload' CHECK (source IN ('upload', 'telegram')),
    -- waiting: a place is held while it uploads. deleted: hidden, until its contents are gone from storage.
    status          TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'ready', 'deleted')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS files_user_idx ON files (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS files_unfinished_idx ON files (created_at) WHERE status <> 'ready' OR conversation_id IS NULL;
