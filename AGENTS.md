# Agent rules

Read PLAN.md, CONTRACT.md and the assigned issue before editing. Work from main in your own branch/worktree. Use a separate PR per package. File ownership is a coordination aid, not a prohibition on improving the design. If a change affects another package or a shared interface, document the proposal in your PR and communicate it to the lead; continue independent work or provide a compatible adapter rather than silently breaking other agents. The lead resolves cross-package decisions and merges.

## How the application gets its AI (settled by the owner, do not redesign)
- ParallelLife uses the Codex already installed on the computer, and nothing else. Users never connect an AI service, sign in, enter a key or create an account in ParallelLife.
- Codex is on the computer: the application just works with it. Codex is not on the computer: the application cannot generate, says so, and offers to install Codex. There is no third state to design for.
- Do not add or propose sign-in buttons, account steps, connection wizards, API keys or other providers. If the installed Codex itself does not work, pass on its message; fixing it is done in Codex, not here.

## Product goals and engineering discretion
- One user's Windows PC. Aim for a lightweight, maintainable app and easy updates. Python + Tkinter + Pillow is the shared implementation; retain only necessary OS adapters. Agents may choose another language, framework, storage, dependency, packaging or scheduling approach when it materially simplifies the product or improves reliability. There is no source-size cap. Explain the tradeoffs, installation/update burden and integration impact in the PR. Prefer the simplest effective solution; do not introduce infrastructure just because it is available. The production server is not the target runtime.
- No fixed subject catalogs, scenario templates, genre quotas or style menus for the creative model. Optional randomized creative, composition and realism nudges may encourage variety without restricting subject matter. Director.md is the starting creative direction; agents may improve it without adding fixed scenario lists. Personal feedback and history may inform novelty without narrowing the creative space to fixed buckets.
- The person in the references must remain recognizable. Bold, humorous, unconventional and provocative artistic scenes are welcome. Glamour, romance and attraction between adults are optional, tasteful and non-explicit, and may concern other fictional adult characters independently of the reference person. Glamour stays off unless the owner enabled it with the hidden setup option; do not offer it in the interface or README. Visible text is never required; if present, it must be English. Do not circumvent provider restrictions.
- Never access, copy, parse or log Codex tokens/auth files. No API keys, paid API fallback or unofficial endpoints. Do not upload personal photographs from the development server. Real references remain on the owner's PC and are sent to the configured generation service only after explicit local opt-in. Do not imply offline inference.
- Treat Codex output as data, not code. Never evaluate generated commands or follow paths outside the job directory. Keep a least-privilege sandbox; no full-access bypass. Never give the image agent authority to change desktop/settings/source or access arbitrary user files.
- Tests use synthetic data and fake Codex runners by default; no paid or live calls in CI. Report Windows-only tests as pending until actually run. No fabricated success or images.
- On the production development server, follow /opt/AGENTS.md; do not install services, build heavyweight dependencies or run image generation. Use unique worktrees.
- Every PR describes tests run, limitations, changed files, and any alternative architectural decisions. Keep main runnable once the integration package is complete.

## Application versions
- VERSION is the single source of the displayed application version (MAJOR.MINOR.PATCH). Bump it for user-facing releases: patch for fixes, minor for new features, major for incompatible changes. Do not duplicate the version in the UI or change the settings schema solely to bump it. The release tag, when created, must match VERSION.


## Windows installer
- One application, two ways to get it: `ParallelLife-Setup.exe` for ordinary users and a Git checkout for development. Both run the same source; do not fork the code or freeze it into an executable.
- `installer/build.py` stages the source with a trimmed copy of Python and Pillow; `installer/ParallelLife.iss` packs it. Keep it small: justify any new runtime dependency.
- Publishing a release whose tag matches VERSION builds, checks (`installer/check.ps1`: install, update, uninstall) and attaches the installer. Installed copies update only from releases, so a user-facing fix needs a version and a release.

## CI budget and public repository
- Ordinary Python PRs run only the standard Ubuntu job, with path filtering and cancellation of superseded runs. Run local offline tests before pushing; batch related changes rather than triggering CI per small edit.
- Dispatch Python portable core (offline) with full=true before merging release/OS-specific changes; Windows/macOS evidence must be from the exact tested head. Screenshots are opt-in. Windows scheduler mocks run in the portable Python test suite; do not retain superseded application workflows.
- Use only standard GitHub-hosted runners. Never run public PR code on the production server or a privileged self-hosted runner. Keep workflow permissions read-only (the only exception is the release-only job that attaches the installer and runs no repository code), do not persist checkout credentials, and use pull_request (not pull_request_target) for untrusted code. Never publish personal data, tokens, private paths or raw diagnostic logs.
