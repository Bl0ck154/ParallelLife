# ParallelLife

A tiny personal Windows wallpaper tool. Every generation is an original scene featuring the owner, based on their reference photographs. Uses your existing locally installed, signed-in Codex CLI in one hidden, noninteractive generation process. No OmniRoute, remote proxy, local HTTP service, additional login flow or API key. The app itself runs locally; inference still uses the online Codex service.

**Status: integrated alpha (offline verification only).** The Windows UI, scheduler, worker and Codex bridge are implemented. The native Codex image path is implemented; live generation on the owner PC has not yet been verified. See [Codex verification](docs/codex-verification.md).

Start with [AGENTS.md](AGENTS.md), then [PLAN.md](PLAN.md) and [CONTRACT.md](CONTRACT.md). Parallel work packages are in [tasks/](tasks/README.md).

Target: Windows 10/11, a lightweight personal application. PowerShell 5.1 + WinForms is the proposed starting point, not a required stack. Agents may choose alternatives that improve simplicity and reliability. Prefer minimal install/update effort and keep user data outside Git. See AGENTS.md for decision-making guidance.

The application changes desktop wallpaper, not the Windows lock screen or screen saver. Direct Codex image generation with multiple references in noninteractive mode is an explicit feasibility gate, not an established fact.

## Local use (alpha)

Clone the repository on a Windows 10/11 PC and double-click `Start.cmd`. No build or separate runtime installation is needed for the interface. Use **References** to open the private local folder, then explicitly allow the selected photos. The app automatically checks standard npm and local installation directories even when Explorer has an outdated PATH. **Choose Codex** sets the installed native `codex.exe` if PATH discovery fails. All state is under `%LOCALAPPDATA%\ParallelLife`.

Install or update the official Codex CLI (0.163.0 or later), sign in with ChatGPT using `codex login`, and try a manual generation with nonpersonal reference images first. The bridge uses a restricted permission profile and Windows elevated sandbox backend; Codex may need its own sandbox setup. Do not enable automatic generation until a manual run succeeds. Real reference photos should stay on the owner PC. Do not treat successful mocked tests as a live-generation result.

Update with `git pull` and reopen. To remove an enabled schedule, disable it in the UI before deleting the checkout. The development server does not run this application.

For the first generation, place 1–5 JPG/PNG files in References, click Allow references, and click Generate. The status line reports login/version/timeout failures. A successful first manual run is required to establish actual account and sandbox compatibility; CI does not use your account.
