-- The user can take over the open browser. While they do, the bot doesn't touch it.
ALTER TABLE browser_sessions ADD COLUMN IF NOT EXISTS held BOOLEAN NOT NULL DEFAULT FALSE;

-- The provider's saved browser for each user: cookies and logins, shared by that user's bots only.
CREATE TABLE IF NOT EXISTS browser_profiles (
    user_id    TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- What the bot did, for the user to read. Never holds what was typed.
CREATE TABLE IF NOT EXISTS browser_log (
    id      BIGSERIAL PRIMARY KEY,
    user_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    text    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS browser_log_user_idx ON browser_log (user_id, id DESC);
