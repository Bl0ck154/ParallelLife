# ParallelLife

Personal AI-generated desktop wallpapers for Windows. Give ParallelLife a few reference photos of yourself and it invents a new scene, generates the image and sets it as your wallpaper.

**Status: alpha.** The version is shown in the window title and stored in [VERSION](VERSION). Windows integration tests pass; the existing sandbox-profile assertion remains unresolved. Live generation with a signed-in Codex account needs independent verification ([details](docs/codex-verification.md)).

## Features

- Original scenes based on 1 to 5 reference photos, with no predefined themes.
- Automatic wallpaper sizing for the primary display.
- Manual generation or an optional Windows Task Scheduler schedule.
- Gallery with image previews, concepts, saved creative instructions and the image prompt reported by Codex; favorites and feedback guide future generations.
- Local application and storage; image generation uses the online Codex service through the installed, signed-in CLI. No additional proxy or API key is required.

## Getting started

Requirements: Windows 10 or 11, Windows PowerShell 5.1 (included in Windows), and the [official Codex CLI](https://github.com/openai/codex) version 0.163.0 or later, signed in with ChatGPT.

1. [Download the repository ZIP](https://github.com/Bl0ck154/ParallelLife/archive/refs/heads/main.zip) (requires repository access), or clone it:
   ```powershell
   git clone https://github.com/Bl0ck154/ParallelLife.git
   cd ParallelLife
   .\Start.cmd
   ```
2. If using the ZIP, extract it and double-click `Start.cmd`.
3. Check that the app reports **Codex found**. Auto-detection finds installed Codex Desktop runtimes in their per-user installation cache and standalone CLI candidates. Desktop does not need to be running. Generation selects a compatible candidate with existing ChatGPT sign-in; an explicit selection is never silently replaced. **Use PATH** resets a manually selected executable to auto-detection. **Choose Codex** still overrides this selection.
4. Open **References** and add 1 to 5 JPG, JPEG or PNG files. Click **Allow references** to permit sending those photos to the generation service.
5. Click **Generate**. Test with nonpersonal images first. Enable the schedule only after a successful manual generation.

No compilation is needed. Existing ChatGPT sign-in is checked by the selected official executable, without reading credentials. If Desktop is signed in but ParallelLife is not, reset a manually selected path to auto-detection and check that both use the same `CODEX_HOME`. In-memory-only sessions cannot be reused by an independent CLI process. Only if no existing persistent login is available, sign in through the selected official Codex executable. Some installations may also require the official Windows sandbox setup. The status area reports common generation failures.

## Automatic generation

Choose an interval (6, 12, 24 or 168 hours), enable automatic generation and save the schedule. Windows runs the worker when the current user is signed in. Missed runs can be picked up later; the app does not keep a background service running or wake the PC.

## Storage and privacy

Settings, reference photos, history and the wallpaper gallery live under `%LOCALAPPDATA%\ParallelLife`, outside the repository. Changing reference photos requires renewed consent. ParallelLife does not read or copy Codex credentials. Generated originals are also retained by Codex in its own artifact directory. Gallery opens saved images and their local history details. Save copy opens the Windows Pictures folder by default; exports are independent of archive retention. Existing reference and wallpaper folders stay in place. New history entries store the actual creative instructions, selected nudges, duration and the image prompt reported by Codex if available. The reported prompt is not independently verified; older images have no recorded prompt. No raw CLI logs or reference paths are added to history.

## Updating

Close the app, run `git pull` in the checkout and launch `Start.cmd` again. The title shows the installed version. The bundled Windows icon is `assets/ParallelLife.ico`; no installer or new runtime dependencies are required. For a ZIP installation, download and extract the updated source to the same location with the app closed. Disable the schedule before moving or deleting the application directory.

## Development

The application uses PowerShell 5.1, WinForms and native Windows APIs.

| File | Responsibility |
| --- | --- |
| `App.ps1` | User interface and settings |
| `Generate.ps1` | Generation workflow, history and retention |
| `Codex.ps1` | Local Codex CLI integration |
| `Wallpaper.ps1` | Image sizing and desktop wallpaper |
| `Schedule.ps1` | Windows Task Scheduler integration |
| `Director.md` | Creative instructions |

[Agent instructions](AGENTS.md) · [Architecture plan](PLAN.md) · [Integration contract](CONTRACT.md) · [Tests](tests/) · [Windows CI](https://github.com/Bl0ck154/ParallelLife/actions/workflows/windows-offline.yml)

Tests use synthetic data and mocked model calls. No live generation runs in CI.
