# ParallelLife

One Python desktop application for personalized AI wallpapers on Windows, macOS and Linux (GNOME). It uses the official installed Codex CLI and its existing ChatGPT sign-in, not an API key or a second account.

**Status: Python preview.** The shared interface, gallery, authentication diagnostics and synthetic image test are available. Windows currently uses its existing PowerShell worker for personal generation and scheduling. The replacement native Python worker remains disabled pending native image/file isolation and local cutover acceptance. See [migration and acceptance](docs/python-migration.md). No claim of production readiness.

## Run the application

**Windows quick setup:** download [Setup.cmd](https://raw.githubusercontent.com/Bl0ck154/ParallelLife/main/Setup.cmd) (save the file and run it). It installs Git through WinGet if necessary, clones the official repository into `%LOCALAPPDATA%/Programs/ParallelLife`, and runs the same source installer. For an existing source checkout, double-click `Install.cmd` instead. It discovers Python 3.11+ with Tkinter (or installs official Python 3.12 through WinGet if available), creates a checkout-local `.venv`, installs the requirements, adds a per-user Start menu shortcut, offers to install the official Codex CLI if no runtime is found, and opens ParallelLife. Repeat setup to repair dependencies. It does not modify existing photographs, history, Codex sign-in or scheduled tasks. The setup creates a Git clone for in-app updates; no Git commands are required. Run `Uninstall.cmd` from the application folder to remove its scheduled task and shortcut. The default installation folder is removed only if it has no local modifications or extra user files; personal data and the shared Codex installation are kept. This is a lightweight source-based installer rather than an executable bundle.

For manual setup on any platform, install Python 3.11 or newer with Tkinter. On Linux, your distribution may package Tkinter separately (for example, python3-tk on Ubuntu). Install the official Codex CLI (0.163.0 or newer) and sign in with ChatGPT if not already signed in.

Clone the repository with Git (an extracted archive does not support in-app updates) and, from the checkout, install the small Python dependencies once:

```sh
python -m pip install -r requirements.txt
```

- **Windows:** double-click `Start.vbs` (or `StartPython.pyw`); the launcher opens the Python interface, not WinForms, without keeping a console window. It prefers a checkout-local .venv, otherwise installed Python. `Start.cmd` is a compatibility shortcut and Windows may briefly show a command window when opening a batch file. For a fully console-free launch use `Start.vbs` directly. A terminal you opened yourself is not closed or hidden by the app. Background Codex and scheduler commands are started without a console.
- **macOS / Linux:** run `python3 -m parallellife` from the checkout (use the same Python environment that installed the dependencies).

The UI reads the existing gallery and provides a full-window proportional wallpaper preview. Home, Gallery, Settings and full Preview are internal pages in one window. Gallery separates overview, generation fields and prompts. Returning Home restores the same preview geometry. No personal data is migrated or deleted.

## Check Codex

ParallelLife automatically checks existing Codex sign-in in the background when launched and when the runtime selection changes. The main window shows the result. Codex Desktop does not need to be open. Settings offers **Retry connection** only for troubleshooting and **Copy diagnostic** for a sanitized report, not credentials.

**Test image generation** is an explicit online diagnostic using a temporary synthetic reference. It may use quota. It never uses personal photos or applies wallpaper. A successful result establishes image delivery, not file isolation. The native Python worker remains disabled until the acceptance gate is resolved; existing Windows generation and scheduling continue through the PowerShell worker.

The same diagnostics are available from the terminal:

```sh
python -m parallellife doctor
python -m parallellife smoke-codex --confirm-quota
```

Only run the second command on your own workstation if you consent to an online synthetic image attempt.

## Data and privacy

Local data remains in the existing Windows folder (%LOCALAPPDATA%/ParallelLife), or Library/Application Support/ParallelLife on macOS, or XDG_DATA_HOME/ParallelLife (normally ~/.local/share/ParallelLife) on Linux. Photos stay local until the user expressly consents to online generation. ParallelLife does not read or copy Codex credentials. Generated originals may remain in Codex's own artifact storage. Windows personal generation and scheduling use the existing worker with the same consent contract and data.

## Updating and rollback

The current version is shown in the header. ParallelLife checks the official `Bl0ck154/ParallelLife` repository's `main` branch at startup and once per hour while running. Scheduled wallpaper runs also check for updates after generation or a due-time skip, even while the GUI is closed. The existing updater respects the same automatic-update preference and worker locks; no extra service is installed. Open **Updates** from the footer or Settings to check immediately, see the result and select **Update and restart**. **Automatically install available updates when idle** is enabled by default unless you explicitly turn it off; it restarts only after the Home screen has been idle and local generation/diagnostics have finished. The preference is stored in local Git configuration, not personal data.

Updates reuse the existing Git credentials noninteractively, require a clean main checkout from the official repository, and fast-forward only to the verified commit. They do not reset local changes or overwrite ignored files. Before updating, the exact new source is checked in a temporary directory. Changed Python dependencies are prepared separately from the running interpreter, and the new UI must import successfully before the checkout advances. A failed preparation leaves the previous code and dependencies usable. The checkout selects the prepared dependency set matching its requirements and Python version. Both the legacy Windows worker mutex and active Python worker lock are respected during installation. An unsupported clone, diverged history or unavailable GitHub access may require manual intervention; see the update page for the reason. No API token is needed or collected by ParallelLife. A Git command or existing credential helper may have its own externally configured behavior.

Manual fallback: close ParallelLife, run git pull, install dependencies if changed, and start the same launcher. The version is stored in VERSION.

The old Windows-only application is retained temporarily as an explicit rollback (`StartLegacy.vbs`), not the default and not the target architecture. Its existing native sandbox assertion is unresolved. The existing Windows task is checked and repaired by the UI when the saved automation and consent permit it; its future replacement is part of the native cutover. Do not run both workers against the same data. The legacy implementation will be removed only after real acceptance and migration.

## Architecture

| Module | Responsibility |
| --- | --- |
| parallellife/ui.py | Shared Tkinter UI |
| parallellife/runtime.py, bridge.py, doctor.py | Existing Codex authentication and native image protocol |
| parallellife/worker.py, state.py, creative.py | Shared lifecycle, consent, image processing, history, creative rotation |
| parallellife/desktop.py, schedule.py | Small native desktop adapters (Windows, macOS, GNOME) |
| Director.md | Shared creative instructions |

See [agent rules](AGENTS.md), [migration](docs/python-migration.md) and [tests](tests/python/). CI uses synthetic fixtures and mocked calls on all three platforms. No live image generation runs in CI.
