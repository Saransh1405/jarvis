-- Google files a bot may work with: the ones the user picked, and the ones a bot made. Kept apart from the Gmail and
-- Calendar connection, because this one is a separate Google app that only ever asks for the picked files.

CREATE TABLE IF NOT EXISTS google_file_connections (
    user_id           TEXT PRIMARY KEY,
    google_sub        TEXT NOT NULL,
    email             TEXT NOT NULL,
    scopes            TEXT[] NOT NULL DEFAULT '{}',
    refresh_token_enc TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'active',
    connected_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT google_file_connections_status_check CHECK (status IN ('active', 'expired'))
);

CREATE TABLE IF NOT EXISTS google_files (
    user_id   TEXT NOT NULL,
    file_id   TEXT NOT NULL,
    name      TEXT NOT NULL,
    mime      TEXT NOT NULL,
    url       TEXT NOT NULL DEFAULT '',
    bots      TEXT[] NOT NULL DEFAULT '{}',
    picked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, file_id)
);
