-- One row per billed model call (chat turns, background completions, embeddings).
-- input_tokens is the whole prompt; cached_tokens and cache_write_tokens are subsets of it.
-- cost_usd is NULL when the model has no entry in llm/pricing.py. NULL means unknown, not free.

CREATE TABLE IF NOT EXISTS llm_usage (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            TEXT,
    conversation_id    TEXT,
    task_id            TEXT,
    step_type          TEXT NOT NULL,
    operation          TEXT NOT NULL,
    provider           TEXT NOT NULL,
    model              TEXT NOT NULL,
    input_tokens       INT NOT NULL,
    cached_tokens      INT NOT NULL DEFAULT 0,
    cache_write_tokens INT NOT NULL DEFAULT 0,
    output_tokens      INT NOT NULL,
    cost_usd           NUMERIC(14, 8),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS llm_usage_user_created_idx
    ON llm_usage (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS llm_usage_task_idx
    ON llm_usage (task_id)
    WHERE task_id IS NOT NULL;
