# 今日头条云端自动发文项目（v0.3）

目标：不用本地电脑、VPS 或 self-hosted runner。GitHub 私有仓库为唯一持久化代码和状态源；Codex Cloud / Dot 负责热点调研、写作、复盘及维护；GitHub-hosted Actions 负责执行确定性的 Python + Playwright 程序。

**当前验收边界：** 已具备真实 Chromium 的模拟工作流，不代表当前账号已经登录或能发布。未验证真实头条编辑器控件，默认禁止正式发布。头条正常识别账号后还可能要求当设备/浏览器最近 30 天未完成手机验证时再验证，此条件不是 Cookie 过期时间。不要用新的发文尝试来诊断未知状态。

## 1. 仓库结构

- `toutiao.py`：v0.2 Cookie 登录、无界面浏览器、文章填写和立即发布控制器；
- `cloud_job.py`：云端封装、持久化防重、审核摘要、周台账；
- `.github/workflows/ci.yml`：仅运行离线模拟，push/PR/manual，绝不登录真实头条；
- `.github/workflows/preflight.yml`：只读登录测试，手动或周二至周日北京时间 21:00；定时默认不执行，需 ENABLE_PREFLIGHT=true；
- `.github/workflows/publish.yml`：只在 main 人工 dispatch，需已校准生产选择器、开启 ENABLE_PUBLISH、当日审核摘要正确、确认查重；
- `.github/workflows/weekly.yml`：周一 21:00 私有台账报告；ENABLE_WEEK_REPORT=true 后才定时执行；
- `.agents/skills/toutiao-workflow/SKILL.md`：Codex 创作和复盘规范；
- `outbox/YYYY-MM-DD/`：候审文稿（非发布授权）；`state/publish-ledger.json`：远端持久化的非秘密发布尝试记录。
- `research/`：已有写作策略和官方资料说明；本版本支持单封面，不宣称已经支持正文多图。

所有 Actions 用 GitHub-hosted ubuntu-latest，而非 self-hosted。计划时间可能延迟。代码只处理经许可的平台流程，不使用未公开 API、不绕过任何验证码或设备验证。

## 2. 第一次使用 GitHub Actions

1. 私有仓库默认分支为 main。检查 Actions 权限允许 GitHub-hosted runner；不要开放外部协作者或非信任工作流的凭据访问。
2. 进入 Actions → Offline browser tests，确认 full suite 通过。
3. 本人进入 Settings → Secrets and variables → Actions。仅在平台允许该会话复用的前提下，把有效的**本人授权** Cookie JSON（也支持本人合法登录后的头条号请求 Cookie header，固定仅限 mp.toutiao.com；完整 JSON 更适合校验及发布）保存为 Repository Secret：`TOUTIAO_COOKIES_JSON`；另设置非秘密变量 `TOUTIAO_ACCOUNT` 为实际头条昵称。不要将 Cookie 放进 Git、Issue、聊天、日志或工件。Secret 在授权的运行器代码中可见，只交给可信的受限工作流。无法正常认证时停止。
4. 运行 Actions → Cloud login preflight (read-only) → Run workflow。它只打开官方后台确认账号名称，不创作、不上传、不发布；如失败需要确认真实账号登录/网络/验证。不要因只读测试成功就推断可发布。
5. 受信任 main 的 state/preflight-request.json 可以明确请求 inspect-editor，仅进入文章编辑器观察控件结构，不填写、上传或发布；日志仅包含非秘密的控件元数据。
6. 只读检查稳定后，可设置 `ENABLE_PREFLIGHT=true`，启用计划登录诊断。将 ENABLE_WEEK_REPORT=true 才启用周一台账汇总。如果希望不进行周期性认证检查，可继续保留手动方式。

不需要在自己的电脑安装 Python。GitHub 私有仓库的 hosted runner 使用账户配额，超出配额可能发生费用；确认额度后再开启定时运行。Codex Cloud 使用 ChatGPT 订阅的使用额度，额外 LLM API 若另用则另计。

## 3. Codex Cloud：热点、写作、迭代

在 Codex Desktop/Web 创建 Cloud Environment，连接此私有 GitHub 仓库，限制为 Only me；安装脚本：

```bash
python -m pip install -r requirements.txt
python -m playwright install --with-deps chromium
python -m unittest discover -s tests -v
```

