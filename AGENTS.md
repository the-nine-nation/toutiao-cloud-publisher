# Toutiao cloud-only workflow

This private repo holds reusable code, reviewed article bundles, and a non-secret execution ledger. The account owner controls publication.

## Task boundaries
- Codex Cloud or the Dot is the research/editorial layer. GitHub-hosted Actions are the deterministic runner, not a self-hosted server.
- For writing and Monday retrospective tasks, apply .agents/skills/toutiao-workflow/SKILL.md. Do not call a live publish action, commit secrets, or assume a scheduled post is authorized by a prepared draft.
- No account password, cookie, OTP, token, browser profile, private screenshot, trace, or credential-bearing file belongs in Git, artifacts, logs, model prompts, or chat. Cookie may only be supplied through the owner's secure credential manager and used by the trusted workflow.
- Real publish workflow is manual dispatch and disabled by default. Only the owner may approve an exact article and turn on ENABLE_PUBLISH after verifying live login, safe selectors, platform eligibility, and the actual publisher. Never change that variable or simulate approval.
- AI-assisted text/images require honest label and author review. Enable ordinary ad share only; do not spend money, request promotions, enroll, claim originality, choose first publication, sync to other platforms, or schedule through Toutiao.
- A remote ledger claim must be persisted before any possible platform submission. Any attempt/unknown result blocks automatic retries until independently verified. Do not modify old ledger entries to allow re-submitting. Platform review/publicity/earnings are separate facts.
- Never use unavailable APIs, bypass authentication/device verification, CAPTCHA, access or platform restrictions.
- No external website posts are in CI/test fixtures. Use the tests and clearly state mock vs. actual verification.

## Verification
Run `python -m unittest discover -s tests -v` with installed Playwright Chromium (or TEST_CHROMIUM pointing to an appropriate local browser). Check every workflow's trigger and permissions. If a live check needs secrets or owner approval, stop at that boundary.
