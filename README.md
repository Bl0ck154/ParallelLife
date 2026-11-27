# ParallelLife

A tiny personal Windows wallpaper tool. Every generation is an original scene featuring the owner, based on their reference photographs. A locally installed, signed-in Codex CLI is the only intended AI entry point.

**Status: planning only.** No application or live generation has been implemented or verified.

Start with [AGENTS.md](AGENTS.md), then [PLAN.md](PLAN.md) and [CONTRACT.md](CONTRACT.md). Parallel work packages are in [tasks/](tasks/README.md).

Target: Windows 10/11, a lightweight personal application. PowerShell 5.1 + WinForms is the proposed starting point, not a required stack. Agents may choose alternatives that improve simplicity and reliability. Prefer minimal install/update effort and keep user data outside Git. See AGENTS.md for decision-making guidance.

The application changes desktop wallpaper, not the Windows lock screen or screen saver. Direct Codex image generation with multiple references in noninteractive mode is an explicit feasibility gate, not an established fact.
