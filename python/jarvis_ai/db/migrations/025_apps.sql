-- Accounts in other apps, one per app and user. The access is encrypted by the app.
-- Every migration runs again at each start, so the update below is tied to the table being new.
DO $$
BEGIN
    IF to_regclass('app_connections') IS NULL THEN
        CREATE TABLE app_connections (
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
        -- Bots made before GitHub could be connected were not made for it. The user can allow it on the bot's page.
        UPDATE bots
        SET rules = '{"github_read": "never", "github_review": "never", "github_issues": "never"}'::jsonb || rules
        WHERE NOT is_main;
    END IF;
END $$;

-- Sign-ins in progress. Each row is single use and short lived.
CREATE TABLE IF NOT EXISTS app_sign_ins (
    state_hash    TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL,
    app           TEXT NOT NULL,
    code_verifier TEXT NOT NULL,
    expires_at    TIMESTAMPTZ NOT NULL
);
