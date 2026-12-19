-- Background tasks: a request is planned into steps once (big model), then each step runs
-- with the small model, a tool alone, or waits for the user's approval.

CREATE TABLE IF NOT EXISTS tasks (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     TEXT NOT NULL,
    bot_id      TEXT NULL,
    title       TEXT NOT NULL,
    request     TEXT NOT NULL,
    source      TEXT NOT NULL DEFAULT 'user',
    status      TEXT NOT NULL DEFAULT 'queued',
    result      TEXT NULL,
    error       TEXT NULL,
    sources     JSONB NOT NULL DEFAULT '[]',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at  TIMESTAMPTZ NULL,
    finished_at TIMESTAMPTZ NULL,
    CONSTRAINT tasks_status_check
        CHECK (status IN ('queued', 'running', 'waiting', 'done', 'failed', 'cancelled'))
);

CREATE INDEX IF NOT EXISTS tasks_user_created_idx ON tasks (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS tasks_user_status_idx ON tasks (user_id, status);

CREATE TABLE IF NOT EXISTS task_steps (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id       UUID NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
    idx           INT NOT NULL,
    name          TEXT NOT NULL,
    model_tier    TEXT NOT NULL,
    tool          TEXT NULL,
    arguments     JSONB NULL,
    status        TEXT NOT NULL DEFAULT 'pending',
    output        TEXT NULL,
    calls         INT NOT NULL DEFAULT 0,
    input_tokens  INT NOT NULL DEFAULT 0,
    output_tokens INT NOT NULL DEFAULT 0,
    cost_usd      NUMERIC(14, 8) NULL,
    action_id     TEXT NULL,
    ask           JSONB NULL,
    started_at    TIMESTAMPTZ NULL,
    finished_at   TIMESTAMPTZ NULL,
    CONSTRAINT task_steps_tier_check CHECK (model_tier IN ('big', 'small', 'none')),
    CONSTRAINT task_steps_status_check
        CHECK (status IN ('pending', 'running', 'waiting', 'done', 'failed', 'skipped')),
    CONSTRAINT task_steps_task_idx_unique UNIQUE (task_id, idx)
);

CREATE INDEX IF NOT EXISTS task_steps_action_idx ON task_steps (action_id) WHERE action_id IS NOT NULL;

-- An approval can belong to a task step instead of a chat.
ALTER TABLE pending_actions ADD COLUMN IF NOT EXISTS task_id TEXT NULL;
