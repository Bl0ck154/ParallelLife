# ParallelLife interfaces

## Local data
Use %LOCALAPPDATA%/ParallelLife on Windows, Library/Application Support/ParallelLife on macOS and XDG_DATA_HOME/ParallelLife on Linux. Preserve the existing schemaVersion 1 settings: codexPath, referenceConsent, consentFingerprint, autoEnabled, intervalHours (6/12/24/168), dailyTime, maxHistory, creativeFreedom and prefetchCount. Defaults are in state.py. Consent matches the SHA256 of sorted uppercase reference file hashes joined by LF; verify the exact staged bytes before upload.

- references/: one to five JPG/JPEG/PNG files.
- jobs/<GUID>/: transient staged inputs and outputs, cleaned when safe.
- queue/: prepared images and compatible metadata, recover interrupted commits.
- wallpapers/: validated archive images named by UTC generation time plus GUID (`YYYY-MM-DD_HH-MM-SSZ_GUID.jpg`); legacy GUID-only JPG/PNG names remain valid. The prepared filename is persisted before archive publication and reused during recovery.
- history.json: successful wallpaper records (id, createdUtc, concept, imageFile, favorite, rating, width, height; optional creativeRotation and generation details).
- status.json: jobId, state, message, updatedUtc, wallpaperFile. States idle/running/succeeded/failed/cancelled. No raw CLI logs or credentials.

The UI owns settings; generation and short feedback transactions share the existing exclusive worker lock for history writes. Feedback changes only rating/favorite metadata, never generation status or queue; unpinning does not prune until the next successful installation. Atomic state writes; retain current and favorite records. Cancel only the requested job with its cancel.request marker. Never delete outside managed paths.

## Shared entrypoints
python -m parallellife opens the UI. The worker accepts --mode manual|scheduled|feedback, --data-root, optional --job-id, and feedback --feedback-id/--rating. Exit 0 success/legitimate skip, 1 failure, 2 cancellation. Scheduled work respects saved due times, avoids backlog and checks for updates after the worker finishes. Manual and scheduled jobs use the same process lock. Desktop and scheduler adapters are platform-specific, not alternate worker implementations.

The Codex bridge attaches staged files to a fresh session; its machine-generated session identity determines the output. Return a validated image and concept/imagePrompt/style metadata (a safe description if absent). Recover valid fields independently from final JSON and structured CLI messages. Planned prompt/style, when available, are stored separately from reported actual metadata; measured image statistics are not a claimed artistic style. Never follow model-supplied local paths or run generated commands. Use the existing official runtime and standard sandbox. Optional diagnostics do not enable or disable generation.

Windows scheduler uses the existing current-user ParallelLife task, hourly checks and logon catch-up, no admin or wake, and one active instance. Preserve settings/history during action migration. macOS and GNOME use native user scheduling. No new resident process.

## Verification
Synthetic data and fake Codex runners only in automatic CI; no real desktop mutations or personal uploads. Hosted portable matrix tests the shared worker, UI, runtime, update and scheduler behavior. Report actual live test coverage separately.
