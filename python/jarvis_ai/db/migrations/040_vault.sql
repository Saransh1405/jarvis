-- Saved logins and API keys. sealed = the username and password, or the key, encrypted together (vault/seal.py).
-- It only opens in the row it was made for: changing the user, website or way of sending in the row makes it unreadable.
CREATE TABLE IF NOT EXISTS vault_items (
    id UUID PRIMARY KEY,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('login', 'key')),
    name TEXT NOT NULL,
    host TEXT NOT NULL,
    url TEXT NOT NULL,
    send TEXT NOT NULL DEFAULT '',
    field TEXT NOT NULL DEFAULT '',
    sealed TEXT NOT NULL,
    bots TEXT[] NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_used_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS vault_items_name ON vault_items (user_id, kind, LOWER(name));

-- Which logins a task used. Their passwords are hidden from everything that task's bot reads.
CREATE TABLE IF NOT EXISTS vault_uses (
    id BIGSERIAL PRIMARY KEY,
    item_id UUID NOT NULL REFERENCES vault_items (id) ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS vault_uses_task ON vault_uses (user_id, task_id);
