CREATE TABLE IF NOT EXISTS download_limits (
    id INTEGER PRIMARY KEY,
    user_id INTEGER UNIQUE REFERENCES users ON DELETE CASCADE CHECK (user_id != 1),
    category_id INTEGER UNIQUE REFERENCES categories ON DELETE CASCADE,
    hourly INTEGER CHECK (hourly >= 0),
    daily INTEGER CHECK (daily >= 0),
    weekly INTEGER CHECK (weekly >= 0),
    monthly INTEGER CHECK (monthly >= 0),
    CHECK ((user_id IS NULL) != (category_id IS NULL))
);
CREATE TABLE IF NOT EXISTS queue_timing (
    lane TEXT PRIMARY KEY,
    finished REAL NOT NULL,
    failed INTEGER NOT NULL,
    retry_after REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users ON DELETE SET NULL,
    category_id INTEGER REFERENCES categories ON DELETE SET NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','running','done','failed')),
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    heartbeat TEXT,
    attempt INTEGER NOT NULL DEFAULT 0,
    result TEXT,
    status INTEGER,
    background INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS active_job ON jobs(kind, payload) WHERE state IN ('queued','running');
CREATE INDEX IF NOT EXISTS channel_requests ON jobs(payload, created) WHERE kind = 'channel';
CREATE INDEX IF NOT EXISTS jobs_by_user ON jobs(user_id, created);
CREATE INDEX IF NOT EXISTS jobs_by_category ON jobs(category_id, created);
CREATE INDEX IF NOT EXISTS job_order ON jobs(state, id);
CREATE INDEX IF NOT EXISTS queued_order ON jobs(state, background, id) WHERE state = 'queued';
CREATE TABLE IF NOT EXISTS job_followers (
    job_id INTEGER NOT NULL REFERENCES jobs ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    PRIMARY KEY (job_id, user_id)
);
