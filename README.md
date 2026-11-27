# ParallelLife

A tiny personal Windows wallpaper tool. Every generation is an original scene featuring the owner, based on their reference photographs. A locally installed, signed-in Codex CLI is the only intended AI entry point.

**Status: planning only.** No application or live generation has been implemented or verified.

Start with [AGENTS.md](AGENTS.md), then [PLAN.md](PLAN.md) and [CONTRACT.md](CONTRACT.md). Parallel work packages are in [tasks/](tasks/README.md).

Target: Windows 10/11, built-in Windows PowerShell 5.1 + WinForms, no compilation, no installer, no persistent service, no paid API integration. User data is outside Git. Updating should be as simple as pulling the repository and reopening the application.

The application changes desktop wallpaper, not the Windows lock screen or screen saver. Direct Codex image generation with multiple references in noninteractive mode is an explicit feasibility gate, not an established fact.
