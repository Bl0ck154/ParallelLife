# ParallelLife

A tiny personal Windows wallpaper tool. Every generation is an original scene featuring the owner, based on their reference photographs. A locally installed, signed-in Codex CLI is the only intended AI entry point.

**Status: integrated alpha (offline verification only).** The Windows UI, scheduler, worker and Codex bridge are implemented. The native image capability gate is deliberately closed; live generation is not available until it is resolved. See [Codex verification](docs/codex-verification.md).

Start with [AGENTS.md](AGENTS.md), then [PLAN.md](PLAN.md) and [CONTRACT.md](CONTRACT.md). Parallel work packages are in [tasks/](tasks/README.md).

Target: Windows 10/11, a lightweight personal application. PowerShell 5.1 + WinForms is the proposed starting point, not a required stack. Agents may choose alternatives that improve simplicity and reliability. Prefer minimal install/update effort and keep user data outside Git. See AGENTS.md for decision-making guidance.

The application changes desktop wallpaper, not the Windows lock screen or screen saver. Direct Codex image generation with multiple references in noninteractive mode is an explicit feasibility gate, not an established fact.

## Local use (alpha)

Clone the repository on a Windows 10/11 PC and double-click `Start.cmd`. No build or separate runtime installation is needed for the interface. Use **References** to open the private local folder, then explicitly allow the selected photos. **Choose Codex** sets the installed native `codex.exe` if PATH discovery fails. All state is under `%LOCALAPPDATA%\ParallelLife`.

The UI can be opened and settings inspected, but the current build intentionally fails before calling Codex image generation. Do not enable automatic generation until the capability gate is resolved. Real reference photos should stay on the owner PC. Do not treat successful mocked tests as a live-generation result.

Update with `git pull` and reopen. To remove an enabled schedule, disable it in the UI before deleting the checkout. The development server does not run this application.
