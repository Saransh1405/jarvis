-- What Jarvis itself just made or changed in a connected app, so that never starts a routine. Kept for two days.
CREATE TABLE IF NOT EXISTS app_changes (
    user_id    TEXT NOT NULL,
    app        TEXT NOT NULL,
    thing      TEXT NOT NULL, -- its id in the app, without dashes
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS app_changes_recent_idx ON app_changes (user_id, app, changed_at);
