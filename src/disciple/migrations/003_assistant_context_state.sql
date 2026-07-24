ALTER TABLE notes
ADD COLUMN is_context INTEGER NOT NULL DEFAULT 0
CHECK (is_context IN (0, 1));

UPDATE notes
SET is_context = 1
WHERE use_as_context = 1;

CREATE INDEX notes_context_browser_idx
ON notes(is_context, updated_at);
