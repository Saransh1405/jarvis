-- Open-ended tasks: what finished means, the bot's notes, and why it stopped.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS goal JSONB NULL;
-- The most one open-ended run may cost, in rupees.
ALTER TABLE bots ADD COLUMN IF NOT EXISTS run_limit_inr INT NOT NULL DEFAULT 10;
