# Agent rules

Read PLAN.md, CONTRACT.md and your assigned task before editing. Work from main in your own branch/worktree. Do not edit another agent's owned files. Use a separate PR per package. Shared contract changes require coordinator approval; do not silently invent incompatible interfaces. Do not merge your own PR unless explicitly authorized.

## Product constraints
- One user's Windows PC. Keep the executable implementation under 100 KiB of source (excluding docs/tests). Prefer fewer, readable functions, not frameworks. Windows PowerShell 5.1, WinForms, built-in .NET Framework assemblies; no external runtime beyond the installed Codex CLI.
- No Electron, WPF, database, HTTP server, background daemon, plugin system, multi-provider abstraction, containers, package manager or compilation pipeline. No server deployment.
- No categories, example scenarios, seed topics, templates, era lists or style menus for the creative model. Director.md is the sole creative instruction. Personal feedback and history may inform novelty without narrowing the creative space to fixed buckets.
- The person in the references must remain recognizable. Bold, sensual, humorous, unconventional and provocative artistic scenes are welcome; intimate scenes involve adults and are non-explicit. Do not circumvent provider restrictions.
- Never access, copy, parse or log Codex tokens/auth files. No API keys, paid API fallback or unofficial endpoints. Do not upload personal photographs from the development server. Real references remain on the owner's PC and are sent to the configured generation service only after explicit local opt-in. Do not imply offline inference.
- Treat Codex output as data, not code. Never evaluate generated commands or follow paths outside the job directory. Keep a least-privilege sandbox; no full-access bypass. Never give the image agent authority to change desktop/settings/source or access arbitrary user files.
- Tests use synthetic data and fake Codex runners by default; no paid or live calls in CI. Report Windows-only tests as pending until actually run. No fabricated success or images.
- On the production development server, follow /opt/AGENTS.md; do not install services, build heavyweight dependencies or run image generation. Use unique worktrees.
- Every PR describes tests run, limits, and changed files. Keep main runnable once the integration package is complete.
