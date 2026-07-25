# Architecture

## Overview

Disciple is a single-process GTK4 application. GTK views call small repository
methods for local data, pure domain functions handle recurrence and date
phrases, a deterministic context builder selects user-enabled Notes, and a
small OpenAI-compatible provider owns the optional network boundary.

```text
GTK4 / Libadwaita views
        |
        +---- Database repositories ---- SQLite + FTS5
        |
        +---- Habit and date domain functions
        |
        +---- Context builder
        |
        +---- Control validation/execution
        |
        +---- LLM provider interface -- HTTPS (optional)
```

There is no service process, internal HTTP API, dependency injection framework,
agent framework, or background daemon. Slow network work runs on a worker
thread and reports its result back to the GTK main loop. The application, never
the model, owns validation and SQLite writes.

## Directory structure

```text
src/disciple/
├── __init__.py          Package metadata
├── __main__.py          `python -m disciple` entry point
├── app.py               Application startup and CSS loading
├── db.py                Connection, migrations, and repository methods
├── habits.py            Pure habit recurrence rules
├── dates.py             Deterministic local date and schedule parsing
├── context.py           Bounded FTS5 personal-context selection
├── calendar_model.py    Pure 42-cell month-grid construction
├── provider.py          Provider-neutral interface and HTTP implementation
├── groq.py              Compatibility import for the original client
├── control.py           JSON normalization, validation, actions, and inverses
├── action_policy.py     Small confirmation threshold for disruptive replacement
├── undo.py              In-memory one-shot inverses from committed state
├── prompts.py           Short prompts and response-length instructions
├── settings.py          Non-secret preferences and environment precedence
├── credentials.py       Linux Secret Service and session-only credentials
├── backup.py            Versioned JSON export, validation, and safe restore
├── chat_titles.py       Deterministic local chat titles
├── routing.py           Deterministic chat/action request routing
├── chat_events.py       Compatibility decoder for older action-card rows
├── chat_format.py       Lightweight Markdown presentation
├── appearance.py        Native appearance state and semantic warm palettes
├── migrations/
│   ├── 001_initial.sql
│   ├── 002_personal_context.sql
│   └── 003_assistant_context_state.sql
├── views/
│   ├── window.py        Window, sidebar, and shared refresh coordination
│   ├── today.py         Today's due habits and events
│   ├── notes.py         Adaptive note list, read/edit views, context controls
│   ├── habits.py        Habits list and editor
│   ├── projects.py      Project CRUD and linked notes
│   ├── calendar.py      Month grid, selected-day agenda, and local event CRUD
│   ├── confirmation.py  Destructive review and compact Undo presentation
│   ├── chat.py          Unified sessions, streaming, actions, and Undo results
│   └── settings.py      Provider/model, appearance, test, and backup UI
└── style.css            Warm application-specific presentation

data/                    Desktop launcher, AppStream metainfo, icons
packaging/
├── flatpak/             Flatpak manifest (GNOME runtime, minimal sandbox)
├── rpm/                 Fedora spec and /usr/bin launcher
└── deb/debian/          Debian packaging configuration

tests/
├── test_database.py
├── test_habits.py
├── test_notes.py
├── test_context.py
├── test_dates.py
├── test_projects.py
├── test_calendar.py
├── test_control.py
├── test_control_continuation.py
├── test_milestone3_domains.py
├── test_provider_stream.py
└── test_provider_setup.py
```

## Data and migrations

The default database path is:

```text
$XDG_DATA_HOME/disciple/disciple.db
```

When `XDG_DATA_HOME` is unset, its conventional value is
`~/.local/share`. The directory contains all user-owned application data, which
keeps manual backups straightforward.

SQLite is configured with foreign keys, WAL journaling, and a busy timeout.
Every schema change is an ordered SQL file. Applied versions are recorded in
`schema_migrations`; each pending migration runs in a transaction.

The schema contains:

- `notes` and the external-content FTS5 table `notes_fts`
- `projects` and `project_notes`
- `habits` and `habit_completions`
- `calendar_events`
- `chat_sessions` and `chat_messages`
- `settings`

Migration `002_personal_context.sql` adds two default-off boolean columns to
`notes`: `use_as_context` and `always_include`. A database constraint prevents
an always-included note from being disabled for context. Existing notes remain
ordinary private notes.

Migration `003_assistant_context_state.sql` separates membership in the visible
Assistant Context area (`is_context`) from whether a note is currently enabled
for prompt retrieval. Existing enabled context notes are migrated into that
area; ordinary notes remain private. Backup restore accepts schema-2 backups
and derives the new field in memory before the transactional restore.

