# Human authored Toutiao publishing repository

Latest owner direction: stop automatic article research/writing. The owner writes articles and uploads Markdown with an asset folder; a deterministic cloud runner publishes only after the owner adds the explicit readiness marker and production readiness is verified.

- Folder: outbox/YYYY-MM-DD-topic/article.md, asset/cover.jpg, asset/01.png, etc. Images are Markdown relative links at the intended positions. README and examples define the exact format.
- Never generate articles automatically, create/change a publish.ready.json for the owner, mark reviews as approved, activate ENABLE_PUBLISH, or publish without the owner's exact release signal.
- User-authored eligible original articles may use 头条首发 and independent 声明原创 if offered, only if genuinely original and exclusive for 72 hours. AI-generated material cannot be marked original/first-release; mandatory AI disclosure cannot be suppressed.
- No extra distribution, praise, paid promotion, new agreements or scheduling via Toutiao. Use only GitHub-hosted runners or cloud environments, never a local server.
- The nightly GitHub scheduler at 21:00 Asia/Shanghai reads only today's one human-approved bundle from main after production validation. Uploads alone do not cause publication. Verify title, article layout, image positions/count, cover and settings; never publish partial or unknown state. Durable remote claim before any possible submission; no duplicate retries; distinguish submitted and public.
- No secrets, cookies, OTPs, screenshots, profiles or credentials in Git, artifacts, logs or chat. Test simulated fixtures and separately authorized non-public drafts.
- Weekly review if requested may report verified data only; no automated writing or managing publishing decisions.
