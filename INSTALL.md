# Installing Disciple

Disciple 1.0.0 can be installed as a Flatpak (recommended on any
distribution), a Fedora RPM, a Debian/Ubuntu package built from the
included configuration, or straight from source.

## Flatpak (recommended)

Build and install locally (requires `flatpak` and the Flathub remote):

```bash
flatpak install flathub org.flatpak.Builder org.gnome.Sdk//50 org.gnome.Platform//50
cd packaging/flatpak
flatpak run org.flatpak.Builder --user --force-clean \
    --install-deps-from=flathub --repo=repo builddir \
    io.github.disciple.Disciple.yml
flatpak build-update-repo repo
flatpak remote-add --user --no-gpg-verify disciple-local repo
flatpak install --user disciple-local io.github.disciple.Disciple
```

Or install a prebuilt single-file bundle:

```bash
flatpak install --user disciple-1.0.0.flatpak
```

Launch from the desktop application menu, or:

```bash
flatpak run io.github.disciple.Disciple
```

Uninstall (user data is kept):

```bash
flatpak uninstall --user io.github.disciple.Disciple
```

Uninstall and delete all Disciple data:

```bash
flatpak uninstall --user --delete-data io.github.disciple.Disciple
```

Flatpak permissions are minimal: Wayland/X11 display, network access for
the AI provider you configure, and the desktop keyring
(`org.freedesktop.secrets`) for the API key. No host filesystem access
is requested; backup files are chosen through the desktop file chooser
portal.

## Fedora RPM

Build from the repository root:

```bash
mkdir -p ~/rpmbuild/SOURCES
tar czf ~/rpmbuild/SOURCES/disciple-1.0.0.tar.gz \
    --transform 's,^,disciple-1.0.0/,' \
    --exclude .git --exclude build --exclude dist --exclude dist-release \
    --exclude .pytest_cache --exclude '*.egg-info' \
    src data packaging tests LICENSE README.md PRODUCT.md ARCHITECTURE.md pyproject.toml
rpmbuild -bb packaging/rpm/disciple.spec
sudo dnf install ~/rpmbuild/RPMS/noarch/disciple-1.0.0-1.*.noarch.rpm
```

Runtime dependencies (`python3-gobject`, `gtk4`, `libadwaita`,
`python3-dateutil`, `python3-keyring`) install automatically.

Uninstall (user data in `~/.local/share/disciple` is kept):

```bash
sudo dnf remove disciple
```

## Debian / Ubuntu

The repository ships a complete `debian/` configuration in
`packaging/deb/`. On a Debian or Ubuntu machine:

```bash
sudo apt install debhelper devscripts
cp -r packaging/deb/debian .
dpkg-buildpackage -us -uc -b
sudo apt install ../disciple_1.0.0-1_all.deb
```

The `.deb` was not built or tested on this Fedora release machine; the
configuration is reproducible but should be verified on a real
Debian/Ubuntu system.

Uninstall (user data is kept):

```bash
sudo apt remove disciple
```

## From source (Fedora)

```bash
sudo dnf install python3 python3-gobject gtk4 libadwaita \
    python3-dateutil python3-keyring
PYTHONPATH=src python3 -m disciple
```

Or install the wheel into a virtual environment that can see the system
GTK bindings:

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install --no-deps dist-release/disciple-1.0.0-py3-none-any.whl
.venv/bin/disciple
```

## Where your data lives

| Install type | Data | Configuration |
|---|---|---|
| RPM/DEB/source | `~/.local/share/disciple/disciple.db` | inside the same SQLite database |
| Flatpak | `~/.var/app/io.github.disciple.Disciple/data/disciple/disciple.db` | same |

The AI provider API key is stored only in the desktop keyring (Linux
Secret Service) under the service name `io.github.disciple.Disciple`,
never in the database or any file. Backups you export never contain the
key.

To remove all Disciple data manually, delete the data directory above
and the `io.github.disciple.Disciple` entry from your keyring (for
example with GNOME's Passwords and Keys app). Removing the package never
deletes these automatically.

## Troubleshooting

**Keyring / Secret Service unavailable.** Ensure a Secret Service
provider (GNOME Keyring, KWallet ≥ 5.97 with the Secret Service API
enabled) is installed and unlocked, then reopen Settings. Disciple can
hold the key in memory for one session if you explicitly choose that; it
never writes the key to a plain file.

**Provider connection fails.** Use Settings → Test Connection. Common
causes: an invalid API key (re-enter it), a firewall blocking
`api.groq.com`, or a custom base URL missing its `/v1`-style prefix.
Model listing (Refresh Models) is free and a quick way to confirm
connectivity.

**Local llama.cpp-compatible endpoint.** Choose *Custom
OpenAI-compatible*, set the base URL (for example
`http://127.0.0.1:8080/v1`), leave the API key empty, and enter or
refresh the model name. Disciple never starts or manages the server.

**Theme looks wrong.** Settings → Appearance offers Follow system,
Light, and Dark. Under Flatpak, the system preference is read through
the settings portal; if your desktop lacks it, pick Light or Dark
explicitly.

## Known limitations

- Calendar is internal only; no CalDAV or external synchronization.
- Recurring calendar events are not yet exposed.
- Backups are manual JSON exports; there is no automatic backup.
- The AppStream metadata has no homepage URL yet, and a Flathub
  submission would need pinned Python dependency sources
  (see PACKAGING.md).
- The `.deb` configuration is untested on a real Debian system.
