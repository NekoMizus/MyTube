-- Scopes are all, category:<id>, user:<id> (admin rules) or mine:<id> (personal).
CREATE TABLE IF NOT EXISTS exclusions (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('channel', 'video')),
    target TEXT NOT NULL,
    label TEXT NOT NULL,
    visible INTEGER NOT NULL DEFAULT 1,
    UNIQUE(scope, kind, target)
);
CREATE TRIGGER IF NOT EXISTS clean_category_exclusions AFTER DELETE ON categories BEGIN
    DELETE FROM exclusions WHERE scope = 'category:' || OLD.id;
END;

-- YouTube.js and manual lists can identify channels before a video has a full listing.
CREATE TABLE IF NOT EXISTS related_channels (
    video_id TEXT NOT NULL REFERENCES videos ON DELETE CASCADE,
    position INTEGER NOT NULL,
    channel_id TEXT NOT NULL,
    PRIMARY KEY (video_id, position)
);

CREATE TABLE IF NOT EXISTS rule_policy (
    scope TEXT NOT NULL,
    rule TEXT NOT NULL,
    enabled INTEGER NOT NULL CHECK(enabled IN (0, 1)),
    minimum INTEGER NOT NULL,
    maximum INTEGER NOT NULL,
    PRIMARY KEY (scope, rule),
    CHECK (minimum <= maximum)
);
CREATE TABLE IF NOT EXISTS rule_preferences (
    user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    rule TEXT NOT NULL,
    points INTEGER NOT NULL,
    PRIMARY KEY (user_id, rule)
);
CREATE TRIGGER IF NOT EXISTS clean_category_rules AFTER DELETE ON categories BEGIN
    DELETE FROM rule_policy WHERE scope = 'category:' || OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS clean_user_rules AFTER DELETE ON users BEGIN
    DELETE FROM exclusions WHERE scope IN ('user:' || OLD.id, 'mine:' || OLD.id);
    DELETE FROM rule_policy WHERE scope = 'user:' || OLD.id;
END;

CREATE TABLE IF NOT EXISTS related_details (
    video_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    details TEXT NOT NULL,
    PRIMARY KEY (video_id, position),
    FOREIGN KEY (video_id, position) REFERENCES related_videos ON DELETE CASCADE
);

-- With no consent row the rule never collects or uses any samples.
CREATE TABLE IF NOT EXISTS signal_consent (
    user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    rule TEXT NOT NULL,
    mode TEXT NOT NULL CHECK(mode IN ('use', 'keep', 'record', 'pending')),
    revision TEXT NOT NULL DEFAULT (hex(randomblob(16))),
    PRIMARY KEY (user_id, rule)
);
CREATE TABLE IF NOT EXISTS signal_samples (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    rule TEXT NOT NULL,
    sample TEXT NOT NULL,
    video_id TEXT NOT NULL REFERENCES videos ON DELETE CASCADE,
    value INTEGER NOT NULL,
    playlist_id TEXT REFERENCES playlists ON DELETE CASCADE,
    UNIQUE (user_id, rule, sample),
    FOREIGN KEY (user_id, rule) REFERENCES signal_consent ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS recent_samples ON signal_samples(user_id, rule, id);
