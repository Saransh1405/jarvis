-- What Word, Excel, PowerPoint and CSV files say, in small parts, so a long one can be searched. n = 0 says what is in it.
CREATE TABLE IF NOT EXISTS file_parts (
    file_id   UUID NOT NULL REFERENCES files (id) ON DELETE CASCADE,
    n         INT NOT NULL,
    heading   TEXT NOT NULL,
    words     TEXT NOT NULL,
    waiting   BOOLEAN NOT NULL DEFAULT FALSE,  -- for the worker to make its embedding; only parts of long files need one
    embedding vector(1536),
    PRIMARY KEY (file_id, n)
);

CREATE INDEX IF NOT EXISTS file_parts_waiting_idx ON file_parts (file_id) WHERE waiting;
