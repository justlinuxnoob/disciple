ALTER TABLE notes
ADD COLUMN use_as_context INTEGER NOT NULL DEFAULT 0
CHECK (use_as_context IN (0, 1));

ALTER TABLE notes
ADD COLUMN always_include INTEGER NOT NULL DEFAULT 0
CHECK (
    always_include IN (0, 1)
    AND (always_include = 0 OR use_as_context = 1)
);

CREATE INDEX notes_context_idx
ON notes(use_as_context, always_include, updated_at);

