# ParallelLife

One Python desktop application for personalized AI wallpapers on Windows, macOS and Linux (GNOME).

## How it works

ParallelLife generates images with **the Codex that is already installed on your computer**. There is nothing to connect: no sign-in, no API key and no account inside ParallelLife.

- **Codex is installed:** it just works.
- **Codex is not installed:** install Codex first. Settings shows an **Install Codex** button only in this case.

One Python worker for manual generation, scheduled changes and feedback. Generation is enabled by default; only the ordinary installed Codex and reference consent are required. The offline test matrix does not establish real generation or desktop behavior on the owner's machine.

## Run the application

**Windows:** download **[ParallelLife-Setup.exe](https://github.com/Bl0ck154/ParallelLife/releases/latest/download/ParallelLife-Setup.exe)** and run it. It needs no administrator rights, Git or Python: a small private Python is included. ParallelLife then appears in the Start menu, updates itself, and is removed in Windows Settings > Apps like any other application. Photos, wallpapers and settings are kept when it is removed.

The installer is not code-signed, so Windows SmartScreen may warn about an unknown publisher (More info > Run anyway).

**Windows from source (Git checkout):** save and run [Setup.cmd](https://raw.githubusercontent.com/Bl0ck154/ParallelLife/main/Setup.cmd). It installs Git and Python if they are missing, clones the repository into `%LOCALAPPDATA%/Programs/ParallelLife` and creates a Start menu shortcut. For an existing checkout, double-click `Install.cmd`; repeat it to repair dependencies, and use `Uninstall.cmd` to remove the scheduled task and shortcut. Use one edition or the other: both share the same photos, settings and daily task.

**Quiet setup, for example over SSH:** install with `ParallelLife-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART` (add `/MERGETASKS=!desktopicon` for no desktop icon), as the Windows user who will see the wallpapers. Then, from the installation folder:

```powershell
.\python\python.exe -m parallellife setup --photo C:\photos\me.jpg --allow-photos --daily sign-in --ahead 1
```

It opens no window and prints the resulting settings. `--allow-photos` is the same permission as on the Photos page: Codex sends the reference photos to its online generation service. Without photos and permission nothing is generated. `--daily` also takes a time, such as `08:00`, or `off`.

For manual setup on any platform, install Python 3.11 or newer with Tkinter. On Linux, your distribution may package Tkinter separately (for example, python3-tk on Ubuntu). Codex (0.163.0 or newer) must be installed on the computer.

Clone the repository with Git (an extracted archive does not support in-app updates) and, from the checkout, install the small Python dependencies once:

```sh
python -m pip install -r requirements.txt
```

- **Windows:** double-click `Start.vbs` (or `StartPython.pyw`); the launcher opens the Python interface, not WinForms, without keeping a console window. It prefers a checkout-local .venv, otherwise installed Python. `Start.cmd` is a compatibility shortcut and Windows may briefly show a command window when opening a batch file. For a fully console-free launch use `Start.vbs` directly. A terminal you opened yourself is not closed or hidden by the app. Background Codex and scheduler commands are started without a console.
- **macOS / Linux:** run `python3 -m parallellife` from the checkout (use the same Python environment that installed the dependencies).

The UI reads the existing gallery and provides a proportional wallpaper preview. Home, Gallery, Photos and Settings are internal pages in one window. Double-click a picture, or use Open in viewer, to open the original with the system viewer.

**Photos** is where you add photos of yourself (choose several at once, up to 50), allow Codex to use them, and remove them. The image tool inside Codex accepts five photos per picture, so with more than five each new wallpaper uses a random five. Files placed directly in the photos folder appear there too.

**Automatic changes** are in Settings. With **When I sign in**, the day starts at 04:00: on a computer that stays on, the wallpaper changes then, otherwise at the first sign-in or unlock (on Windows) after that. **Prepare in advance** keeps the next wallpaper ready, so the change is immediate instead of taking a few minutes.

**Feedback:** thumbs up and thumbs down are mutually exclusive preference signals for future image generation; click the active thumb again to clear it. Each rating also shifts the chance of the creative directions used in that picture: a dislike takes about a fifth off, further dislikes lower it more, and likes raise it again. No direction ever disappears, so it can still surprise you later. The star independently pins a wallpaper against automatic history cleanup. Clicking it again removes that protection without deleting the image immediately. Ratings are saved locally without starting a generation or changing the wallpaper. Already prepared wallpapers are reused; feedback applies to new generation, not previously generated images.

## Check Codex

ParallelLife automatically finds the installed Codex when launched and when the program selection changes. Settings shows the result. Codex Desktop does not need to be open. Settings offers **Check connection** only for troubleshooting and **Copy diagnostic** for a sanitized report, not credentials.

**Test image generation** is an explicit online diagnostic using a temporary synthetic reference. It may use quota. It never uses personal photos or applies wallpaper. A successful result establishes image delivery. The test is optional and is never required to enable normal generation.

The same diagnostics are available from the terminal:

```sh
python -m parallellife doctor
python -m parallellife smoke-codex --confirm-quota
```

Only run the second command on your own workstation if you consent to an online synthetic image attempt.

## Data and privacy

Local data remains in the existing Windows folder (%LOCALAPPDATA%/ParallelLife), or Library/Application Support/ParallelLife on macOS, or XDG_DATA_HOME/ParallelLife (normally ~/.local/share/ParallelLife) on Linux. Photos stay local until the user expressly consents to online generation. ParallelLife does not read or copy Codex credentials. Generated originals may remain in Codex's own artifact storage. All platforms use the same Python worker and existing consent contract. Codex uses its standard read-only sandbox; ParallelLife has no separate activation or mandatory diagnostic step. Codex may report its own runtime or permission errors.

## Updating and rollback

**Installed Windows edition:** the same checks, automatic-update setting and locks apply, but updates come from the latest GitHub release. The next installer is downloaded, compared with the SHA-256 GitHub publishes for it, and run after ParallelLife closes. The rest of this section describes a Git checkout.

The current version is shown in the header. ParallelLife checks the official `Bl0ck154/ParallelLife` repository's `main` branch at startup and once per hour while running. Scheduled wallpaper runs also check for updates after generation or a due-time skip, even while the GUI is closed. The existing updater respects the same automatic-update preference and worker locks; no extra service is installed. Open **Updates** from the compact header button beside the version or from Settings to check immediately, see the result and select **Update and restart**. **Automatically install available updates when idle** is enabled by default unless you explicitly turn it off; it restarts only after the Home screen has been idle and local generation/diagnostics have finished. The preference is stored in local Git configuration, not personal data.

Updates reuse the existing Git credentials noninteractively, require a clean main checkout from the official repository, and fast-forward only to the verified commit. They do not reset local changes or overwrite ignored files. Before updating, the exact new source is checked in a temporary directory. Changed Python dependencies are prepared separately from the running interpreter, and the new UI must import successfully before the checkout advances. A failed preparation leaves the previous code and dependencies usable. The checkout selects the prepared dependency set matching its requirements and Python version. The updater and worker share the same generation lock on each platform. An unsupported clone, diverged history or unavailable GitHub access may require manual intervention; see the update page for the reason. No API token is needed or collected by ParallelLife. A Git command or existing credential helper may have its own externally configured behavior.

Manual fallback: close ParallelLife, run git pull, install dependencies if changed, and start the same launcher. The version is stored in VERSION.

Existing Windows installations keep their photographs, history, settings and the existing ParallelLife task. On the first UI launch after updating, the saved enabled schedule is repaired in place to launch Python. Tasks already configured through RunHidden.vbs continue calling the same Python worker until that repair. The old application and generation implementations are removed; Git retains their history.

## Architecture

| Module | Responsibility |
| --- | --- |
| parallellife/ui.py | Shared Tkinter UI |
| parallellife/runtime.py, bridge.py, doctor.py | Existing Codex authentication and native image protocol |
| parallellife/worker.py, state.py, creative.py | Shared lifecycle, consent, image processing, history, creative rotation |
| parallellife/desktop.py, schedule.py | Small native desktop adapters (Windows, macOS, GNOME) |
| installer/, parallellife/release.py | Windows installer and its updates |
| Director.md | Shared creative instructions |

See [agent rules](AGENTS.md), [migration](docs/python-migration.md) and [tests](tests/python/). CI uses synthetic fixtures and mocked calls on all three platforms. No live image generation runs in CI.
