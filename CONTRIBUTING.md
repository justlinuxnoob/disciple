# Contributing to Disciple

Thanks for your interest. Disciple is deliberately small and focused: a
calm, local-first personal organizer that one person can fully understand.
Contributions that keep it that way are very welcome.

## Philosophy

Please read [PRODUCT.md](PRODUCT.md) first. In particular, Disciple does
**not** want:

- accounts, cloud sync, telemetry, or analytics
- a web UI, Electron, or a local server
- background daemons or work that continues after the app exits
- multi-agent frameworks, autonomous loops, or vector databases
- turning the assistant into a general agent platform

Bug fixes, reliability improvements, accessibility, packaging, and
focused polish are the sweet spot.

## Development setup

```bash
# Fedora
sudo dnf install python3 python3-gobject gtk4 libadwaita \
    python3-dateutil python3-keyring python3-pytest

PYTHONPATH=src python3 -m disciple
python3 -m pytest
```

Tests use temporary and in-memory databases only.

## Code guidelines

- Keep the architecture in [ARCHITECTURE.md](ARCHITECTURE.md) intact:
  views call small repository methods; domain logic stays pure and
  testable; the model never owns validation or database writes.
- Prefer deterministic local logic over extra model calls for dates,
  recurrence, record matching, confirmations, and Undo.
- Keep model-facing prompts short, provider-neutral, and resistant to
  fabricated actions. Never remove the fixed safety cores in
  `prompts.py`.
- Match the existing style: small typed dataclasses, explicit
  parameters, no speculative abstraction.
- Add or update tests for behavior changes. Keep prompt and context
  payloads bounded (see `tests/test_token_budget.py`).

## Pull requests

1. Keep changes focused and describe the user-visible effect.
2. Run `python3 -m pytest` — the whole suite should pass.
3. If you touch packaging, note which formats you built and tested.
4. Do not include secrets, databases, screenshots of personal data, or
   build artifacts.

## License

By contributing, you agree that your contributions are licensed under
[GPL-3.0-or-later](LICENSE).
