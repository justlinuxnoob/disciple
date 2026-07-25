# Disciple

## Product vision

Disciple is a calm, native Linux personal organizer for one person. It keeps
notes, habits, projects, calendar items, and conversations together without
requiring an account, a server, or an internet connection.

The application remains fully useful without AI. An optional language model is
only:

1. A normal conversational assistant.
2. A natural-language controller for Disciple's existing features.
3. A way to retrieve deliberately saved personal context and offer grounded
   suggestions.

Recurrence, dates, completion history, rendering, validation, actions, and
persistence are application responsibilities. The assistant is not an
autonomous background agent. It does not monitor the user, stay running after
Disciple exits, manage the operating system, or execute shell commands.

## Product principles

- Local first: user data is stored in a clear SQLite database in the user's
  application-data directory.
- Useful without AI: core organizing workflows never depend on a network or API
  key.
- Calm and direct: every visible control solves an ordinary daily-use problem.
- Native: GTK4 and Libadwaita provide Linux-native behavior and accessibility.
- User controlled: clear reversible changes happen directly and expose Undo;
  permanent deletion and meaningfully disruptive replacement remain confirmed.
- Deliberate context: ordinary notes and conversations never become permanent
  assistant memory automatically.
- Small and understandable: one developer should be able to reason about the
  entire codebase.
- Honest scope: unfinished features are labeled as such instead of being faked.

## Product scope

Disciple has six areas:

- Today: a focused view of due habits and upcoming events.
- Calendar: internal local events with no external synchronization.
- Habits: daily or selected-weekday routines and local-date completion history.
- Projects: lightweight project organization connected to notes and events.
- Notes: searchable local writing with optional projects, tags, and deliberate
  assistant-context controls.
- Chat: one conversation surface for ordinary assistance and constrained
  Disciple actions.

The visible Chat/Control split is intentionally absent. Explicit verbs and
Disciple entity names route likely organizer requests to a separate internal
action path; ordinary questions use normal chat. `/do` and `/ask` are optional
overrides, and genuinely ambiguous requests receive one short clarification.
The action path exposes only a small validated allowlist for Disciple data and
has no operating-system access. Clear reversible writes run after local
validation and expose a one-shot Undo action. Permanent deletion, substantial
content replacement, conflict resolution, and disruptive ambiguity still
require confirmation. Success is shown only after SQLite commits the change.

## Personal context

The Notes page includes a clearly labeled Assistant Context tab. It is the
visible and editable home for every personal fact Disciple may send to a model.
A note can be:

- A normal private note, which is never sent to a model.
- Assistant Context but currently disabled.
- Enabled for relevant assistant context.
- Enabled and marked to be included in every request, within strict limits.

The user can create, edit, disable, re-enable, search, convert, or permanently
delete these visible notes, and can change their linked project and context
mode. Context may include preferences, routines, goals, limitations, working
style, or lifestyle information the user explicitly chooses to save.

Disciple never silently extracts memories from ordinary conversations. When the
user explicitly asks Disciple to remember something, it saves a visible context
note and offers Undo. When discussion merely suggests a possible preference,
Disciple asks whether it should remember it before saving anything.

For each model request, Disciple includes at most a few small always-included
notes, retrieves a few relevant context-enabled notes using SQLite FTS5, and
enforces a strict total context budget. It never sends the complete notes
database. Injected context is labeled as user-provided information and cannot
override the system prompt.

Suggestions must be grounded in saved context or current application data. They
must not make changes without the same validated and reversible action process
used for direct organizer requests.

## AI request paths

Conversation and action processing remain separate internally:

- Conversation receives one short system prompt, limited relevant context, and
  recent conversation history. It receives no control-action definitions.
- The action path receives a short control prompt, current local date/time/timezone,
  limited context, and only the compact Disciple action definitions.

Both paths use the same visible chat sessions, history, input, context
retrieval, and result presentation.

The AI layer is designed for small and future local models. Model output still
contains at most one application action. A few obvious compound requests, such
as creating a project and linking one existing note, are handled as bounded
local workflows after every target has been resolved. They never create a
model-driven action loop. The action request is limited to tools appropriate
for the entity and verb detected locally, and one strict repair attempt is
allowed for malformed or unrelated output. This smaller workflow avoids
repeated writes and model-authored success claims. Disciple never asks for or
exposes hidden reasoning.

The OpenAI-compatible provider boundary can be configured inside Disciple.
Groq remains the default, while a custom compatible endpoint can support a
future already-running llama.cpp server without changing domain or control
code. Environment variables remain process-local overrides.

