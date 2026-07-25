# Disciple

Disciple is a calm, local-first personal organizer built as a native GTK4 and
Libadwaita application. It includes working Notes and visible Assistant
Context, Habits, Today, Projects, a month Calendar, unified streaming chat,
reversible organizer actions, archive browsers, and local backup/restore.

## Install

Packaged builds (Flatpak, Fedora RPM, Debian configuration) and their
uninstall steps are documented in [INSTALL.md](INSTALL.md). Packagers
should read [PACKAGING.md](PACKAGING.md). The sections below cover
running from source.

## Fedora setup

Install the runtime and test packages:

```bash
sudo dnf install python3 python3-gobject gtk4 libadwaita python3-dateutil python3-keyring python3-pytest
```

PyGObject supplies the GTK introspection bindings. `python-dateutil` handles
small deterministic date/time phrases. `python3-keyring` connects Disciple to
Linux Secret Service so API keys are not written to SQLite or plaintext files.
Model requests still use Python's standard HTTPS library, so no AI SDK, agent
framework, or HTTP framework is required.

## Run from the repository

From the repository root:

```bash
PYTHONPATH=src python3 -m disciple
```

Disciple creates its database on first launch at:

```text
~/.local/share/disciple/disciple.db
```

If `XDG_DATA_HOME` is set, the database is instead stored at
`$XDG_DATA_HOME/disciple/disciple.db`.

## Optional editable installation

Install pip, create a virtual environment that can see Fedora's native GTK
bindings, and install only the Disciple package:

```bash
sudo dnf install python3-pip
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install --no-deps --editable .
.venv/bin/disciple
```

`--no-deps` is intentional when Fedora packages provide PyGObject,
python-dateutil, and python3-keyring.

## Configure Groq inside Disciple

AI is optional. Notes, Habits, Today, Projects, and Calendar work without an API
key or network.

1. Open **Settings**.
2. Under **AI Provider**, select **Groq**.
3. Paste the Groq API key. The Groq-compatible base URL is filled
   automatically.
4. Enter the desired Groq model name, or select **Refresh Models** and choose
   one returned by Groq. Model listing does not send a completion request.
5. Select **Save**.
6. Optionally select **Test Connection**. Saving by itself never sends a paid
   request.

The API key is stored under Disciple's application-specific entry in Linux
Secret Service through Python `keyring`. Disciple shows only a masked
placeholder after loading it. The key is never stored in SQLite, plaintext
configuration, chat history, logs, or JSON backups.

Select **Custom OpenAI-compatible** to enter another base URL and model name,
including an already-running llama.cpp-compatible endpoint. An API key may be
left empty for a local endpoint. **Refresh Models** is optional for compatible
servers and manual model entry always remains available. Disciple never
downloads, launches, or manages models, and model refresh never runs on
startup.

## Optional environment configuration

Environment variables remain supported for temporary or scripted launches and
override values saved in the application:

```bash
export GROQ_API_KEY="your-key"
export GROQ_MODEL="llama-3.3-70b-versatile"  # optional override
PYTHONPATH=src python3 -m disciple
```

The provider-neutral variables take precedence and can point to another
OpenAI-compatible endpoint:

```bash
export DISCIPLE_LLM_BASE_URL="http://127.0.0.1:8080/v1"
export DISCIPLE_LLM_MODEL="your-model-id"
export DISCIPLE_LLM_API_KEY="optional-provider-key"
PYTHONPATH=src python3 -m disciple
```

Settings clearly lists active environment overrides. Clearing credentials in
the application removes the Secret Service/session key but cannot remove an
environment variable from the running process.

## Linux keyring troubleshooting

If Settings reports that Linux Secret Service is unavailable:

- Confirm `python3-keyring` is installed.
- Ensure a Secret Service provider such as GNOME Keyring is installed, running,
  and unlocked for the desktop session.
- Log out and back in after installing or repairing the desktop keyring.

Disciple may explicitly keep the entered key in memory for the current session
only. It is discarded when Disciple closes. Disciple never silently falls back
to a plaintext credential file.

## Notes and Assistant Context

Every normal note is private from the model by default. Open the **Assistant
Context** tab in Notes to inspect everything Disciple may use as personal
context. Context notes can be enabled, disabled, marked **Always include**,
linked to a project, converted back to normal notes, or deleted after
confirmation.

