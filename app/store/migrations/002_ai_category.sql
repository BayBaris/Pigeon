-- SQLite CHECK kısıtını yerinde değiştiremediği için tablo yeniden kurulur.

CREATE TABLE classifications_new (
    id                 INTEGER PRIMARY KEY,
    item_id            INTEGER NOT NULL REFERENCES items (id),
    classifier_name    TEXT NOT NULL,
    classifier_version TEXT NOT NULL,
    category           TEXT NOT NULL CHECK (category IN ('game', 'engineering', 'ai', 'irrelevant')),
    topics             TEXT NOT NULL,
    relevance          REAL NOT NULL CHECK (relevance BETWEEN 0.0 AND 1.0),
    reasons            TEXT NOT NULL,
    summary            TEXT,
    created_at         TEXT NOT NULL,
    UNIQUE (item_id, classifier_name, classifier_version)
);

INSERT INTO classifications_new SELECT * FROM classifications;
DROP TABLE classifications;
ALTER TABLE classifications_new RENAME TO classifications;