环境初始测试不需要 Cookie，也不需要头条账号。发布环境后，使用 Work in → Cloud 而不是 This computer。首次手工运行并确认电脑关机也能执行。若 Scheduled 界面未明确提供 Cloud 执行，则不要误用绑定本地项目的桌面计划；使用 Dot 的云端调度或 GitHub-hosted Actions 作为运行层。

建议自动化提示：
- 周二至周日 21:00（北京时间）：在此私有 GitHub 仓库应用 `$toutiao-workflow`，研究当日真实热榜、核验事实和来源，写一篇自然中文候审文章、备合法封面，提交候审 bundle（不提交头条），返回完整稿件与实际封面审核摘要；无法核验来源、账号权限或稿件质量就跳过。
- 周一 21:00：只读统计上周实际公开作品、展现、阅读、完成率、收益（按账号实际可用字段）。没有真实平台访问时只看 GitHub 的执行台账，把平台流量和收益标为未知；提出下一周优化措施，不改变生产权限和开关。

用户确认具体稿件后，才提交且只提交这一版。当前的 GitHub 正式发布工作流采用人工 dispatch（而非无需确认的夜间自动发布），是为满足作者审核及实际平台验收。研究和复盘的 Codex 定时任务需要另外在其云端运行环境中设置、验证，仓库 YAML 不会自动启动 Codex，也不会冒充已设置相关 AI 任务。

## 4. 候审稿件与摘要

用完整正文、封面、真实来源和权利记录生成下面这种清单。示例故意不给可发布内容/图像。

```json
{
  "date": "YYYY-MM-DD",
  "title": "实际文章标题",
  "body": "article.txt",
  "cover": "cover.png",
  "ai": true,
  "sources": ["https://example.invalid/replace-with-verified-source"],
  "cover_rights": "实际的合法使用依据",
  "body_sha256": "正文原始文件字节的 SHA256",
  "cover_sha256": "封面原始文件字节的 SHA256"
}
```

用 `python cloud_job.py review --date YYYY-MM-DD` 计算审核摘要。审核必须看实际稿件和封面，不是只看哈希。正文和封面的哈希都要以当前文件字节计算；改任何清单内容或文件会导致原批准摘要失效。

## 5. 真实发布验收与启用

- 由账号本人完成正常登录和验证，再现场校准 `selectors.production.json`（从 example 复制并针对真实 UI）。选中广告收益、如实 AI 标识、保持不首发/不定时/不额外同步；不得为了找到选项而加入新协议、购买推广或修改权限。
- 首先用无发布的 check-login、prepare 验证界面及账号，确认封面显示、正文逐字回读、成功反馈与验证码控制。当前仓库故意不提供虚构“生产选择器”。如果平台控件不能可靠验证，停止，不启用。
- 经过实际验收并由本人明确授权后，设置变量 `ENABLE_PUBLISH=true`。每次打开 Publish exactly one reviewed article → Run workflow，输入本次日期、用户已核对的 `review_sha256`，确认平台作品管理未发现相同稿件，随后提交。周一拒绝发文；跨日期、变更任何稿件内容或没有审核摘要均不提交。
- GitHub Contents API 上的远端防重台账在启动可能触发真实提交的程序之前通过旧 SHA 校验并写入。网络异常、提交失败或结果不明会保留记录，不自动重试；不同运行器也能防重。同账号当天、相同标题或相同正文的历史尝试均拒绝再次提交。不随意删除或修改历史记录。需要检查真实平台的审核、公开状态并人工处理。
- 提交反馈不保证公开。状态台账不会记录 Cookie、正文、截图、收益或用户昵称本身，仅保存账户哈希/稿件指纹、日期、运行编号和提交反馈状态。

## 6. 测试

```bash
python -m pip install -r requirements.txt
python -m playwright install --with-deps chromium
python -m unittest discover -s tests -v
```

用 TEST_CHROMIUM 指定已安装的 Chromium/Headless Shell 也可以。所有测试（包括 check-login、模拟发布、未知结果防重、安全验证）使用固定虚构内容或完全拦截外部网络的 HTML fixture，不读取真正凭据，不触发真实发布。

参考：[Codex 云环境](https://learn.chatgpt.com/docs/environments/cloud-environments)、[定时任务](https://learn.chatgpt.com/docs/automations?surface=codex)、[GitHub-hosted runners](https://docs.github.com/en/actions/how-tos/manage-runners/github-hosted-runners/use-github-hosted-runners)、[Secret](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets)、[头条图文发布](https://baike.toutiao.com/detail/211/212/214)。
