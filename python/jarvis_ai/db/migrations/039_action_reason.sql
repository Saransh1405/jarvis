-- Why the user is asked although the bot may do this by itself. Empty when it always asks.
ALTER TABLE pending_actions ADD COLUMN IF NOT EXISTS reason TEXT NOT NULL DEFAULT '';
