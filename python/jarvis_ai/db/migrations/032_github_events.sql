-- What GitHub told us and a routine may want. Kept for a week: routines look every minute, and can be tried on what is here.
CREATE TABLE IF NOT EXISTS github_events (
    key          TEXT PRIMARY KEY,     -- the same thing told twice counts once
    watch        TEXT NOT NULL,        -- pull, review, issue, ...: what a routine can start from
    installation BIGINT NOT NULL,      -- of our app on GitHub, which decides who may see it
    repo         TEXT NOT NULL,        -- owner/name
    facts        JSONB NOT NULL,       -- what a routine can choose by
    event        JSONB NOT NULL,       -- the title and the text the bot is shown
    at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS github_events_recent_idx ON github_events (watch, at);
CREATE INDEX IF NOT EXISTS app_changes_thing_idx ON app_changes (app, thing);
