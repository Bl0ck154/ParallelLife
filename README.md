# ParallelLife

One Python desktop application for personalized AI wallpapers on Windows, macOS and Linux (GNOME). It uses the official installed Codex CLI and its existing ChatGPT sign-in, not an API key or a second account.

**Status: Python preview.** The shared interface, gallery, authentication diagnostics and synthetic image test are available. The personal generation worker and automatic scheduling are implemented but still disabled pending native image/file isolation and local cutover acceptance. See [migration and acceptance](docs/python-migration.md). No claim of production readiness.

## Run the application

Install Python 3.12 or newer with Tkinter. On Linux, your distribution may package Tkinter separately (for example, python3-tk on Ubuntu). Install the official Codex CLI (0.163.0 or newer) and sign in with ChatGPT if not already signed in.

Clone or extract the repository and, from the checkout, install the small Python dependencies once:

```sh
python -m pip install -r requirements.txt
```

- **Windows:** double-click `Start.vbs` (or `StartPython.pyw`); the launcher opens the Python interface, not WinForms, without keeping a console window. It prefers a checkout-local .venv, otherwise installed Python. `Start.cmd` is a compatibility shortcut and Windows may briefly show a command window when opening a batch file. For a fully console-free launch use `Start.vbs` directly. A terminal you opened yourself is not closed or hidden by the app. Background Codex and scheduler commands are started without a console.
- **macOS / Linux:** run `python3 -m parallellife` from the checkout (use the same Python environment that installed the dependencies).

The UI reads the existing gallery and provides a full-window proportional wallpaper preview. Home, Gallery, Settings and full Preview are internal pages in one window. Gallery separates overview, generation fields and prompts. Returning Home restores the same preview geometry. No personal data is migrated or deleted.

## Check Codex

ParallelLife automatically checks existing Codex sign-in in the background when launched and when the runtime selection changes. The main window shows the result. Codex Desktop does not need to be open. Settings offers **Retry connection** only for troubleshooting and **Copy diagnostic** for a sanitized report, not credentials.

**Test image generation** is an explicit online diagnostic using a temporary synthetic reference. It may use quota. It never uses personal photos or applies wallpaper. A successful result establishes image delivery, not file isolation. Until the remaining acceptance gate is resolved, the regular Generate and schedule controls remain disabled.

The same diagnostics are available from the terminal:

```sh
python -m parallellife doctor
python -m parallellife smoke-codex --confirm-quota
```

Only run the second command on your own workstation if you consent to an online synthetic image attempt.

## Data and privacy

Local data remains in the existing Windows folder (%LOCALAPPDATA%/ParallelLife), or Library/Application Support/ParallelLife on macOS, or XDG_DATA_HOME/ParallelLife (normally ~/.local/share/ParallelLife) on Linux. Photos stay local until the user expressly consents to online generation. ParallelLife does not read or copy Codex credentials. Generated originals may remain in Codex's own artifact storage. The Python preview does not edit legacy data, enable scheduled tasks or submit personal photos.

## Updating and rollback

Close ParallelLife, run git pull, install dependencies if changed, and start the same launcher. The version is stored in VERSION.

The old Windows-only application is retained temporarily as an explicit rollback (`StartLegacy.vbs`), not the default and not the target architecture. Its existing native sandbox assertion is unresolved. Existing legacy scheduled tasks are not automatically removed by this preview; disable them in the old application before future cutover. Do not run both workers against the same data. The legacy implementation will be removed only after real acceptance and migration.

## Architecture

| Module | Responsibility |
| --- | --- |
| parallellife/ui.py | Shared Tkinter UI |
| parallellife/runtime.py, bridge.py, doctor.py | Existing Codex authentication and native image protocol |
| parallellife/worker.py, state.py, creative.py | Shared lifecycle, consent, image processing, history, creative rotation |
| parallellife/desktop.py, schedule.py | Small native desktop adapters (Windows, macOS, GNOME) |
| Director.md | Shared creative instructions |

See [agent rules](AGENTS.md), [migration](docs/python-migration.md) and [tests](tests/python/). CI uses synthetic fixtures and mocked calls on all three platforms. No live image generation runs in CI.
