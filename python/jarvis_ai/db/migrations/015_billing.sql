-- What each user has used today, for plan limits, and their paid subscriptions.

CREATE TABLE IF NOT EXISTS plan_usage (
    user_id TEXT NOT NULL,
    day     DATE NOT NULL,
    kind    TEXT NOT NULL,
    used    INT NOT NULL,
    PRIMARY KEY (user_id, day, kind)
);

-- id is Razorpay's subscription id. status is copied from Razorpay, never decided here.
CREATE TABLE IF NOT EXISTS subscriptions (
    id            TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL,
    plan          TEXT NOT NULL,
    status        TEXT NOT NULL,
    current_end   TIMESTAMPTZ,
    cancel_at_end BOOLEAN NOT NULL DEFAULT FALSE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS subscriptions_user_idx ON subscriptions (user_id, created_at DESC);
