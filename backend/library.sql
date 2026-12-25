-- One channel per canonical YouTube ID, including channels first seen in a download.
CREATE TABLE IF NOT EXISTS channels (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    handle TEXT,
    description TEXT,
    subscribers INTEGER,
    verified INTEGER,
    metadata_updated TEXT,
    videos_updated TEXT
);
CREATE INDEX IF NOT EXISTS channel_directory ON channels(name COLLATE NOCASE, id);

-- A listing can later acquire a complete watch snapshot and local media.
CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY,
    channel_id TEXT REFERENCES channels,
    list_position INTEGER,
    title TEXT,
    channel TEXT,
    uploader_id TEXT,
    channel_is_verified INTEGER,
    channel_follower_count INTEGER,
    topic TEXT,
    duration REAL,
    view_count INTEGER,
    timestamp INTEGER,
    upload_date TEXT,
    description TEXT,
    like_count INTEGER,
    fps REAL,
    height INTEGER,
    is_short INTEGER,
    language TEXT,
    has_info INTEGER NOT NULL DEFAULT 0,
    original TEXT,
    thumbnail TEXT,
    avatar TEXT
);
CREATE INDEX IF NOT EXISTS channel_uploads ON videos(channel_id, list_position);
-- A local search can stop at the end of the requested page without sorting the catalog.
CREATE INDEX IF NOT EXISTS library_order ON videos(original IS NULL, list_position IS NOT NULL, list_position, id);

-- The random link identifies the interval. Playback still requires library access.
CREATE TABLE IF NOT EXISTS clips (
    id TEXT PRIMARY KEY NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    video_id TEXT NOT NULL REFERENCES videos ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
    start_ms INTEGER NOT NULL CHECK (start_ms >= 0),
    end_ms INTEGER NOT NULL CHECK (end_ms > start_ms),
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS clips_by_user ON clips(user_id, created DESC);
CREATE INDEX IF NOT EXISTS clips_by_video ON clips(video_id);

-- Only channels with a bell need a history. Keep IDs through delistings so
-- a returning upload never counts twice. Upload dates can be approximate.
CREATE TABLE IF NOT EXISTS upload_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_id TEXT NOT NULL REFERENCES channels ON DELETE CASCADE,
    video_id TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (channel_id, video_id)
);
CREATE INDEX IF NOT EXISTS events_by_channel ON upload_events(channel_id, id);

CREATE TABLE IF NOT EXISTS channel_bells (
    user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    channel_id TEXT NOT NULL REFERENCES channels ON DELETE CASCADE,
    -- NULL until the first up-to-date listing establishes the starting point.
    since INTEGER,
    seen INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, channel_id)
);
CREATE INDEX IF NOT EXISTS bells_by_channel ON channel_bells(channel_id);
CREATE TRIGGER IF NOT EXISTS clean_bell_uploads AFTER DELETE ON channel_bells
WHEN NOT EXISTS (SELECT 1 FROM channel_bells WHERE channel_id = OLD.channel_id)
BEGIN
    DELETE FROM upload_events WHERE channel_id = OLD.channel_id;
END;

