-- Accounts in other apps, one per app and user. The access is encrypted by the app.
CREATE TABLE IF NOT EXISTS app_connections (
    user_id      TEXT NOT NULL,
    app          TEXT NOT NULL,
    account      TEXT NOT NULL,
    tokens_enc   TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'active',
    connected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, app),
    CONSTRAINT app_connections_status_check CHECK (status IN ('active', 'expired'))
);

-- Sign-ins in progress. Each row is single use and short lived.
CREATE TABLE IF NOT EXISTS app_sign_ins (
    state_hash    TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL,
    app           TEXT NOT NULL,
    code_verifier TEXT NOT NULL,
    expires_at    TIMESTAMPTZ NOT NULL
);

-- Jarvis's own registration with apps that let it register itself. The secret, if there is one, is encrypted.
CREATE TABLE IF NOT EXISTS app_registrations (
    app          TEXT NOT NULL,
    redirect_uri TEXT NOT NULL,
    client_id    TEXT NOT NULL,
    secret_enc   TEXT NOT NULL DEFAULT '',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (app, redirect_uri)
);
