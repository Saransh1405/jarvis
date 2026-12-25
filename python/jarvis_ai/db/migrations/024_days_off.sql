-- Days a routine does not run, each "YYYY-MM-DD" with an optional name after it.
ALTER TABLE skills ADD COLUMN IF NOT EXISTS skip TEXT[] NOT NULL DEFAULT '{}';
