# Parallel work packages

Read ../AGENTS.md, ../PLAN.md, ../CONTRACT.md first. All four agents start now from latest main in separate branches/worktrees. Suggested ownership avoids conflicts; agents may propose improved architecture, filenames, dependencies and interfaces. Coordinate overlapping edits with the lead; use mocks or adapters until other packages merge. Each opens a separate PR; coordinator integrates and does real Windows acceptance.

| Agent | Branch | Task | Suggested files |
|---|---|---|---|
| A | feat/codex-bridge | [A](A-codex.md) | Codex.ps1, tests/Test-A.ps1, docs/codex-verification.md |
| B | feat/generation-worker | [B](B-worker.md) | Generate.ps1, tests/Test-B.ps1 |
| C | feat/windows-integration | [C](C-windows.md) | Wallpaper.ps1, Schedule.ps1, tests/Test-C.ps1 |
| D | feat/minimal-ui | [D](D-ui.md) | App.ps1, Start.cmd, tests/Test-D.ps1 |

Integration is a later task, not a fifth competing agent: review interface adherence, merge, run combined mock suite and real Windows smoke, update README. No merge or deployment by individual agents without owner authorization. Shared contract changes are welcome; the lead coordinates compatibility and integration.
