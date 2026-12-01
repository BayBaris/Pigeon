-- Zamanlar ISO 8601 UTC metin olarak saklanır; aynı biçimde oldukları için metin karşılaştırması sıralamayı korur.

CREATE TABLE source_state (
    source_id            TEXT PRIMARY KEY,
    etag                 TEXT,
    last_modified        TEXT,
    last_fetched_at      TEXT,
    last_status          TEXT CHECK (last_status IN ('ok', 'not_modified', 'error')),
    last_error           TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE items (
    id            INTEGER PRIMARY KEY,
    source_id     TEXT NOT NULL,
    canonical_url TEXT NOT NULL UNIQUE,
    title         TEXT NOT NULL,
    excerpt       TEXT,
    published_at  TEXT,
    fetched_at    TEXT NOT NULL,
    cluster_id    INTEGER
);

CREATE INDEX items_by_age ON items (COALESCE(published_at, fetched_at));

-- Sınıflandırmalar üzerine yazılmaz: aynı haber her sınıflandırıcı sürümü için ayrı satır alır.
CREATE TABLE classifications (
    id                 INTEGER PRIMARY KEY,
    item_id            INTEGER NOT NULL REFERENCES items (id),
    classifier_name    TEXT NOT NULL,
    classifier_version TEXT NOT NULL,
    category           TEXT NOT NULL CHECK (category IN ('game', 'engineering', 'irrelevant')),
    topics             TEXT NOT NULL,
    relevance          REAL NOT NULL CHECK (relevance BETWEEN 0.0 AND 1.0),
    reasons            TEXT NOT NULL,
    summary            TEXT,
    created_at         TEXT NOT NULL,
    UNIQUE (item_id, classifier_name, classifier_version)
);

CREATE TABLE feedback (
    id         INTEGER PRIMARY KEY,
    item_id    INTEGER NOT NULL REFERENCES items (id),
    action     TEXT NOT NULL CHECK (action IN ('opened', 'saved', 'dismissed', 'not_interested')),
    created_at TEXT NOT NULL
);

CREATE TABLE runs (
    id       INTEGER PRIMARY KEY,
    date     TEXT NOT NULL,
    trigger  TEXT NOT NULL CHECK (trigger IN ('auto', 'manual')),
    shown_at TEXT NOT NULL,
    item_ids TEXT NOT NULL
);

CREATE INDEX runs_by_date ON runs (date, trigger);
