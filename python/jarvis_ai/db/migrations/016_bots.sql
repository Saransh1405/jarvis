-- Bots. The main bot is Jarvis: its chats, memories, tasks and usage have bot_id NULL,
-- so everything from before bots existed belongs to it.

CREATE TABLE IF NOT EXISTS bots (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         TEXT NOT NULL,
    name            TEXT NOT NULL,
    job             TEXT NOT NULL DEFAULT '',
    color           TEXT NOT NULL,
    is_main         BOOLEAN NOT NULL DEFAULT FALSE,
    paused          BOOLEAN NOT NULL DEFAULT FALSE,
    daily_limit_inr INT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS bots_user_idx ON bots (user_id, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS bots_one_main_idx ON bots (user_id) WHERE is_main;

ALTER TABLE conversations ADD COLUMN IF NOT EXISTS bot_id TEXT;
ALTER TABLE memories ADD COLUMN IF NOT EXISTS bot_id TEXT;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS bot_id TEXT;