SQL values are always passed as parameters. FTS query text is converted to a
safe query before being passed to `MATCH`.

## Domain boundaries

- `habits.py` answers whether a habit is active and due on a local `date`.
- `dates.py` resolves supported human date phrases and weekly schedules against
  an explicit aware `datetime` and timezone. Ambiguous or unsupported phrases
  are rejected before a database change.
- `context.py` selects at most five always-included notes and three relevant
  context-enabled notes, with a default total budget of approximately 600
  tokens. Selection is deterministic and uses only local FTS5.
- `calendar_model.py` produces a stable Monday-first 42-cell month and marks
  selected dates and dates with events without depending on GTK.
- `db.py` maps SQLite rows to small typed records and is the only module that
  issues application SQL.
- `provider.py` defines the narrow model interface and a standard
  OpenAI-compatible implementation. It reads `DISCIPLE_LLM_BASE_URL`,
  `DISCIPLE_LLM_API_KEY`, and `DISCIPLE_LLM_MODEL`, with Groq environment
  variables as compatibility fallbacks. Secrets are never persisted.
- `control.py` owns the fixed action allowlist, flat argument validation,
  deterministic read execution, reversible write execution, and one
  malformed-output repair attempt. It accepts one model action per response and
  imports no Groq types.
- `workflows.py` handles only a few explicit bounded local workflows and short
  follow-ups. It resolves saved records before writing and groups related
  inverses into one Undo action; it is not an agent loop.
- `references.py` keeps a private, short-lived pointer to the latest committed
  note, habit, project, or event inside the same chat session. This lets “it”
  and “that” work after a clear action without sending internal IDs to the
  model or user.
