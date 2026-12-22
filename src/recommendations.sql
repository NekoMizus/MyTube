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