## Daily-use behavior

Clear organizer requests feel like ordinary application commands, not agent
workflows. Creating or editing a note, habit, project, or calendar event;
completing a habit; archiving or restoring an item; and explicitly saving
Assistant Context all commit immediately after validation. A compact result
describes the committed change and offers one-shot Undo based on the exact
previous database state. Internal tool names, JSON, routing, and workflow labels
never appear during successful use.

“Save this conversation as a note” creates a concise normal note from recent
chat context, with a short title, summary, decisions, and useful next steps. A
named project is linked when it can be identified unambiguously. It does not
store a raw transcript unless the user explicitly asks for one, and it never
turns into Assistant Context unless the request explicitly asks to remember or
save context.

Calendar presents a real local month grid with event indicators, a selected-day
agenda, and direct event editing. It remains deliberately internal and simple.

## Milestone 1

The first vertical slice delivered:

- The native application shell and all six navigation destinations.
- Complete local Notes workflows with FTS5 search.
- Complete local Habits workflows, recurrence, and today's completion state.
- A Today view driven by real habit data.
- Local normal-chat history and optional Groq connectivity.
- SQLite migrations, focused logic tests, and Fedora setup documentation.

## Milestone 2

The second vertical slice delivers:

- Deliberate, bounded personal context based on visible Notes properties and
  SQLite FTS5.
- Real local Projects with statuses, descriptions, archiving, and linked notes.
- A practical internal Calendar with CRUD, upcoming events, and Today
  integration.
- Provider-independent Chat requests with short prompts and bounded context.
- A small validated JSON action set with deterministic local date and recurrence
  parsing, confirmation cards, and one repair attempt.

## Milestone 3

The third vertical slice improves daily comfort and recovery without adding new
organizer domains:

- Chat streams visible text, can be stopped while preserving partial output,
  and supports a simple local list of conversations.
- Chat titles are derived deterministically from the first user message; no
  extra model request is made.
- The unified chat routes explicit organizer requests to one bounded action,
  while normal questions continue to use streaming conversation.
- Natural action results are stored in the same chat history. Short-lived Undo
  controls are reconstructed as ordinary result text when a chat is reopened,
  and no model-authored activity or success narration is displayed.
- Archived projects and habits have separate browsers with restore and
  confirmed permanent deletion.
- All local data can be exported to a versioned JSON file. Restore validates
  the complete backup and creates a SQLite safety copy before changing data.
- A small Settings page stores only non-secret provider, timezone, and response
  length preferences. It also provides native light, dark, and system
  appearance choices. Environment variables keep precedence and connection
  testing runs only when explicitly requested.
- Model IDs can optionally be loaded from the configured provider's
  OpenAI-compatible models endpoint. Manual entry always remains available and
  model listing never sends a completion request.
- Provider API keys saved in the application are stored only through Linux
  Secret Service. If it is unavailable, the user may explicitly choose
  session-only memory storage; Disciple never falls back to plaintext.
- Reversible local actions commit directly and expose one-shot Undo. Only
  permanent or meaningfully disruptive changes ask for confirmation.
- Notes includes a visible Assistant Context area; disabled context remains
  inspectable but is excluded from model prompts.
- Conversation summaries can be saved as concise normal notes and linked to an
  existing project.
- Calendar uses a real month grid and selected-day agenda backed by the local
  event table.

Streaming, cancellation, provider errors, validation failures, and canceled
confirmations all stop cleanly. Partial assistant text is retained and a
response is stored only once.

## Explicitly rejected complexity

Disciple does not use or include:

- Accounts, authentication, telemetry, or cloud sync.
- A local server, web UI, Electron, React, or Docker.
- Background daemons or work that continues after the app exits.
- Multiple agents, autonomous agent loops, or an agent framework.
- Automatic memory extraction from conversations or hidden personal profiles.
- MCP, LangChain, vector databases, embeddings, or embedding-based search.
- Long prompts, chain-of-thought requirements, recursive tool loops, or giant
  application-state dumps.
- Shell command execution or general operating-system control from AI.
- A model manager, model downloader, llama.cpp launcher, or model marketplace.
- Automatic startup model discovery or provider tests.
- Cloud backup, automatic synchronization, or background backup jobs.
- Chat folders, branching, sharing, or elaborate conversation organization.
- Statistics dashboards or gamification.
- API keys in source code, settings, chat history, or the database.
- Plaintext credential files or credentials included in JSON backups.
- Layers and abstractions that do not make this small local application easier
  to understand.