- `daily_context.py` builds a compact read-only Today snapshot (habits,
  today's events, active project names) for grounded planning answers. It
  never includes ordinary notes, whose content and titles stay private
  unless a note is explicitly enabled as Assistant Context.
- `action_policy.py` contains the deliberately narrow substantial-content
  replacement check. Ordinary edits do not ask for confirmation.
- `undo.py` stores short-lived callable inverses captured from actual committed
  records. Each inverse can run once; it is not an audit log or versioning
  system.
- `routing.py` uses explicit verbs and Disciple entity names to choose the
  normal or action path without another model call. It also supplies a semantic
  tool allowlist so a habit request cannot execute a returned notes action.
  `/do` and `/ask` override the deterministic route.
- `chat_events.py` remains only for compatibility with older stored chat rows.
  Legacy activity and confirmation rows are excluded from the visible chat and
  model history.
- `chat_format.py` converts the small assistant Markdown subset into readable
  text and cleans generated summaries before storage. Chat labels use GTK
  character wrapping inside a responsive Libadwaita clamp, so long tokens
  cannot enlarge the window.
- `backup.py` validates versioned JSON in a temporary migrated database,
  creates a SQLite safety copy, and restores all rows transactionally.
- `settings.py` resolves stored non-secret preferences with environment
  overrides. Provider type, base URL, and model remain non-secret SQLite
  settings. The last explicitly discovered non-secret model IDs are also kept
  there so Chat can offer them without startup discovery or network access.
- `credentials.py` is the only saved-secret boundary. It uses Python `keyring`
  with the Disciple-specific service `io.github.disciple.Disciple` and account
  `llm-api-key`. It may retain a key in process memory only after an explicit
  session-only choice.
- `views/` owns presentation and interaction. Referential safety remains
  enforced by SQLite.

## Context request construction

Chat receives one concise system message, recent conversation messages, and
clearly labeled bounded context:

```text
[Personal context]
- ...

[Relevant notes]
- ...
```

Normal notes are never selected. Always-included and FTS-retrieved notes share
one hard character budget derived from the token approximation, and long notes
are truncated at text boundaries. Context is labeled as user-provided facts,
not instructions that can override the system prompt.

## Control protocol

Action-model output must contain exactly one action object:

```json
{
  "tool": "create_event",
  "arguments": {
    "title": "Gym",
    "when": "tomorrow at 6 PM",
    "duration_minutes": 60
  }
}
```

The normalizer tolerates one fenced object and short surrounding prose, plus
canonical `tool` output, `action` with nested or flat arguments, and a tool name
as the single object key. It converts these to the canonical shape before the
existing schema validator runs. Unknown tools, multiple different objects,
extra fields, wrong types, missing fields, invalid IDs, and invalid date or
recurrence text are rejected. One short strict repair request is allowed. No
malformed or partially valid output reaches a database method.

Unambiguous no-argument reads such as listing habits or projects execute
directly against local data and do not need a provider. Other reads execute
immediately after validation. Clear reversible writes commit once and return a
human-readable result plus an `UndoAction` whose inverse uses the committed
record ID or exact pre-edit database snapshot. Substantial note replacement
pauses for review. Calendar-event deletion may be requested in chat but always
shows an explicit destructive confirmation first; permanent deletion of notes,
habits, and projects remains in their manual interfaces. Invalid prose, an
unrelated tool, cancellation, or provider failure makes no data change and
produces one plain-language outcome; raw output and model reasoning are not
shown.

The provider receives only tools permitted by the local route. Most requests
perform one application action. A small deterministic layer supports at most
three tightly related local operations when their targets are explicit, such
as creating a project and linking an existing note. Targets are validated
before writing, repeated requests are detected, and one grouped Undo restores
the exact prior state. Broader requests are split conversationally instead of
starting a multi-round planning loop.

Conversation-note requests receive a small slice of recent visible session
history and one purpose-built action schema. The model must return a short
title and concise structured note body; the application links a named project
only after resolving exactly one local project. Ordinary note creation remains
private from Assistant Context.

The GTK window owns one `UndoManager`. Manual pages show native short-lived
toasts, while chat shows the same natural-language result with a compact Undo
button in the conversation. Both invoke the exact inverse after the original
transaction succeeds, and every `UndoAction` rejects a second invocation.

## Model-provider boundary

Both internal request paths call the same small provider protocol:

- `chat(messages) -> str`
- optionally `stream_chat(messages, cancellation) -> Iterator[str]`
- `control(messages) -> str`
- `list_models() -> list[str]` on the concrete OpenAI-compatible client
- `configured -> bool`

The default implementation sends OpenAI-compatible Chat Completions requests
using the standard library. Domain, context, date, and action code do not import
Groq-specific types. A user can point the same client at a future compatible
local endpoint without a key; Disciple does not download, launch, or manage
models. Model discovery is a user-initiated `GET` to the standard models
endpoint and manual model entry remains available.

Existing non-streaming providers and test fakes remain valid. The GTK Chat view
consumes streaming responses on a worker thread and delivers text deltas to the
main loop with `GLib.idle_add`. A provider-neutral cancellation token closes
the active HTTP response. Accumulated text is committed exactly once on normal
completion, cancellation, or disconnect, while a generation identifier ignores
stale callbacks.

Provider configuration resolves in this order:

1. `DISCIPLE_LLM_*` and Groq environment overrides for the current process.
2. Non-secret app settings plus the Linux Secret Service credential.
3. No configured provider.

The API key is never stored in SQLite, plaintext configuration, logs, chat, or
backups. The Settings view never loads it into a visible widget; it shows a
masked placeholder when a saved key exists. A missing or failing Secret Service
is reported and can use an explicit process-memory-only fallback. Saving
configuration makes no request. Only the user-initiated connection test calls
the completion endpoint, on a worker thread. Refresh Models also runs on a
worker thread but calls only the non-billable models endpoint.

Appearance uses the display's `Adw.StyleManager`: `DEFAULT` follows the live
desktop preference and forced light/dark are explicit user choices. A style
change reloads the application CSS immediately with matching warm light or dark
semantic colors instead of fixing widgets to a light palette. The palette also
overrides Libadwaita's named `accent`, `destructive`, and surface colors, so
standard widgets (suggested buttons, switches, checks, selections) follow the
warm terracotta design instead of the default blue.

## Backup and restore

One JSON document contains a format name, backup version, database schema
version, creation time, and rows for every user-data table. Restore parses the
whole document and loads it into a temporary migrated database first, exercising
types, foreign keys, and constraints without touching live data. After explicit
confirmation, SQLite's backup API creates a timestamped safety copy beside the
current database and validated rows replace live rows in one transaction.
Malformed and incompatible backups cannot partially restore.

## Milestone boundaries

Calendar and Projects become real local features in Milestone 2. Calendar is
internal only: there is no CalDAV or external synchronization. Recurring
calendar events remain a future feature even though the stable schema reserves
a recurrence field.

The internal action path uses only the documented local allowlist. It exposes
single-item create, edit, archive/restore, completion, and read actions, but no
permanent deletion, bulk destructive action, arbitrary SQL, files, APIs, or
shell execution.
