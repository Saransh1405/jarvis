-- Apps a user added by address. Their OAuth access is in app_connections, under the same id. The key, if they use one, is encrypted.
CREATE TABLE IF NOT EXISTS own_apps (
    id         TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL,
    name       TEXT NOT NULL,
    url        TEXT NOT NULL,
    sign_in    TEXT NOT NULL,
    oauth      TEXT NOT NULL DEFAULT '{}',
    key_enc    TEXT NOT NULL DEFAULT '',
    tools      TEXT NOT NULL DEFAULT '[]',
    bots       TEXT NOT NULL DEFAULT '[]',
    fetched_at DOUBLE PRECISION NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT own_apps_sign_in_check CHECK (sign_in IN ('oauth', 'key', 'none'))
);
CREATE INDEX IF NOT EXISTS own_apps_user_idx ON own_apps (user_id);
