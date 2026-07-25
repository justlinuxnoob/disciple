# Changelog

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
