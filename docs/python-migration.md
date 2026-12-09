# One Python application for Windows, macOS and Linux

**Current status (0.5.0 candidate):** Windows already uses the shared Python interface with the existing PowerShell generation worker. Installation, first-run photo import, scheduler inspection/repair, unattended updates and dependency preparation are implemented. The native Python worker now has prepared-image queue parity, interrupted output recovery, bounded transport retries and same-session artifact recovery. It remains inactive until the native isolation and actual desktop cutover acceptance in [codex-verification.md](codex-verification.md). Historical package descriptions below explain the migration sequence, not the current Windows UI's capabilities.

The owner selected a portable architecture. Replace the Windows-only PowerShell/WinForms application incrementally, not with three applications. Python 3.12+ is the shared runtime; Tkinter and Pillow are proposed for the shared UI and raster pipeline. They are not dependencies of this initial core package. Existing Windows launchers remain unchanged until feature parity is tested.

## Package 1 — shared core (this PR)

- `parallellife/runtime.py`: installed Codex discovery, official version and login status probes, credential store and CODEX_HOME binding. No Desktop process dependency. Windows cache/standalone/npm, macOS application bundle and PATH, Linux PATH and common installation directories. No token handling, no API fallback, no unofficial endpoints.
- `parallellife/paths.py`: Windows continues using LOCALAPPDATA/ParallelLife; macOS uses Library/Application Support and Linux XDG_DATA_HOME.
- `parallellife/state.py`: compatible settings defaults, validation, exact v1 consent hash, and scheduling due logic.
- `parallellife/creative.py`: existing creative nudges, weights, seasonal relevance and anti-starvation rotation; existing Director.md is reused unchanged.

Run `python -m parallellife check-codex` on an owner's workstation to test the installed runtime and persistent sign-in, optionally with `--codex-path /absolute/path/to/codex`. This does not generate an image or change the sign-in. It prints only recognized status and local executable/home paths. No credentials are read by ParallelLife. A Desktop-only in-memory sign-in may not be accessible to an independent CLI.

## Package 2 — shared worker and native protocol (stacked PR)

- `bridge.py` prepares restricted candidate CLI arguments and structured output, drains owned subprocess streams, handles timeout/cancellation, validates thread identity and retrieves exactly one fresh native image from that thread. The protocol is exercised with a fake runner only. The public live generation entrypoint is deliberately closed pending #6; no setting or environment bypass.
- `worker.py` stages and decodes the consented references, verifies the fingerprint of the actual staged bytes, locks manual/scheduled/feedback jobs, retains old schema and metadata, crops without enlargement via Pillow, atomically writes state, keeps favorites and preserves the previous wallpaper/history on failures before application. Wallpaper and display are injected adapters.
- `requirements.txt` adds Pillow. No changes to the existing Windows launcher. Do not start the Python worker against the same data root concurrently with legacy PowerShell; their lock mechanisms differ. The Windows cutover reuses the same task and coordinates with the legacy worker mutex; it does not install a second task.

## Package 3 — desktop adapters (stacked PR)

- `desktop.py` selects native display and wallpaper operations. Windows uses the physical primary display mode and the desktop SPI API, with restoration of the previous wallpaper and style on failure. macOS uses CoreGraphics display mode and an argv-based System Events script for desktop 1. GNOME Linux uses xrandr on X11 or typed Mutter DisplayConfig D-Bus on Wayland; light/dark wallpaper settings are restored on failure. KDE and other Linux desktops fail clearly pending adapters.
- Only the existing desktop user is affected; no lock-screen changes or admin requirement. macOS may require Automation permission. Actual OS calls and multi-display behavior still need real acceptance; CI uses mocks. The existing Windows launcher remains unchanged.

## Package 4 — scheduling adapters (stacked PR)

All native schedulers call the same `python -m parallellife worker` entrypoint and use the shared due check to avoid backlog. The Windows adapter uses the existing current-interactive-user ParallelLife task. After native acceptance, its action is replaced in place by the Python command; no second task is registered and the previous task is not deleted before registration. The same scheduler functions inspect, repair, enable and disable it. The shared per-user Windows mutex coordinates any worker still running during cutover. macOS uses a user LaunchAgent; GNOME Linux uses systemd user units bound to the graphical session. The installation helpers refuse unmanaged entries and attempt rollback on failure. All intervals use hourly checks with the worker owning due time (local clock for daily schedules), so a failed daily generation is retried rather than waiting until tomorrow. These are currently adapter implementations tested with synthetic commands; the worker entrypoint and scheduler activation remain closed until the live and legacy cutover gates pass. No actual tasks are installed by tests.

## Package 5 — one Tkinter interface (stacked PR)

