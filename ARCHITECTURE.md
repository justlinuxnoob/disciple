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
├── provider.py          Provider-neutral interface and HTTP implementation
├── groq.py              Compatibility import for the original client
├── control.py           JSON normalization, validation, actions, confirmations
├── prompts.py           Short prompts and response-length instructions
├── settings.py          Non-secret preferences and environment precedence
├── credentials.py       Linux Secret Service and session-only credentials
├── backup.py            Versioned JSON export, validation, and safe restore
├── chat_titles.py       Deterministic local chat titles
├── routing.py           Deterministic chat/action request routing
├── chat_events.py       Persisted confirmation-card events
├── chat_format.py       Lightweight Markdown presentation
├── appearance.py        Native appearance state and semantic warm palettes
├── migrations/
│   ├── 001_initial.sql
│   └── 002_personal_context.sql
├── views/
│   ├── window.py        Window, sidebar, and shared refresh coordination
│   ├── today.py         Today's due habits and events
│   ├── notes.py         Notes editor and context controls
│   ├── habits.py        Habits list and editor
│   ├── projects.py      Project CRUD and linked notes
│   ├── calendar.py      Local event CRUD and upcoming list
│   ├── confirmation.py  Exact-change confirmation presentation
│   ├── chat.py          Unified sessions, streaming, actions, confirmations
│   └── settings.py      Provider/model, appearance, test, and backup UI
└── style.css            Warm application-specific presentation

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

Milestone 3 does not require a migration. The initial schema already includes
titled chat sessions, chat messages, general non-secret settings, and archive
flags. Adding an empty migration would make schema history less meaningful.

SQL values are always passed as parameters. FTS query text is converted to a
safe query before being passed to `MATCH`.

## Domain boundaries

- `habits.py` answers whether a habit is active and due on a local `date`.
- `dates.py` resolves supported human date phrases and weekly schedules against
  an explicit aware `datetime` and timezone. Ambiguous or unsupported phrases
  are rejected before a proposal is shown.
- `context.py` selects at most five always-included notes and three relevant
  context-enabled notes, with a default total budget of approximately 600
  tokens. Selection is deterministic and uses only local FTS5.
- `db.py` maps SQLite rows to small typed records and is the only module that
  issues application SQL.
- `provider.py` defines the narrow model interface and a standard
  OpenAI-compatible implementation. It reads `DISCIPLE_LLM_BASE_URL`,
  `DISCIPLE_LLM_API_KEY`, and `DISCIPLE_LLM_MODEL`, with Groq environment
  variables as compatibility fallbacks. Secrets are never persisted.
- `control.py` owns the fixed action allowlist, flat argument validation,
  deterministic read execution, write proposals, confirmation execution, and
  one malformed-output repair attempt. It handles one action per user message
  and imports no Groq types.
- `routing.py` uses explicit verbs and Disciple entity names to choose the
  normal or action path without another model call. It also supplies a semantic
  tool allowlist so a habit request cannot execute a returned notes action.
  `/do` and `/ask` override the deterministic route.
- `chat_events.py` serializes confirmation cards into `system` rows in the same
  `chat_messages` table. These rows are reconstructed when a session reopens
  and excluded from model history. Legacy activity rows remain readable for
  backup compatibility but are not displayed.
- `chat_format.py` converts a small readable Markdown subset. Chat labels use
  GTK character wrapping inside a responsive Libadwaita clamp, so long tokens
  cannot enlarge the window and stored messages are never modified.
- `backup.py` validates versioned JSON in a temporary migrated database,
  creates a SQLite safety copy, and restores all rows transactionally.
- `settings.py` resolves stored non-secret preferences with environment
  overrides. Provider type, base URL, and model remain non-secret SQLite
  settings.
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

Unambiguous no-argument reads such as listing habits or events execute directly
against local data and do not need a provider. Other reads execute immediately
after validation. Every write becomes one human-readable exact-change proposal
and executes only after confirmation. A confirmation card has a one-shot guard,
so repeated callbacks cannot duplicate a write. The card shows the database
result only after its transaction succeeds. Invalid prose, an unrelated tool,
cancellation, or provider failure makes no data change and produces one plain
language outcome; raw output and model reasoning are not shown.

The provider receives only tools permitted by the local route. If a request
contains several changes, Disciple performs at most one and the user can send
the next request separately. This intentionally replaces the previous
multi-round continuation loop.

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
semantic colors instead of fixing widgets to a light palette.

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

The internal action path uses only the documented initial allowlist. It does not expose
deletion, archive actions, arbitrary SQL, files, APIs, or shell execution.
