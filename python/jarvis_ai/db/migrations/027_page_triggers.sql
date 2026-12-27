-- What a routine's trigger saw last, to compare with next time, such as a price. "now" in it is shown to the user.
ALTER TABLE skills ADD COLUMN IF NOT EXISTS trigger_state JSONB NULL;

-- What happened, when it can't be looked up again later: a page only shows how it is now. Removed once it has started the routine.
ALTER TABLE trigger_events ADD COLUMN IF NOT EXISTS event JSONB NULL;
