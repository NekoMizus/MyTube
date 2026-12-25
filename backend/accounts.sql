CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    watch INTEGER NOT NULL,
    download INTEGER NOT NULL,
    comments INTEGER NOT NULL,
    custom_css INTEGER NOT NULL DEFAULT 1 CHECK (custom_css IN (0, 1))
);

CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    signup TEXT NOT NULL CHECK (signup IN ('open', 'approval', 'invite', 'closed')),
    default_category INTEGER NOT NULL REFERENCES categories,
    secret BLOB NOT NULL,
    custom_css INTEGER NOT NULL DEFAULT 1 CHECK (custom_css IN (0, 1))
);

-- The first row is the only administrator. It never inherits category changes.
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    category_id INTEGER REFERENCES categories,
    watch INTEGER,
    download INTEGER,
    comments INTEGER,
    custom_css INTEGER CHECK (custom_css IN (0, 1)),
    CHECK ((id = 1) = (category_id IS NULL))
);
CREATE TRIGGER IF NOT EXISTS lock_admin_update BEFORE UPDATE ON users WHEN OLD.id = 1
BEGIN
    SELECT RAISE(ABORT, 'The admin account is locked');
END;
CREATE TRIGGER IF NOT EXISTS lock_admin_delete BEFORE DELETE ON users WHEN OLD.id = 1
BEGIN
    SELECT RAISE(ABORT, 'The admin account is locked');
END;

CREATE TABLE IF NOT EXISTS account_deletions (
    user_id INTEGER PRIMARY KEY REFERENCES users ON DELETE CASCADE CHECK (user_id != 1),
    deadline TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS deletion_deadlines ON account_deletions(deadline);

CREATE TABLE IF NOT EXISTS user_styles (
    user_id INTEGER PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    css TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS search_preferences (
    user_id INTEGER PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    layout TEXT NOT NULL CHECK (layout IN ('side-by-side', 'sequential', 'tabbed'))
);

-- Only accounts that explicitly enable sync have a generation. Erasing it
-- invalidates pending writes from every device and removes all saved items.
CREATE TABLE IF NOT EXISTS account_sync (
    user_id INTEGER PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    generation TEXT NOT NULL,
    revision TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_items (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES account_sync ON DELETE CASCADE,
    kind TEXT NOT NULL,
    target TEXT NOT NULL,
    comment_id TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL,
    UNIQUE (user_id, kind, target, comment_id)
);
CREATE INDEX IF NOT EXISTS sync_order ON sync_items(user_id, sequence);
CREATE INDEX IF NOT EXISTS sync_history ON sync_items(user_id, kind, sequence);
CREATE INDEX IF NOT EXISTS sync_target ON sync_items(target, kind);
CREATE INDEX IF NOT EXISTS sync_replies ON sync_items(user_id, target, json_extract(payload, '$.parent'))
WHERE kind = 'comment';

-- Bound retry bookkeeping without retaining searches, IDs or deleted comments.
CREATE TABLE IF NOT EXISTS sync_receipts (
    user_id INTEGER NOT NULL REFERENCES account_sync ON DELETE CASCADE,
    batch TEXT NOT NULL,
    UNIQUE(user_id, batch)
);

CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_DATE
);

CREATE TABLE IF NOT EXISTS invites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    digest BLOB NOT NULL UNIQUE,
    expires TEXT NOT NULL DEFAULT (datetime('now', '+7 days'))
);

CREATE TABLE IF NOT EXISTS sessions (
    digest BLOB PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users,
    expires TEXT NOT NULL DEFAULT (datetime('now', '+30 days'))
);
CREATE INDEX IF NOT EXISTS sessions_by_user ON sessions(user_id, expires);

-- A public identifier for managing a device never doubles as its credential.
CREATE TABLE IF NOT EXISTS session_devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    digest BLOB NOT NULL UNIQUE REFERENCES sessions(digest) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('browser', 'app', 'unknown')),
    name TEXT,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO session_devices (digest, kind, created)
SELECT digest, 'unknown', NULL FROM sessions s WHERE NOT EXISTS (
    SELECT 1 FROM session_devices d WHERE d.digest = s.digest
);

CREATE TABLE IF NOT EXISTS auth_attempts (
    source BLOB NOT NULL,
    attempted TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    kind TEXT NOT NULL,
    user_id INTEGER REFERENCES users ON DELETE SET NULL,
    action TEXT NOT NULL,
    status INTEGER,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS event_filter ON events(kind, id);
CREATE INDEX IF NOT EXISTS event_actor ON events(user_id, id);

CREATE TABLE IF NOT EXISTS api_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    name TEXT NOT NULL,
    digest BLOB NOT NULL UNIQUE,
    scopes TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires TEXT
);
CREATE INDEX IF NOT EXISTS tokens_by_user ON api_tokens(user_id);
CREATE TABLE IF NOT EXISTS api_origins (
    origin TEXT PRIMARY KEY NOT NULL
);
