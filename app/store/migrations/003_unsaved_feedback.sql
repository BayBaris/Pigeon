-- Kaydetmeyi geri almak için 'unsaved' eylemi eklenir; geri bildirim yalnız eklenir, silinmez.

CREATE TABLE feedback_new (
    id         INTEGER PRIMARY KEY,
    item_id    INTEGER NOT NULL REFERENCES items (id),
    action     TEXT NOT NULL CHECK (action IN ('opened', 'saved', 'unsaved', 'dismissed', 'not_interested')),
    created_at TEXT NOT NULL
);

INSERT INTO feedback_new SELECT * FROM feedback;
DROP TABLE feedback;
ALTER TABLE feedback_new RENAME TO feedback;

CREATE INDEX feedback_by_item ON feedback (item_id, action);
