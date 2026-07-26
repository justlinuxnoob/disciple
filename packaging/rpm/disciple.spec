%global appid io.github.disciple.Disciple
%global pysitelib %(python3 -c "import sysconfig; print(sysconfig.get_path('purelib', vars={'base': '/usr', 'platbase': '/usr'}))")

Name:           disciple
Version:        1.1.6
Release:        1%{?dist}
Summary:        Calm, local-first personal organizer for Linux
License:        GPL-3.0-or-later
URL:            https://github.com/justlinuxnoob/disciple
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  python3
BuildRequires:  desktop-file-utils
Requires:       python3
Requires:       python3-gobject
Requires:       gtk4
Requires:       libadwaita
Requires:       python3-dateutil
Requires:       python3-keyring

%description
Disciple keeps notes, habits, projects, a personal calendar, and
conversations together in one calm, native GTK4/Libadwaita application.
All data stays in a local SQLite database; no account or server is
required. An optional AI assistant (Groq or any OpenAI-compatible
endpoint) can hold conversations and carry out clear organizer requests
with one-step Undo. The organizer is fully usable without AI.

%prep
%autosetup -n %{name}-%{version}

%build
# Pure Python; nothing to compile.

%install
mkdir -p %{buildroot}%{pysitelib}
cp -r src/disciple %{buildroot}%{pysitelib}/disciple
find %{buildroot}%{pysitelib}/disciple -name '__pycache__' -type d -exec rm -rf {} +

mkdir -p %{buildroot}%{_bindir}
install -m 0755 packaging/rpm/disciple-launcher %{buildroot}%{_bindir}/disciple

mkdir -p %{buildroot}%{_datadir}/applications
install -m 0644 data/%{appid}.desktop %{buildroot}%{_datadir}/applications/
desktop-file-validate %{buildroot}%{_datadir}/applications/%{appid}.desktop

mkdir -p %{buildroot}%{_metainfodir}
install -m 0644 data/%{appid}.metainfo.xml %{buildroot}%{_metainfodir}/

mkdir -p %{buildroot}%{_datadir}/icons/hicolor/scalable/apps
install -m 0644 data/icons/%{appid}.svg \
    %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/
for size in 16 24 32 48 64 128 256; do
    mkdir -p %{buildroot}%{_datadir}/icons/hicolor/${size}x${size}/apps
    install -m 0644 data/icons/hicolor-${size}.png \
        %{buildroot}%{_datadir}/icons/hicolor/${size}x${size}/apps/%{appid}.png
done

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/%{appid}.desktop

%files
%license LICENSE
%doc README.md
%{_bindir}/disciple
%{pysitelib}/disciple/
%{_datadir}/applications/%{appid}.desktop
%{_metainfodir}/%{appid}.metainfo.xml
%{_datadir}/icons/hicolor/scalable/apps/%{appid}.svg
%{_datadir}/icons/hicolor/*/apps/%{appid}.png

%changelog
* Sat Jul 25 2026 Disciple contributors <disciple@localhost> - 1.1.6-1
- Small-model reliability: canonical ActionCall/ActionResult types, a
  bounded assistant pipeline, deterministic pending-state resolution,
  narrow domain-specific tool retrieval, model capability profiles, and
  database-first success verification.

* Sat Jul 25 2026 Disciple contributors <disciple@localhost> - 1.1.5-1
- Capture habit proposals with long explanations, quoted labels, and more
  offer phrasings; block record-existence claims in normal chat.

* Sat Jul 25 2026 Disciple contributors <disciple@localhost> - 1.1.4-1
- Proposed actions become real actions on plain acceptance; stronger
  false-success guard; automatic memory for clear stable preferences.

* Sat Jul 25 2026 Disciple contributors <disciple@localhost> - 1.1.3-1
- AI reliability: local memory/yes-continuations, statement-form projects,
  exact bounded calendar schedules with grouped undo, restored streaming.

* Sat Jul 25 2026 Disciple contributors <disciple@localhost> - 1.1.2-1
- Fix grey floating panel behind Chat/Notes lists and black box behind the
  model picker; secondary panels now match the content background.

* Sat Jul 25 2026 Disciple contributors <disciple@localhost> - 1.1.1-1
- Fix two-tone background in Chat and other views; unify surface colours.

* Sat Jul 25 2026 Disciple contributors <disciple@localhost> - 1.1.0-1
- Native resizable window with collapsible sidebar, compact model picker,
  editable assistant instructions, calmer assistant voice, visual polish.

* Sat Jul 25 2026 Disciple contributors <disciple@localhost> - 1.0.0-1
- First stable release: complete organizer, unified chat with reversible
  actions, warm visual design, and Linux desktop integration.