-- Keep image bytes out of the card queries. Channel and video IDs are disjoint.
CREATE TABLE IF NOT EXISTS thumbnails (
    id TEXT PRIMARY KEY,
    mime TEXT NOT NULL,
    image BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS video_files (
    video_id TEXT NOT NULL REFERENCES videos ON DELETE CASCADE,
    filename TEXT NOT NULL,
    PRIMARY KEY (video_id, filename)
);

CREATE TABLE IF NOT EXISTS chapters (
    video_id TEXT NOT NULL REFERENCES videos ON DELETE CASCADE,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    start_time REAL NOT NULL,
    end_time REAL,
    PRIMARY KEY (video_id, position)
);

CREATE TABLE IF NOT EXISTS comments (
    video_id TEXT NOT NULL REFERENCES videos ON DELETE CASCADE,
    position INTEGER NOT NULL,
    id TEXT NOT NULL,
    parent TEXT,
    author TEXT,
    text TEXT,
    like_count INTEGER,
    timestamp INTEGER,
    _time_text TEXT,
    author_is_uploader INTEGER,
    is_favorited INTEGER,
    is_pinned INTEGER,
    author_is_verified INTEGER,
    avatar TEXT,
    playback_time REAL,
    PRIMARY KEY (video_id, position)
);

-- Chat replays are read in playback order, independently of the discussion.
CREATE TABLE IF NOT EXISTS chat_replay (
    video_id TEXT NOT NULL REFERENCES videos ON DELETE CASCADE,
    playback_time REAL NOT NULL,
    position INTEGER NOT NULL,
    text TEXT NOT NULL,
    PRIMARY KEY (video_id, playback_time, position)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS related_videos (
    video_id TEXT NOT NULL REFERENCES videos ON DELETE CASCADE,
    position INTEGER NOT NULL,
    id TEXT NOT NULL,
    title TEXT,
    channel TEXT,
    uploader_id TEXT,
    channel_is_verified INTEGER,
    topic TEXT,
    duration REAL,
    view_count INTEGER,
    timestamp INTEGER,
    upload_date TEXT,
    PRIMARY KEY (video_id, position)
);
CREATE INDEX IF NOT EXISTS related_by_id ON related_videos(id);

CREATE VIEW IF NOT EXISTS related_cards AS
SELECT r.*, f.filename AS thumbnail, rc.channel_id, rd.details
FROM related_videos r JOIN videos v ON v.id = r.video_id
LEFT JOIN related_details rd USING (video_id, position)
LEFT JOIN related_channels rc USING (video_id, position)
LEFT JOIN video_files f ON f.video_id = r.video_id AND f.filename = 'related-' || r.id || '.jpg'
WHERE v.original IS NOT NULL OR v.has_info;

CREATE TABLE IF NOT EXISTS imports (
    video_id TEXT PRIMARY KEY REFERENCES videos ON DELETE CASCADE,
    folder INTEGER,
    info INTEGER,
    comments INTEGER,
    chapters INTEGER,
    related INTEGER,
    live_chat INTEGER
);
-- A missing folder keeps its sidecar timestamps for the next scan.
CREATE VIEW IF NOT EXISTS active_imports AS
SELECT video_id FROM imports WHERE folder IS NOT NULL;

CREATE VIEW IF NOT EXISTS video_cards AS
SELECT v.id, v.title, v.topic, v.duration, v.view_count, v.timestamp, v.upload_date,
       v.channel_id, v.original, v.thumbnail, v.avatar, v.list_position, v.has_info,
       coalesce(c.name, v.channel) AS channel,
       coalesce(c.handle, v.uploader_id) AS uploader_id,
       coalesce(c.verified, v.channel_is_verified) AS channel_is_verified,
       coalesce(c.subscribers, v.channel_follower_count) AS channel_follower_count,
       EXISTS (SELECT 1 FROM thumbnails WHERE id = v.channel_id) AS cached_avatar,
       EXISTS (SELECT 1 FROM thumbnails WHERE id = v.id) AS cached_thumbnail
FROM videos v LEFT JOIN channels c ON c.id = v.channel_id;

-- The built-in library and staging directories come from the app configuration.
CREATE TABLE IF NOT EXISTS storage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label TEXT NOT NULL COLLATE NOCASE UNIQUE,
    path TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS storage_rules (
    purpose TEXT PRIMARY KEY,
    storage_id INTEGER NOT NULL REFERENCES storage
);
CREATE TABLE IF NOT EXISTS video_locations (
    video_id TEXT PRIMARY KEY REFERENCES videos ON DELETE CASCADE,
    storage_id INTEGER NOT NULL REFERENCES storage
);
CREATE INDEX IF NOT EXISTS location_lookup ON video_locations(storage_id);

-- A suggestion can be assigned before it has a catalog row. NULL pins the built-in library.
CREATE TABLE IF NOT EXISTS pending_storage (
    video_id TEXT PRIMARY KEY NOT NULL,
    storage_id INTEGER REFERENCES storage
);
CREATE INDEX IF NOT EXISTS pending_location ON pending_storage(storage_id);
CREATE VIEW IF NOT EXISTS video_storage AS
SELECT video_id, storage_id FROM video_locations
UNION ALL SELECT video_id, coalesce(storage_id, 0) FROM pending_storage;

CREATE TABLE IF NOT EXISTS video_details (
    video_id TEXT PRIMARY KEY REFERENCES videos ON DELETE CASCADE,
    tags TEXT NOT NULL DEFAULT '[]',
    comment_count INTEGER
);
CREATE TABLE IF NOT EXISTS metadata_history (
    id INTEGER PRIMARY KEY,
    video_id TEXT NOT NULL REFERENCES videos ON DELETE CASCADE,
    recorded TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    snapshot TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS history_for_video ON metadata_history(video_id, id);

CREATE TABLE IF NOT EXISTS download_preferences (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    provider TEXT NOT NULL CHECK (provider IN ('yt-dlp', 'youtube-js'))
);
INSERT OR IGNORE INTO download_preferences VALUES (1, 'yt-dlp');

CREATE TABLE IF NOT EXISTS downloader_options (
    config TEXT NOT NULL,
    name TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (config, name)
);

CREATE TABLE IF NOT EXISTS playlists (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL CHECK (source IN ('yt','nv','local')),
    owner_id INTEGER REFERENCES users,
    title TEXT NOT NULL,
    description TEXT,
    creator TEXT,
    creator_id TEXT,
    view_count INTEGER,
    metadata_updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    videos_updated TEXT,
    revision INTEGER NOT NULL DEFAULT 0,
    CHECK ((source = 'local') = (owner_id IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS playlist_directory ON playlists(metadata_updated DESC, id);
-- Separate entry IDs preserve repeated videos and preferred orders across refreshes.
CREATE TABLE IF NOT EXISTS playlist_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id TEXT NOT NULL REFERENCES playlists ON DELETE CASCADE,
    video_id TEXT NOT NULL REFERENCES videos,
    position INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS playlist_sequence ON playlist_items(playlist_id, position);
CREATE INDEX IF NOT EXISTS video_playlists ON playlist_items(video_id, playlist_id);

CREATE TABLE IF NOT EXISTS playlist_orders (
    playlist_id TEXT NOT NULL REFERENCES playlists ON DELETE CASCADE,
    -- Zero is the shared default. Real account IDs start at one.
    viewer INTEGER NOT NULL CHECK (viewer >= 0),
    mode TEXT NOT NULL CHECK (mode IN ('source', 'latest', 'oldest', 'popular', 'custom')),
    sequence TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (playlist_id, viewer)
);
CREATE TRIGGER IF NOT EXISTS clean_user_playlists BEFORE DELETE ON users BEGIN
    DELETE FROM playlist_orders WHERE viewer = OLD.id;
    DELETE FROM playlists WHERE owner_id = OLD.id;
END;

-- Keep batch-only listings out of full library scans.
CREATE TABLE IF NOT EXISTS seed_channels (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    subscribers INTEGER
);
CREATE TABLE IF NOT EXISTS seed_videos (
    sequence INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    channel_id TEXT NOT NULL,
    title TEXT NOT NULL,
    topic TEXT,
    duration REAL,
    timestamp INTEGER,
    view_count INTEGER,
    like_count INTEGER,
    tags TEXT NOT NULL,
    description TEXT
);
CREATE INDEX IF NOT EXISTS seed_by_channel ON seed_videos(channel_id);

-- One report per unordered pair. Dismissals stay closed even when reported in reverse.
CREATE TABLE IF NOT EXISTS duplicate_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    first_id TEXT NOT NULL REFERENCES videos ON DELETE CASCADE,
    second_id TEXT NOT NULL REFERENCES videos ON DELETE CASCADE,
    reporter INTEGER REFERENCES users ON DELETE SET NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    dismissed INTEGER NOT NULL DEFAULT 0 CHECK (dismissed IN (0, 1)),
    CHECK (first_id < second_id),
    UNIQUE (first_id, second_id)
);
CREATE INDEX IF NOT EXISTS duplicate_by_second ON duplicate_reports(second_id);

-- A merge removes a page, keeping the underlying source and its metadata intact.
-- All old URLs point directly to the current page, including after another merge.
CREATE TABLE IF NOT EXISTS video_merges (
    source_id TEXT PRIMARY KEY NOT NULL REFERENCES videos,
    kept_id TEXT NOT NULL REFERENCES videos,
    CHECK (source_id != kept_id)
);
CREATE INDEX IF NOT EXISTS merged_sources ON video_merges(kept_id);

CREATE VIEW IF NOT EXISTS library_pages AS
SELECT * FROM video_cards WHERE id NOT IN (SELECT source_id FROM video_merges);

CREATE VIEW IF NOT EXISTS library_related AS
SELECT * FROM related_cards
WHERE id NOT IN (SELECT source_id FROM video_merges)
  AND video_id NOT IN (SELECT source_id FROM video_merges);

CREATE TABLE IF NOT EXISTS channel_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    first_id TEXT NOT NULL REFERENCES channels ON DELETE CASCADE,
    second_id TEXT NOT NULL REFERENCES channels ON DELETE CASCADE,
    reporter INTEGER REFERENCES users ON DELETE SET NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    dismissed INTEGER NOT NULL DEFAULT 0 CHECK (dismissed IN (0, 1)),
    CHECK (first_id < second_id),
    UNIQUE (first_id, second_id)
);
CREATE INDEX IF NOT EXISTS channel_report_by_second ON channel_reports(second_id);

-- Uploads and refresh jobs still belong to the original provider channel.
CREATE TABLE IF NOT EXISTS channel_merges (
    source_id TEXT PRIMARY KEY NOT NULL REFERENCES channels,
    kept_id TEXT NOT NULL REFERENCES channels,
    mode TEXT NOT NULL CHECK (mode IN ('combined', 'tabs')),
    CHECK (source_id != kept_id)
);
CREATE INDEX IF NOT EXISTS merged_channels ON channel_merges(kept_id);

CREATE VIEW IF NOT EXISTS channel_sources AS
SELECT c.*, coalesce(m.kept_id, c.id) AS page_id, m.mode
FROM channels c LEFT JOIN channel_merges m ON m.source_id = c.id;

-- Only exact, unambiguous handles can stand in for a merged channel ID.
CREATE INDEX IF NOT EXISTS channel_handle ON channels(handle);
CREATE VIEW IF NOT EXISTS subscription_redirects AS
SELECT source_id AS target, kept_id FROM channel_merges
UNION ALL
SELECT s.handle, s.page_id FROM channel_sources s
WHERE s.handle IS NOT NULL AND s.handle != ''
  AND EXISTS (SELECT 1 FROM channel_merges WHERE kept_id = s.page_id)
  AND NOT EXISTS (SELECT 1 FROM channels c WHERE c.handle = s.handle AND c.id != s.id)
  AND NOT EXISTS (SELECT 1 FROM channels c WHERE c.id = s.handle);

CREATE VIEW IF NOT EXISTS local_channel_pages AS
SELECT DISTINCT s.page_id FROM channel_sources s
WHERE EXISTS (SELECT 1 FROM videos WHERE channel_id = s.id AND original IS NOT NULL);

-- A channel can feature another creator's playlist without importing its videos.
CREATE TABLE IF NOT EXISTS channel_playlists (
    channel_id TEXT NOT NULL REFERENCES channels ON DELETE CASCADE,
    playlist_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    creator TEXT,
    video_count INTEGER,
    PRIMARY KEY (channel_id, playlist_id)
);
CREATE INDEX IF NOT EXISTS featured_playlist ON channel_playlists(playlist_id);