Run from the checkout with Python 3.12+, Tkinter (on Debian/Ubuntu, the distribution's matching python3-tk package may be needed) and `python -m pip install -r requirements.txt`:

```
python -m parallellife ui
```

The preview reads the existing settings/history/gallery, displays images and generation details, exports a copy outside managed data, and checks the installed Codex login in a background thread. It never writes legacy state or launches a generation/scheduler while the engineering activation gate is closed. Generate/cancel, feedback, consent and schedule handlers use the same Python worker and platform adapters; they remain disabled before cutover. The CLI worker and actual native protocol share the same gate, which is not an environment variable or a user setting. Linux CI constructs the real Tk windows using isolated synthetic data; Windows/macOS CI verifies imports and portable tests, not actual desktop behavior.

## Owner workstation diagnostics

After updating the checkout, run:

```
python -m pip install -r requirements.txt
python -m parallellife doctor
```

On Windows use `py -3.12` instead of `python` if needed. The report lists tried executables, sanitized login outcomes, chosen store and required CLI flags. It uses no generation quota. Current Windows discovery includes the registered OpenAI.Codex Microsoft Store package via Get-AppxPackage, CODEX_CLI_PATH, existing cache and standalone installations. It never changes WindowsApps permissions or copies credentials.

Only on your own workstation, if you explicitly agree to one online synthetic image attempt:

```
python -m parallellife smoke-codex --confirm-quota
```

This creates a temporary geometric PNG and invokes the restricted native protocol once. It does not read the user's reference folder, install wallpaper, or enable the Python worker. It may consume existing Codex quota. A successful result verifies native artifact delivery only, not unrelated-file denial. The original generated image remains in Codex's own artifact storage. Do not send auth.json, raw CLI logs, or tokens. The JSON report is sufficient for initial troubleshooting. A real per-platform sandbox denial test and legacy scheduler cutover are still required before activation (#6).

## Package 6 — Python becomes the default launcher

Version 0.2.0 is a **preview**, not a production-ready release. The normal Windows Start.vbs / Start.cmd launch Python (without a persistent console); python -m parallellife with no arguments opens the same UI on other operating systems. StartLegacy.vbs is an explicit temporary rollback only. The GUI automatically checks existing sign-in at startup and after runtime changes, displays the result in the main window, and offers copyable sanitized reports and an opt-in synthetic image attempt. Existing data remains read-only in preview.

The official tagged Codex native image tool supports `num_last_images_to_include` (1–5): [source](https://github.com/openai/codex/blob/rust-v0.163.0/codex-rs/ext/image-generation/src/tool.rs). The bridge uses a fresh ephemeral session, attaches only the consented staged references via CLI --image, and requests that count rather than handing local filesystem paths to the model. This reduces the legitimate need for file reads; it does not prove that the tool cannot request arbitrary paths. The restrictive permission profile and personal-generation gate remain binding.

## Remaining migration packages (issue #19)

1. Verify native Codex capability and strict per-job read isolation on real owner-approved synthetic fixtures (issue #6), then wire the existing official runtime selection into the tested native protocol. Never weaken the sandbox to unblock the port.
2. Verify worker parity on all three platforms, including crash/recovery and cutover.
3. Verify native desktop and scheduling operations on real sessions; KDE support remains pending. No system-wide installation, no administrator requirement.
4. Verify Tkinter UI feature parity, real platform rendering and lifecycle with activation-ready worker.
5. Switch entrypoints after offline and opt-in real platform acceptance. Remove legacy PowerShell implementations after parity and rollback checks; never run both schedulers at once or migrate/delete personal data automatically.

## Acceptance

Run the manually dispatched Python matrix on Windows, macOS and Linux. Use synthetic fixture binaries and mocked status responses only. Linux tests are not proof of actual Windows/macOS login, image generation, desktop APIs or GUI behavior. Until the remaining packages land, the Python command is a diagnostic/core, not a complete replacement for the existing app. No version bump: no existing user-facing launcher is changed by this package.


## 0.3.0 — Repository updates

The one-window interface includes an Updates page, current version in its header and a short update status in its shared footer. Checks are automatic and non-generating; installation is a fast-forward to the verified official main revision, with idle-time installation and restart enabled by default starting with 0.3.1; an explicit opt-out is persisted. Existing Git credentials are reused noninteractively; no application credential storage. The updater refuses dirty/diverged checkouts; ignored local files are protected from overwrite. In 0.5.0, dependency changes are prepared separately and the target UI import is checked before advancing the checkout. It coordinates with the legacy Windows worker's mutex and the active Python worker lock. It does not activate personal generation or modify legacy settings.

CI uses local synthetic Git repositories, actual fast-forward operations, and mocked UI check/install/restart. Windows also exercises the real legacy mutex and console-free launch. Real GitHub access and the user's existing credential helper remain owner-workstation acceptance.
