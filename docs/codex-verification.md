# Codex native generation — verification

**Native path implemented; live Windows acceptance pending.**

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

## Implementation

- Official Codex CLI 0.163.0 or newer; existing ChatGPT sign-in stays in Codex. Local version and login-status checks reject unsupported versions or non-ChatGPT login. No credentials are read by the application.
- The CLI's JSONL thread.started event identifies the new session. Native artifacts are stored under CODEX_HOME/generated_images/<thread-id>/<call-id>.png (the default CODEX_HOME on Windows is the user profile's .codex directory). The app copies one fresh PNG from exactly that session, validates it independently, and leaves original Codex files untouched. No model-selected paths or global artifact scan.
- Restricted job-read permission profile, Windows elevated sandbox backend, approval never, no shell or apps, no paid API fallback. Native image output is saved by Codex itself. The tagged upstream extension_sandbox.rs exercises restricted reads; actual Windows sandbox support and image output still need owner-PC acceptance.
- Run tests/Test-A.ps1 and tests/Test-Integration.ps1 with synthetic CLI/process fixtures. No live generation in CI.
- First live test: official signed-in CLI, synthetic nonpersonal reference files, manual generation. Verify image output and restricted read behavior before using personal photos. If sandbox setup or account eligibility fails, diagnose rather than weakening permissions.

The earlier unconditional bridge gate is replaced by local preflight and narrow invocation. Real Windows acceptance is not established by offline tests.

The final structured response contains only the creative concept. The application locates the image using the machine-generated thread ID, not a filename proposed by the model. The exact staged reference paths are provided to the native image tool. The supported direct Sign in with ChatGPT API does not currently expose image generation (https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations); use the installed CLI rather than reimplementing its authentication.

## Desktop sign-in discovery (2026-11-29)

Auto-detection enumerates native Desktop runtimes under the per-user OpenAI/Codex/bin installation cache and standalone CLI candidates, independent of running processes. It skips unsupported or unavailable candidates and stops on a confirmed non-ChatGPT login instead of silently switching accounts. Explicit executable selection still wins. The official login status command checks auto, file and keyring stores in order only while the result is Not logged in. Generation pins the successful store, with the same explicitly resolved CODEX_HOME (process, then persisted Windows user setting, then default profile). A known non-ChatGPT login or probe failure stops; no credential files are read, no login is initiated, and no credentials are copied. The Desktop account may be in-memory only or use a different home; a real Windows acceptance check is still required.
