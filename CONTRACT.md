# Provisional integration interfaces v1

> Architecture update: the primary implementation is now Python + Tkinter + Pillow on Windows, macOS and GNOME Linux. See [Python migration](docs/python-migration.md) and README for the current entrypoints and acceptance gates. PowerShell interfaces below describe the retained legacy rollback and storage contract, not the target architecture. Preserve the data, consent and isolation invariants.


This is a suggested integration baseline, not a frozen architecture. Agents can implement compatible mocks now, propose changes, or use another stack. Describe any incompatible change and migration/adapter in your PR; the lead coordinates with affected agents before integration. PowerShell syntax below describes the initial proposal, not a compulsory implementation. Defaults, filenames, data structures, limits and signatures may be revised when justified. Preserve consent, privacy, truthful verification and safe failure behavior.

## Storage
Base = Join-Path $env:LOCALAPPDATA 'ParallelLife'. Repo contains source only.
- settings.json: UTF-8 JSON object; defaults when missing:
  {"schemaVersion":1,"codexPath":"","referenceConsent":false,"consentFingerprint":"","autoEnabled":false,"intervalHours":24,"dailyTime":"09:00","maxHistory":100,"creativeFreedom":true}
- references/: 1–5 JPG/JPEG/PNG files. Fingerprint is SHA256 of sorted file SHA256 hashes joined by LF; consent invalid if fingerprint changes. No files outside this folder included. No reparse points.
- wallpapers/: validated final images named by GUID job ID (jpg or png).
- jobs/<GUID>/: transient inputs/output, cleared after completion when safe.
- history.json: JSON array of records {id,createdUtc,concept,imageFile,favorite,rating,width,height}; rating is null, "like", or "dislike". imageFile is relative to wallpapers/ only. createdUtc is ISO 8601 UTC. Only worker writes history; UI feedback uses worker -Feedback mode. Optional creativeRotation contains selected (creative, presence, season, detail IDs) and misses (consecutive successful generations since each choice, including free choices). The newest successful record carries the state across restarts and archive retention. Older records without it remain valid; no historical choices are guessed. New records may include generation (creativeMode,presenceMode,directorPrompt,directorVersion,reportedImagePrompt,generationSeconds,referenceCount,displayWidth,displayHeight). No raw CLI logs, reference paths or credentials; older records without metadata remain valid.
- status.json: atomic JSON {jobId,state,message,updatedUtc,wallpaperFile}; state is idle/running/succeeded/failed/cancelled. No secrets or raw prompts. Single worker owns status.
- logs/: minimal sanitized diagnostics, bounded retention.

The worker derives all these paths from -DataRoot; scheduled and UI callers pass the same root. Settings are written atomically by UI; worker reads a snapshot and never writes settings. Missing/malformed settings fail safely or use documented defaults only if absent. Personal files and runtime state never committed.

## A: Codex.ps1
Script defines function Invoke-ParallelCodex with named parameters:
- JobDir (absolute), DirectorText (string), References (string[] of validated staged paths inside JobDir), HistoryJson (string), Width (int), Height (int), CodexPath (string, empty = PATH), TimeoutSeconds (int, default 600).
- No other side effects except job-local output. Only official installed CLI, no credentials handling, no external fallback.
- Return one PSCustomObject with ImagePath (absolute path under JobDir), Concept (nonempty string max 600 chars), and optional ImagePrompt (model-reported creative scene prompt or null, max 4000 chars; not independently verified). Throw terminating error on failure; no partial success. If CLI cannot produce image, throw actionable error. Worker revalidates everything.
- The worker may request a one-image generation. No extra invocation to plan separate themes. Cancellation of worker via job-local cancel.request marker; bridge polls while process runs and terminates only its owned subprocess tree. Timeout bounded. No arbitrary command evaluation.
- Write bridge tests with fake runner, no real calls by default.

## C: Wallpaper.ps1 / Schedule.ps1
Wallpaper.ps1 defines:
- Get-ParallelDisplaySize -> object Width, Height (positive ints from primary display).
- Set-ParallelWallpaper -Path <absolute validated image> -> no output on success, throws otherwise. Use native desktop API, do not change lock screen. Avoid unrelated registry changes; restore prior style on failure.
Schedule.ps1 defines:
- Set-ParallelSchedule -DataRoot <absolute> -Enabled <bool> -IntervalHours <int> -DailyTime <HH:mm> -WorkerPath <absolute path to Generate.ps1>. Allowed intervals 6/12/24/168. Creates/updates only task named ParallelLife for current user, using interactive token and no admin. Disable removes only that task. Scheduled action uses Generate.ps1 -Mode Scheduled -DataRoot. Use logon trigger/catch-up and ignore parallel instance. Worker also checks due time.
- Tests must mock task registration / wallpaper application by default; no global PC changes in automated tests.

## B: Generate.ps1
Entry parameters:
- -Mode Manual|Scheduled|Feedback (default Manual)
- -DataRoot <absolute path, defaults to LOCALAPPDATA/ParallelLife>
- -JobId <GUID string, optional for Manual; generate if absent>
- -FeedbackId <GUID> -Rating like|dislike|clear|favorite|unfavorite (required only for Feedback)
Uses dot-sourced Codex.ps1 and Wallpaper.ps1. Handle settings/consent, reference staging, lock, last-success/due calculation, history/status, bounded retention, image validation/ratio crop and apply. Scheduling skips if not due or automation disabled; skip returns exit 0 without changing status. Feedback is an atomic history update under same mutex and does not generate. Exit 0 success/legitimate skip; 1 error; 2 cancelled. Manual and scheduled work share mutex; manual busy reports without overwriting running job status. Cancellation request = jobs/<jobId>/cancel.request; never kill unrelated processes. Date/time interval logic uses UTC durations, daily time in local timezone, at most one catch-up (no backlog). History has only successful wallpaper installations. Check reference consent before any upload, no fallback to nonpersonal generation in normal use.

## D: App.ps1 / Start.cmd
Launch Windows Forms via Windows PowerShell 5.1 -STA -NoProfile; Start.cmd resolves script directory and handles execution policy without weakening machine policy. UI owns settings, consent UI and launching workers. Uses Generate.ps1 as subprocess, reads status/history, calls Schedule.ps1. No UI blocking on generation. Preview current saved wallpaper; feedback via -Mode Feedback; cancel writes marker only for its own job. No independent history writes, no second generation implementation. Open existing local folders only. Settings/consent edits cannot modify files staged in an active job; reference changes revoke consent before future runs.

## Tests
Suggested test paths are tests/Test-A.ps1 through Test-D.ps1. Choose an appropriate lightweight testing approach for your implementation. Mock bridge and Windows APIs; no network, task creation or desktop modification by default. Integration owner adds tests/Test-Integration.ps1 after packages merge. Report actual executed tests and environment.
