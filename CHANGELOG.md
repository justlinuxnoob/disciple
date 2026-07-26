# Changelog

## 1.1.6 — 2026-07-25

Improves assistant reliability on small, inexpensive models.

- Canonical `ActionCall` and `ActionResult` types give every organizer
  action one validated shape from selection through committed result.
- A bounded assistant pipeline runs each request through a fixed, small
  number of stages with no recursive planning.
- Pending conversational state (proposals, confirmations, clarifications)
  resolves deterministically and locally, without another model request.
- Tool retrieval is narrowed to the one domain a request is about, so the
  model sees only the relevant actions.
- Model capability profiles describe what each model can do (native tool
  calling, JSON reliability), so Disciple adapts instead of assuming.
- Success is verified database-first: a result is shown only after the
  SQLite write is confirmed, never from model text.
- Token usage and provider request counts are bounded per request.
- A 120-case transcript evaluation and explicit weak-model failure
  handling guard against malformed output and false success.

## 1.1.5 — 2026-07-25

Completes the false-success fix for a second real transcript.

### Fixed
- A habit proposal whose explanation ran past 80 characters was dropped
  entirely: the name cleaner rejected any candidate longer than that instead
  of shortening it, so no pending proposal was stored and normal chat then
  claimed "Habit created:" while nothing existed. Long clauses are now
  trimmed at a natural boundary into a short name.
- A quoted label written with single or smart quotes ('no-screen') was
  invisible to the parser, which only accepted double quotes.
- Offers phrased "Would you like me to add this habit to your Disciple
  tracker?", "Shall I add it?", "I can add that habit for you", and "Want me
  to set that up?" now capture a structured proposal, including when the
  descriptive word comes before the word "habit" ("a journaling habit").
- Acceptance written with a typographic apostrophe ("Okay, let’s set it.")
  is recognised; replies are folded to plain quotes before matching.
- The false-success guard now blocks a record noun followed directly by a
  past participle ("Habit created:", "Project added successfully") and
  claims that a record now exists somewhere ("It's now in your habit list").

The explanatory sentence from a proposal is kept with the pending action for
reference. Habits have no description column, and the schema is unchanged,
so it is not persisted.


## 1.1.4 — 2026-07-25

Fixes a false-success bug: the assistant could say a habit "has been
created" when nothing was written.

### Disciple's own suggestions now become real actions
- When Disciple proposes a concrete change in conversation — a habit,
  calendar event, project, note, or a preference to remember — it keeps that
  proposal with validated structured arguments.
- Replying "ok lets set it", "yes", "sure", "do it", "go ahead", "sounds
  good", "set it", "create it", "add it" or "okay" executes the real
  database action locally and shows the committed result with **Undo**. No
  extra provider request is used to interpret plain acceptance.
- "no", "nah", "never mind", "cancel", "don't" or "not that one" cancels it
  locally with nothing written; an unrelated topic abandons it.
- "Make it 10 minutes" updates the pending proposal and preserves the
  recurrence, so accepting afterwards creates exactly one corrected habit.
- A proposed habit stores a clean name ("Walk for 20 minutes after dinner")
  rather than the whole recommendation sentence. An ambiguous day count asks
  "Which three days should I use?" instead of guessing.

### False-success protection
- The normal-chat guard now recognises passive voice ("has been created",
  "was added", "is now scheduled"), contractions, bare confirmations
  ("Marked complete"), Markdown emphasis, and quoted record names.
- Showing an action-like success statement requires a matching committed
  application result for that turn. Conversation cannot commit anything, so
  an unverified claim is replaced with "I didn't make that change. Nothing
  was saved." rather than displayed.