Explicit chat requests such as “Remember that I prefer evening workouts” save
visible Assistant Context and offer Undo. Ordinary discussion never becomes
permanent context automatically; Disciple asks first when it only infers that a
preference may be useful.

At most five always-included notes and three relevant notes are considered, and
all personal context shares an approximate 600-token budget. Long notes are
truncated. Ordinary conversations never become permanent memory automatically.

## Unified chat and actions

Chat has one input and one session history. Ordinary questions use the normal
streaming conversation path. Requests with explicit action verbs and Disciple
entities use a separate validated action path. Prefix a message with `/do` to
force an action or `/ask` to force ordinary conversation; Disciple removes the
prefix before sending the message.

Press **Enter** to send and **Shift+Enter** to add a line. The active model is
shown in the Chat header and can be changed there for the next message.
Models returned by the last user-requested **Refresh Models** remain available
in this picker; manual model entry and credentials stay in Settings.

The action path is unavailable when no model provider is configured. It uses
only a fixed allowlist, normalizes common lightweight-model JSON shapes,
limits the provider to tools relevant to the requested entity, validates every
argument locally, and attempts one repair for invalid output. Disciple handles
one application action per message.

Clear list/today reads use local data directly. Other reads run after action
validation. Clear reversible writes commit after validation and show one
natural-language result with **Undo**. This includes normal note, habit,
project, context, completion, archive/restore, and unambiguous calendar
changes. The inverse is captured from actual database state and can run once.
Permanent deletion and substantial content replacement still require
confirmation. Success is reported only after SQLite commits. Control has no
shell, file, arbitrary SQL, arbitrary API, or operating-system access.

If a request contains several changes, make them one at a time. This keeps
failure and Undo behavior predictable across both large and lightweight models.
Raw action JSON, internal prompts, routing, and model reasoning are not shown.

Ask “Save this conversation as a note” to create a concise summary rather than
a transcript. Disciple includes a short title, summary, decisions, and useful
next steps when present. Add “under Project Name” to link it to an existing
project. Generated summaries are saved as clean, editable plain text.
Conversation notes remain normal private notes unless the request explicitly
says to save context.

Selecting a note opens a comfortable read view. Choose **Edit** to change its
plain text; tags, project, and Assistant Context options live under **Note
details** so the body keeps most of the available height. At narrower window
sizes, the note and chat lists move behind the clearly visible sidebar button.
Use **Ctrl+N** for a new item on Notes, Habits, Projects, Calendar, or Chat, and
**Ctrl+F** to focus Notes search.

Set the local timezone explicitly when the process environment does not already
provide the desired one:

```bash
export DISCIPLE_TIMEZONE="Europe/Vilnius"
```

The same timezone can be saved in Settings when the environment variable is not
set. Settings also offers concise, normal, and detailed response preferences,
plus Follow system, Light, and Dark appearance choices.

## Chats, archives, and backups

Chat responses stream into the current conversation. Use the stop button to
keep the partial response received so far. The Chat sidebar creates, opens,
renames, and deletes local conversations; the first user message supplies a
short local title without another model request.

Habits and Projects each have Active and Archived views. Archived items can be
restored, or permanently deleted after explicit confirmation.

Calendar shows a real month grid with previous/next/today navigation, selected
day highlighting, event indicators, and an agenda for the selected day. Events
can be created and edited manually or through an unambiguous chat request. It is
local only and has no external synchronization.

Settings can export every Disciple table to one versioned, readable JSON file.
Restore validates the entire file first, asks for confirmation, and creates a
timestamped `disciple-before-restore-*.db` safety copy beside the active
database before replacing data.

The provider connection test in Settings is optional and runs only when its
button is pressed. It sends a minimal request and never displays the API key.

## Tests

```bash
python3 -m pytest
```

The suite uses temporary and in-memory databases. It does not touch the user's
Disciple data.

## Product boundaries

- Calendar is internal only and does not synchronize with external calendars.
- Calendar recurrence is reserved in the schema but not exposed yet.
- The OpenAI-compatible boundary can call an already-running local endpoint,
  but Disciple does not manage local models.
- Backups are local and manual; there is no cloud or automatic synchronization.
- Chat organization intentionally has no folders, branching, sharing, or
  accounts.

See [PRODUCT.md](PRODUCT.md) for product decisions,
[ARCHITECTURE.md](ARCHITECTURE.md) for the implementation map,
[INSTALL.md](INSTALL.md) for packaged installation, and
[CHANGELOG.md](CHANGELOG.md) for release history.
