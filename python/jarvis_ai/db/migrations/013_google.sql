-- One Google account per user. Only the refresh token is stored, encrypted by the app.

CREATE TABLE IF NOT EXISTS google_connections (
    user_id           TEXT PRIMARY KEY,
    google_sub        TEXT NOT NULL,
    email             TEXT NOT NULL,
    scopes            TEXT[] NOT NULL DEFAULT '{}',
    refresh_token_enc TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'active',
    connected_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT google_connections_status_check CHECK (status IN ('active', 'expired'))
);

-- Sign-ins in progress. Each row is single use and short lived.
CREATE TABLE IF NOT EXISTS google_oauth_states (
    state_hash    TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL,
    service       TEXT NOT NULL,
    code_verifier TEXT NOT NULL,
    expires_at    TIMESTAMPTZ NOT NULL
);
