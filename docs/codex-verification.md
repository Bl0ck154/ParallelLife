# Codex generation

ParallelLife uses the official installed Codex CLI and its existing ChatGPT sign-in. It never reads or copies credentials. A fresh ephemeral session receives only the explicitly consented staged references through --image and requests num_last_images_to_include. The CLI's own scoped permissions and disabled unrelated tools apply; the application does not implement a separate activation check. Native output is retrieved only from the machine-generated session's artifact directory and decoded before use.

Generation recovers valid images when Codex fails to deliver a final description, or stalls after writing the image. Reported transport failures before session start have bounded retries; ambiguous session outcomes are not immediately resubmitted. No paid API fallback.

Optional troubleshooting:

- Settings → Retry connection, or python -m parallellife doctor, checks the installed CLI and login without generation.
- Settings → Test image generation, or python -m parallellife smoke-codex --confirm-quota, makes one explicitly requested synthetic attempt. It never reads personal references or sets the desktop. It may consume existing Codex quota.
- Use the sanitized diagnostic on failure. No raw CLI logs, tokens or auth files are needed.

The portable suite checks the protocol with synthetic fixtures and process tests on Windows, macOS and Linux. It does not claim that a real signed-in CLI, actual desktop APIs or a particular native image sandbox have been independently verified on the owner's workstation. These are observational validation tasks, not an activation condition.

Official references: [Codex CLI](https://developers.openai.com/codex/), [Codex security](https://developers.openai.com/codex/security).
