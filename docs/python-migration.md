# Python desktop application

Version 0.5.0 consolidates the old Windows-only application into one Python + Tkinter + Pillow implementation for Windows, macOS and GNOME Linux.

- The UI and native schedulers use the same worker entrypoint: python -m parallellife worker.
- Existing Windows data and consent fingerprints are unchanged. Windows uses the existing ParallelLife task and the original per-user mutex; on other platforms the worker and updater use a shared file lock.
- The Windows task is repaired in place when the UI opens. The previous windowless scheduled entrypoint forwards its installed command to Python until it is repaired. No second application or worker is installed.
- Installation, reference import, sign-in diagnostics, prepared images, history recovery and unattended updates share the same implementation across platforms.
- Updates prepare changed Python dependencies separately and verify the new source before advancing the Git revision.

Generation is active without a preview flag or mandatory diagnostic. Ordinary consent and the installed Codex CLI's own permissions remain in effect. Actual workstation behavior still needs to be observed; offline tests are not a claim of live acceptance. See [Codex verification](codex-verification.md).
