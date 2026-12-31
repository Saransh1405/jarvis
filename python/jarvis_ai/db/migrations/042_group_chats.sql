-- A group chat is a conversation with several bots. members holds their ids in bots, the main bot's too; NULL = an ordinary chat.
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS members TEXT[] NULL;
-- Which bot of a group asked. Only that bot carries on after a yes. NULL outside groups, where the chat says whose it is.
ALTER TABLE pending_actions ADD COLUMN IF NOT EXISTS bot_id TEXT NULL;

CREATE INDEX IF NOT EXISTS conversations_groups_idx ON conversations (user_id, updated_at DESC) WHERE members IS NOT NULL;
