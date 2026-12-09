# ParallelLife implementation

Generate personalized wallpaper using one to five local reference photos through the existing signed-in official Codex CLI. AI freely selects creative subjects, scenes and styles; use history, feedback and optional creative nudges to encourage variety without fixed subject catalogs. Preserve recognizable identity and desktop readability. No paid API, server, background daemon or second account.

One Python application (Tkinter/Pillow) owns UI, runtime discovery, native image protocol, generation, prepared images, history, feedback, scheduling decisions and updates. Native OS adapters apply wallpaper and register user-level tasks. Windows uses the existing ParallelLife task; macOS LaunchAgent and GNOME systemd user timer call the same worker.

Keep consent, local data and existing history compatible. No generated commands are executed; use the official CLI's scoped permissions. Only explicitly selected and consented staged reference photos are supplied. No credential reads. A valid completed image is never discarded just because the final description is missing; preserve recoverable results and retry only bounded temporary failures.

Install without manual Git commands on Windows using Setup.cmd; reuse the current Python environment and existing Codex sign-in. Automatic updates use the same Git updater whether the window is open or closed. No unrelated code, new feature flags or legacy implementations.

Verify with synthetic offline tests on hosted Windows/Linux/macOS. Real workstation generation, desktop application and task behavior are observed separately without making the optional diagnostic a prerequisite. Report untested real behavior honestly.
