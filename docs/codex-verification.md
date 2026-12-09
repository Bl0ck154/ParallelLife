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

## Current implementation (0.5.0 candidate, 2026-12-09)

- The Windows UI currently calls the existing PowerShell worker. Its restricted-profile assertion in `tests/Test-A.ps1` fails because commit `76d76a4` removed the profile from `Codex.ps1`. This is a known unresolved legacy issue, not evidence that the new Python protocol is unsafe or safe. Do not remove the test to make the workflow green.
- The replacement Python bridge uses the official installed CLI and existing ChatGPT sign-in. It attaches only staged, consented references through `--image`, requests `num_last_images_to_include`, and does not supply arbitrary local image paths. It disables shell, permission requests, user configuration, MCP and other unneeded tools and requests an explicit restricted read profile.
- The bridge validates the machine-generated session identity, copies only its fresh artifact, and validates the raster. A valid image is recoverable even if the CLI exits abnormally or omits its final description. If the image is stable and decodable but the CLI stalls, the bridge stops its own process after the existing 90-second grace period. Normal generation retries only reported transport failures before a session is observed, using the existing five-attempt ceiling. Unknown post-submission outcomes do not trigger immediate resubmission. Synthetic smoke always makes one attempt.
- The public Python worker is still inactive pending native isolation and cutover (#6, #19). There is no user setting, environment override or automatic activation based on a successful smoke.

## Acceptance checklist

1. On the owner Windows workstation, update to the exact candidate revision. Run `python -m parallellife doctor` using the installed environment, or Settings → Check connection → Copy diagnostic. Record the reported executable, CLI version, recognized login and capability checks. No generation quota is used.
2. With the owner's explicit permission, run Settings → Test image generation, or `python -m parallellife smoke-codex --confirm-quota`. This uses a synthetic geometric reference and never applies wallpaper or reads the personal reference folder. Record whether the image was decoded; if it fails, retain only the sanitized category, exit code and session phase. A successful result proves artifact delivery, not isolation.
3. Separately verify that the exact native image extension and permission profile deny access to an unrelated synthetic image outside the allowed job directory, including on Windows. The upstream [extension sandbox test](https://github.com/openai/codex/blob/main/codex-rs/core/tests/suite/extension_sandbox.rs) explicitly invokes the image tool using a mocked server response and checks the file-read denial. Use deterministic tool-level evidence for the installed version/profile, not a model's claim that it obeyed instructions. Never use a real private file as a denial fixture. The upstream test on main is not itself proof of the installed binary or a job-only default allowlist.
4. Only after these checks, verify the native desktop adapter and replacement scheduler on the owner workstation with synthetic fixtures and then opted-in personal generation. Verify replacement of the existing ParallelLife task action in place, including the idle-worker mutex and failed-registration scenarios; keep the same data/consent schema, and remove superseded PowerShell implementations in the cutover PR. Do not declare the native worker or other platforms production-ready from mock CI.

No personal photos or real Codex quota are used by CI or the development server. The known legacy Windows test failure and real workstation checks remain open.
