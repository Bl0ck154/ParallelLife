# Codex feasibility gate — Agent A

Status: **BLOCKED for live reference generation**. The bridge and offline mock
interface are implemented; the production gate deliberately fails before
starting any generation or submitting a photo. No configuration switch bypasses it.

## Observations (2026-11-27)

- Server executable: official Codex CLI 0.163.0, installed at
  /opt/codex-cli/node_modules/.bin/codex. Ran only --version, exec --help and
  features list. No image generation, sign-in or credential inspection.
- Help confirms noninteractive exec, --image FILE... (multiple attachments),
  --cd, --skip-git-repo-check, --ephemeral, --output-schema and
  --output-last-message. The image_generation feature is stable and enabled
  by default in this build. This is separate from attaching an input image.
- The built-in image tool is a native image backend, not the sample Python API
  fallback. Its availability also depends on the configured provider and
  account. The installed server version says nothing about the owner's Windows
  version, account entitlements or image quota.
- The upstream tagged source saves images under a generated_images directory
  rooted in a tool-selected save root (normally CODEX_HOME). No supported
  per-image destination flag was found in exec help. The upstream imagegen
  skill documents copying the output to the project; the bridge cannot follow
  model-returned paths outside the job or grant arbitrary shell file access.
- More importantly, in the tagged native image tool, image_url reads a supplied
  absolute path through environment.fs().read_file(..., Default::default()).
  That code is not itself a proof of job-only reads; shell read-only/workspace
  sandbox flags alone are not proof that the native tool enforces the same
  limits. Do not rely on prompt instructions for this boundary.
- Neither quota, actual output on the Windows PC, secure path access,
  cancellation of a real generation, nor image identity was verified.

Official references:
- [Codex CLI](https://developers.openai.com/codex/)
- [Security and sandboxing](https://developers.openai.com/codex/security)
- [v0.163.0 native image tool](https://github.com/openai/codex/blob/rust-v0.163.0/codex-rs/ext/image-generation/src/tool.rs)
- [v0.163.0 output path](https://github.com/openai/codex/blob/rust-v0.163.0/codex-rs/ext/image-generation/src/artifact.rs)
- [Official image generation skill](https://github.com/openai/codex/blob/main/codex-rs/skills/src/assets/samples/imagegen/SKILL.md)

## Bridge

Codex.ps1 implements the frozen function and validates 1–5 staged reference
paths, rejects stale outputs/reparse points, passes Director.md unchanged,
dimensions and history in UTF-8 stdin, and accepts only a fixed job-local
wallpaper.png and bounded result.json with imageFile and concept. The worker
must still decode/validate the raster and enforce consent before invoking A.
The bridge does not persist raw prompts or CLI diagnostic streams; returned errors are sanitized.

A candidate CLI argument builder is present for offline mock tests, not a
claim that it produces an image. It uses read-only sandbox, approval never,
disables shell/unified exec/apps/hooks/web search, ignores user configuration
and rules, sets the native image feature, and passes repeated --image arguments.
The final metadata goes to --output-last-message. With the native save path
unresolved this cannot yet meet the job-local output requirement; the gate
is before process launch. Do not remove it merely to make the smoke green.
Native codex.exe is resolved from an explicit path or PATH (including the
usual official npm package layout); other shims require the actual exe path.

## Tests

Run on Windows from any directory:

    powershell.exe -NoProfile -File tests/Test-A.ps1

Tests replace the capability gate and subprocess with fake functions only
within the test scope, check the unchanged real gate first, then exercise the
production process runner with a synthetic PowerShell child. They do not call
Codex, access personal data, use a network, or modify desktop settings.
The fake image bytes are deliberately not a decodable raster (worker B owns
image decoding). Actual results, 2026-11-27:

- PowerShell 7.5.4 Linux (temporary official portable executable): both scripts
  parsed successfully; argument quoting and full portable Test-A passed.
- Portable Test-A covers fake runner argument construction, validation of
  references and results, stale output, failure propagation, synthetic link
  rejection, Unicode/spaces, UTF-8 stdin, nonzero child exit, and simultaneous
  stdout/stderr draining using a synthetic PowerShell subprocess. The local
  path helper is mocked only on Linux.
- Windows PowerShell 5.1 path handling, real process-tree cancellation and
  timeout cleanup remain pending; no accessible Windows host. Linux checks
  do not prove Windows operation or real image generation.
- No real generation, API charge, personal photo upload, service installation
  or desktop change occurred. The temporary portable runtime was removed.
- git diff --check: clean.

## Required owner-PC acceptance

1. Confirm actual CLI version, help, image_generation feature and official
   signed-in provider. Do not read auth files, use an API key, or change auth.
2. Establish documented job-only native image read/write isolation, including
   the ability to write a generated image in the job directory without granting
   arbitrary local access or moving/reading an untrusted external path.
   Verify safe denial using synthetic files only; check output and subprocess
   lifetime on Windows. If impossible, stop and report; no unofficial fallback.
3. Only with explicit owner permission, run one synthetic reference generation
   with the supported flags and observe actual path, native tool behavior,
   quota/timeout outcome. A synthetic success does not authorize personal
   references.
4. Only after the gate is resolved in a reviewed change and the owner explicitly
   consents, run a personal reference smoke locally, validate identity and
   wallpaper application with the coordinator. Never send real photos from the
   development server.

No shared contract or other agent-owned file was edited.
