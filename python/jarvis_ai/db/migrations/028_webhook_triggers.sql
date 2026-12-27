-- A private address that starts a routine. Only a hash of its key is kept, so the address can't be read back.
ALTER TABLE skills ADD COLUMN IF NOT EXISTS hook_hash TEXT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS skills_hook_hash ON skills (hook_hash) WHERE hook_hash IS NOT NULL;

-- The last thing sent to it, to try the routine on.
ALTER TABLE skills ADD COLUMN IF NOT EXISTS hook_last JSONB NULL;