### Proactive memory
- A clear, stable, non-sensitive preference ("I prefer short plans", "I work
  better at night") is saved as visible Assistant Context automatically and
  reported as "Remembered: …" with Undo, instead of interrupting to ask.
- Temporary moods, one-off appointments, uncertain wording, and medical,
  financial, sexual, religious, or identity information are never saved
  automatically. Repeating a preference does not duplicate it.
- Everything saved stays visible, editable, and removable in Notes →
  Assistant Context.

### Fixed
- Some models answer an action request with their own reasoning channel,
  which the provider rejects. Disciple now falls back to plain text mode
  once instead of failing the action.
- Provider errors no longer leak raw HTTP or tool-plumbing detail into the
  conversation.

## 1.1.3 — 2026-07-25

An AI reliability release. Disciple now acts on ordinary phrasing instead
of waiting to be commanded again, and the common organizer requests run
entirely locally with no provider request at all.

### Understands ongoing intent
- "remember that I like chocolate" saves visible Assistant Context
  immediately and reports only after the write commits.
- When the assistant asks "Should I remember that for future
  conversations?", answering "yes" executes the saved intent locally —
  no second provider request.
- "I'm starting a project called NEO about minecraft movies" creates the
  project with its description; you no longer have to repeat "create the
  project".
- "schedule 40 hours of work next week" asks one question (weekdays or
  the weekend) and then commits an exact, bounded schedule. "Do it",
  "I need it in my calendar", "Just choose for me, I trust you" all
  continue the same request rather than starting over.
- Batch schedules are written in one transaction, total exactly the hours
  requested, never duplicate on repeat, and undo as a single grouped step.
- Short pending answers ("yes", "AM", "the first one", a time) resume the
  original request with every resolved argument preserved.

### Fixed
- A saved memory beyond the always-included budget became permanently
  unreachable: it was excluded from always-included context *and* from
  relevant retrieval, so Disciple would confirm "Remembered" and later
  behave as though it never happened. Overflow memories are now found by
  relevance.
- An action request with no route (an explicit `/do` override) exposed
  only three read actions, so a write could never be selected.
- "Schedule 8 hours for X next Monday" was parsed as an appointment with a
  missing start time and would have created a one hour event titled
  "8 hours for X". A named day with an hour count is now a work block; more
  hours than fit in a day asks whether to spread them across the week.
- Event titles no longer keep a leading article or a trailing day
  qualifier ("a dentist appointment next" → "dentist appointment").
- A four-action allowlist silently dropped the `no_action` escape hatch.
- Removed an unverified hardcoded provider retirement date that would have
  silently hidden a model the provider still lists.
- Restored visible chat streaming, which had been buffered to nothing.

### Assistant quality and safety
- Prompts are split into mode-specific sections (conversation, organizer
  action, clarification) with fixed safety cores that editable settings
  cannot remove.
- Capability grounding is generated from the actions actually registered,
  so the assistant cannot invent or deny a Disciple capability, and it
  distinguishes Disciple's internal calendar from external services.
- A normal-chat reply that claims an organizer change, or falsely denies a
  registered capability, is replaced before it is shown or stored.
- Visible success messages are deterministic application text produced
  only after SQLite commits.

### Efficiency
- Common organizer requests and every yes/no continuation use zero
  provider requests; batch scheduling never calls per event.
- Routed action requests expose only the relevant actions; malformed
  output gets at most one repair attempt; provider failures never retry a
  paid request or leave a partial write.

## 1.1.2 — 2026-07-25

### Fixed
- The Chat session list and Notes list panels showed a lighter-grey
  floating box: the panels had margins that exposed Libadwaita's default
  sidebar backdrop, and used a lighter colour than the rest of the view.
  Both secondary panels are now flush and use the same base background as
  the content area, with only a thin divider.
- The model picker popover showed a near-black box behind the list (the
  inner scroll area used the very dark view colour); popover contents are
  now transparent so the popover surface shows through.

## 1.1.1 — 2026-07-25

### Fixed
- Chat (and other scrollable views) rendered their content area in the
  elevated "surface" colour while the sidebar and header used the base
  colour, producing a distracting two-tone rectangle that made assistant
  message bubbles hard to see. Large view containers now share the base
  background; cards and bubbles keep the elevated colour so they stand
  out. Fixed in both light and dark themes.

## 1.1.0 — 2026-07-25

A desktop-experience release: Disciple now behaves like a normal,
polished Linux application.

### Window and navigation
- Rebuilt the window on `Adw.OverlaySplitView` with proper header bars,
  so it drags, resizes from edges and corners, maximizes, restores,
  closes, and goes fullscreen like any native app.
- The main navigation sidebar is now collapsible from a header toggle,
  with **F9** to toggle and **F11** for fullscreen. The preferred sidebar
  state is remembered, and narrow windows collapse it automatically.
- The Chat and Notes secondary sidebars have always-available toggles.
- Fixed the broken Today sidebar icon; all navigation icons now use valid
  installed symbolic icons and render in source, RPM, Flatpak, and DEB.

### Chat and model picker
- Replaced the oversized model dropdown with a compact popover picker: the
  current model stays visible, the list scrolls with an optional filter,
  and a "Manage models and provider" entry leads to Settings.
- The picker hides models that cannot serve text chat (transcription,
  audio, prompt-guard, safeguard, embedding, moderation), verified against
  a real Groq discovery result. Manually entered custom models are kept.
- Calmer chat layout: compact composer, comfortable message width,
  natural scrolling, and no wasted fullscreen space.

### Assistant
- Rewrote the default conversation prompt for a calm, human voice: direct
  answers in a few short sentences instead of impersonal essays.
- Added **Settings → Assistant instructions**: edit conversation style,
  organizer behavior, and a personal response preference, with per-section
  and global "Restore defaults", empty-input validation, and an
  unsaved-changes guard. Core safety rules remain fixed and non-editable.
- Audited every model-facing prompt: removed duplication and verbosity,
  split tone from fixed safety cores, and kept all deterministic local
  handling (dates, recurrence, matching, confirmations, Undo).

### Efficiency and safety
- Bounded the conversation history sent to the model (message count,
  per-message size, and total budget) so long chats stay cheap.
- Added tests asserting prompt and context payloads stay within character
  budgets.
- Added first-run provider guidance explaining that AI is optional, how to
  get a free Groq key, custom-endpoint support, and keyring storage.

### Visual
- Tighter, more consistent spacing and typography; balanced content
  density; the warm terracotta accent carried through light and dark.

## 1.0.0 — 2026-07-25

First stable release, concluding the pre-release audit.

### Fixed
- Chat could freeze permanently when asking "what do I have today" style
  questions (a worker-thread crash left the input disabled), and every
  model-driven organizer action failed with a generic error due to an
  undefined variable in the action worker. Both were regressions in the
  unreleased daily-workflow branch.
- The grounded daily snapshot no longer includes the titles of ordinary
  private notes; only habits, calendar, and active projects are shared
  with the model, matching the documented context boundary.
- The provider user-agent no longer reports a stale version.

### Improved
- One warm visual language throughout: Libadwaita's accent and
  destructive colors now follow Disciple's terracotta palette in both
  light and dark, so buttons, switches, checks, radios, and selections
  no longer flash the default blue.
- Provider failures now read as one plain sentence with a next step
  ("The AI provider rejected the API key. Check it in Settings.") in
  both conversation and action paths, and action failures state that
  nothing was changed.
- Today now labels its event list accurately ("Today's events") and adds
  a single quiet line of active projects.
- Project cards use a single header row with inline actions.
- The normal-chat prompt explicitly forbids claiming organizer changes.

### Packaging
- New `data/` desktop assets: launcher, AppStream metainfo, and a
  scalable icon with rendered PNG sizes.
- Flatpak manifest (GNOME 50 runtime, minimal permissions, keyring and
  portal based) plus a prebuilt bundle.
- Fedora RPM spec with desktop integration and validated launcher.
- Complete Debian packaging configuration (build on Debian/Ubuntu).
- GPL-3.0-or-later license text added.

## 0.5.0

Daily-workflow milestone: unified chat routing, bounded compound
workflows, short-reference follow-ups, adaptive layouts, archive
browsers, backup/restore, streaming chat with stop, and the warm
light/dark appearance system.
