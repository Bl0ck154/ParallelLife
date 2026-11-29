# One Python application for Windows, macOS and Linux

The owner selected a portable architecture. Replace the Windows-only PowerShell/WinForms application incrementally, not with three applications. Python 3.12+ is the shared runtime; Tkinter and Pillow are proposed for the shared UI and raster pipeline. They are not dependencies of this initial core package. Existing Windows launchers remain unchanged until feature parity is tested.

## Package 1 — shared core (this PR)

- `parallellife/runtime.py`: installed Codex discovery, official version and login status probes, credential store and CODEX_HOME binding. No Desktop process dependency. Windows cache/standalone/npm, macOS application bundle and PATH, Linux PATH and common installation directories. No token handling, no API fallback, no unofficial endpoints.
- `parallellife/paths.py`: Windows continues using LOCALAPPDATA/ParallelLife; macOS uses Library/Application Support and Linux XDG_DATA_HOME.
- `parallellife/state.py`: compatible settings defaults, validation, exact v1 consent hash, and scheduling due logic.
- `parallellife/creative.py`: existing creative nudges, weights, seasonal relevance and anti-starvation rotation; existing Director.md is reused unchanged.

Run `python -m parallellife check-codex` on an owner's workstation to test the installed runtime and persistent sign-in, optionally with `--codex-path /absolute/path/to/codex`. This does not generate an image or change the sign-in. It prints only recognized status and local executable/home paths. No credentials are read by ParallelLife. A Desktop-only in-memory sign-in may not be accessible to an independent CLI.

## Remaining migration packages (issue #19)

1. Complete the shared Codex generation worker: safe staged inputs, immutable consent snapshot, native image capability and strict per-job read isolation, cancellation and timeout, validated image artifact, sanitized errors. Resolve issue #6 before claiming personal image generation works securely. Never weaken the sandbox to unblock the port.
2. Port worker state machine: single per-user lock, atomic settings/history/status, validation, Pillow crop/encode, feedback, archive retention, cancellation, automatic due check. Preserve v1 data and creative metadata; use old fixtures and test parity.
3. System adapters only: native wallpaper setting and primary monitor size; Windows Task Scheduler, macOS LaunchAgent, supported Linux desktop/session scheduler. Linux initially target GNOME and KDE only after smoke verification; unsupported environments fail clearly. No system-wide installation, no administrator requirement.
4. One Tkinter UI: existing preview, gallery, history metadata, settings, consent, generate/cancel and scheduling. Use the same worker on each platform.
5. Switch entrypoints after offline and opt-in real platform acceptance. Remove legacy PowerShell implementations after parity and rollback checks; never run both schedulers at once or migrate/delete personal data automatically.

## Acceptance

Run the manually dispatched Python matrix on Windows, macOS and Linux. Use synthetic fixture binaries and mocked status responses only. Linux tests are not proof of actual Windows/macOS login, image generation, desktop APIs or GUI behavior. Until the remaining packages land, the Python command is a diagnostic/core, not a complete replacement for the existing app. No version bump: no existing user-facing launcher is changed by this package.
