# Changelog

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
