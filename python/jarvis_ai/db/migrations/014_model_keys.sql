-- A user's own AI provider keys, encrypted by the app. At most one per provider, at most one in use.
-- With none in use, Jarvis runs on the server's own key.

CREATE TABLE IF NOT EXISTS user_model_keys (
    user_id    TEXT NOT NULL,
    provider   TEXT NOT NULL,
    model      TEXT NOT NULL,
    key_enc    TEXT NOT NULL,
    key_hint   TEXT NOT NULL,
    active     BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, provider)
);
