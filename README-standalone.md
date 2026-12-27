# 今日头条文字发文助手（v0.2，云服务器 Cookie 版）

Python + Playwright，适用于个人头条号后台 **长图文／文章**。不是微头条，不调用未公开的发布 HTTP API，不生成稿件，也不定时批量发布。

核心流程：一次扫码登录 → 复用独立浏览器会话 → 打开新建文章 → 填标题、正文 → 回读检查 → 按允许的页面控件准备封面、广告收益与作品声明 → 审核后点击立即发布 → 读取反馈、记录防重。遇到登录失效、安全校验、找不到控件或内容不一致会停止。不会自动破解验证码，也不会自动报名、购买推广或接受协议。

> 当前版本已在云端 Debian 13 的 Chromium 156 真实浏览器、模拟编辑器上完成端到端 CLI 测试；尚未在当前真实登录后的头条编辑器上联调。页面文字和操作路径来自此前真实的头条 Skill v3 和官方帮助，CSS 选择器仍需现场校准。测试成功不等于真实账号发布成功。

## 1. Windows 安装（PowerShell）

解压后进入目录，需要 Python 3.10+。

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Windows 通常已有 Microsoft Edge：下面直接使用 `--browser msedge`，不必下载 Playwright 内置浏览器。若希望使用 Playwright Chromium，执行：

```powershell
.\.venv\Scripts\python.exe -m playwright install chromium
```

其后删去命令中的 `--browser msedge`。也支持安装的 Chrome（`--browser chrome`）。

macOS / Linux：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
```

用 `python toutiao.py ...` 代替下面 Windows 的 Python 路径。该程序默认打开可见浏览器；云服务器可使用 --headless 及已安装的 Chromium。

## 2. 首次登录

```powershell
.\.venv\Scripts\python.exe toutiao.py --browser msedge login --account "你的头条昵称"
```

浏览器打开官方 https://mp.toutiao.com/ ，在页面完成扫码或平台正常登录/验证，再按终端提示输入 CONTINUE。独立会话目录默认是用户主目录下 `.toutiao-publisher/profile`，后续使用相同浏览器及目录。不要上传、复制给别人或提交到 Git；其中包含正常会话凭据。登出、过期或平台要求验证时重新运行 login。

## 云服务器：Cookie 文件认证（v0.2）

须由账号本人正常登录、在平台允许的范围内授权使用有效会话。不要通过聊天、邮件、Git、共享网盘等方式传递 Cookie；它与密码具有相近的敏感性。仅通过你自行控制的服务器与安全文件传输提供凭据。不要用 Cookie 绕过被平台拒绝的登录、安全验证、设备校验或访问限制。

程序支持两种格式：Playwright 提供的 Cookie JSON 数组，或带有 `cookies` 数组的 storage_state JSON；仅导入其中的 Cookie，不导入其他站点、localStorage/IndexedDB。如果真实登录依赖其他认证状态，Cookie 本身可能不足，程序会检测并停止。

例如，以下仅为 **虚构格式示意**，不是可用凭据：

```json
[
  {
    "name": "example_session",
    "value": "REPLACE_WITH_YOUR_AUTHORIZED_VALUE",
    "domain": ".toutiao.com",
    "path": "/",
    "secure": true,
    "httpOnly": true,
    "sameSite": "Lax"
  }
]
```

只接受明确属于 `toutiao.com` 或其子域的条目，其他域、过期/重复项（已过期项不会导入）、不安全文件权限和不可验证状态均停止或拒绝。不会打印 Cookie 值，不自动提取普通浏览器里的 Cookie。

在你自己的 Linux 云服务器上（仅在确认允许该用途后安装受信任的系统浏览器）：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
# 任选一种：使用 Playwright 自带 Chromium，或由管理员安装系统 Chromium。
python -m playwright install chromium
# 用户自行将授权 Cookie 安全放入服务器私有目录，不要写进命令行。
chmod 600 /path/to/toutiao-cookies.json
python toutiao.py --headless --profile ./runtime/profile --cookies /path/to/toutiao-cookies.json check-login --account "你的头条昵称"
```

如果使用系统 Chromium，加入 `--browser-executable /usr/bin/chromium`（文件须真实存在并可执行）。在本次云环境中使用 Debian 官方包的 Chromium Headless Shell 156 完成测试。不需要客户端电脑运行本程序。

通过登录校验再试填文：

```bash
python toutiao.py --headless --profile ./runtime/profile --cookies /path/to/toutiao-cookies.json prepare --title "已审核的文章标题" --file article.txt --account "你的头条昵称"
```

每次使用同一 Cookie 文件会新建独立临时浏览器会话，关闭后删除临时会话目录；不会与普通登录 profile 混用，也不会重复索要 Cookie。请使用稳定的 `--profile` 路径以共享同一防重记录和互斥锁。Cookie 仍由你管理和更新；注销或过期后停止。无界面模式不会提示交互；未识别真实必需控件会停止，正式 publish 必须显式加 `--non-interactive` 及下文全部校验参数和经实测的选择器。

## 3. 先测试只填文章，不发布

把 `article.txt` 换成自己的 UTF-8 纯文本（不转换 Markdown/HTML）。标题另传，正文内不重复标题。

```powershell
.\.venv\Scripts\python.exe toutiao.py --browser msedge prepare --title "我的文章标题" --file article.txt --account "你的头条昵称"
```

也可以直接传：

```powershell
.\.venv\Scripts\python.exe toutiao.py --browser msedge prepare --title "我的文章标题" --text "这是一段中文正文。"
```

该模式绝不点击发布，允许在打开的后台检查版面、手动保存草稿。文章编辑器可能自动保存；程序不在未见明确反馈时声称草稿已经保存。若页面没有匹配的标题或正文控件，请在浏览器新建空白文章，再根据终端提示继续；不要覆盖旧草稿。

## 4. 正式即时发布

在已有广告收益权益、符合平台规则的前提下，准备完整稿件和自己有权使用的封面。先确认近期作品（含审核中）没有相同稿件。

```powershell
.\.venv\Scripts\python.exe toutiao.py --browser msedge publish --title "我的文章标题" --file article.txt --cover cover.png --account "你的头条昵称" --ai yes
```

- `--ai yes` 为默认：凡 AI 生成、改写、润色正文或配图，允许使用平台实际声明功能并如实勾选。只有确实未使用 AI 的稿件才改为 `--ai no`。
- 程序尝试通过可验证控件选择封面、开启 **投放广告赚收益**，并关闭首发、定时、额外同步及原创声明；若封面上传/设置控件不匹配，请在浏览器中手动完成并确认。不要把广告收益混同付费流量推广。
- 阅读最终页面：确认账号、正文、封面、广告收益、AI 声明、关闭额外发布选项（若平台只提供相应入口，确认未开启任何额外选项）。平台有额外确认/校验时须本人核对，不默认接受。确认无误后在终端输入 `PUBLISH`，程序点击立即发布按钮。未授权的稿件不要输入 PUBLISH。
- 若该点击导致额外的明确提交确认弹窗，可人工确认；经验证也可用 `submit_confirm` 配置自动操作。禁止把协议、付费按钮或安全验证配置为提交确认。
- 看到明确提交成功反馈并不代表文章已公开，仍需「作品管理 → 文章」核对审核/公开状态。程序无法确认平台状态时，不会再次点击。

到这里已能从任意外部程序通过子进程传入标题/正文文件。示例：

```python
import subprocess, sys
subprocess.run([sys.executable, "toutiao.py", "--browser", "msedge",
                "prepare", "--title", "我的文章标题",
                "--file", "article.txt", "--account", "你的头条昵称"], check=True)
```

## 5. 进一步自动化（先完成真实页面验收）

无需逆向接口：使用 Playwright 的官方页面定位器。网页更新时可以复制 `selectors.example.json` 为 `selectors.json`，按现场实际 DOM 配置选择器：

```powershell
Copy-Item selectors.example.json selectors.json
.\.venv\Scripts\python.exe toutiao.py --browser msedge --selectors selectors.json prepare --title "测试标题" --file article.txt
```

配置值是 CSS 选择器数组。程序只选择唯一可见控件，覆盖项不再使用默认推测。各字段：

|字段|用途|
|---|---|
|article_entry|新建图文入口|
|account|账号昵称的独立元素，文本须与 `--account` 相同|
|title、body|实际标题、可编辑正文控件，不能是同一元素|
|cover_mode、cover_input、cover_upload、cover_confirm、cover_ready|单图模式、封面专属文件 input、上传按钮、明确确认按钮、完成后的真实封面预览（非头像或 LOGO）|
|ai、ad、first、original、schedule、sync|有真实 checked 或 aria-checked 可回读的开关；非开关的入口不要用作状态证明|
|publish、submit_confirm|即时发布按钮、真实最终提交二次确认（若存在）|
|success|真实成功反馈，不能指导航或正文中的相似文字|
|security|需停止的校验提示|

不知道真实选择器时请留空，不要填猜测的选择器。默认模式允许人工完成不确定设置；全自动模式需要高质量现场校准。若某项无真实可验证开关，也不应伪造选择器使全自动通过。

仅当账号获准采用该自动化方式、本人已审核**这份完整稿件及实际封面**、检查作品管理无重复，而且全部必要设置与账号、封面选择器已在真实编辑器验收时，才可对这一份稿件调用：

```powershell
.\.venv\Scripts\python.exe toutiao.py --browser msedge --selectors selectors.json publish --title "已审核标题" --file article.txt --cover cover.png --account "你的头条昵称" --ai yes --reviewed --checked-duplicates --non-interactive
```

这不是默认开箱即用的无人值守模式。它要求全部相应检查通过；不确定即停止。禁止使用账号凭据、验证码绕过或第三方接口伪造成功。不建议把这条命令无条件放入定时任务；如果要进一步自动化，应在实际账号上验证一次完整的 prepare → 审核 → submit → 作品管理流程。

## 6. 防重复与结果

退出码：
- 0：login/prepare 正常结束，或收到可辨识的提交成功反馈；
- 2：输入错误、主动停止、验证/选择器失败、异常或取消；
- 3：点击发布后没有确认平台提交成功，须人工核对。

默认发布尝试记录保存在用户目录 `.toutiao-publisher/profile-journal.json`。提交前先写入尝试记录，按账号、标题哈希、正文哈希检查历史，遇到未知结果不重试。不记录正文、密码、Cookie。即使不同程序或其他设备曾发过相同稿件，也必须另外检查作品管理。本地记录只能保护同一个 profile 的运行，不保证跨设备去重。不能为了重试随意删除记录。程序设置同 profile 的互斥锁，崩溃残留锁需确认旧进程已结束才可移除。

## 7. 验证

快速离线测试（无需浏览器）：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_logic.py" -v
```

完整测试使用本地模拟 HTML 页面，不接入头条账号、更不会发文：

```powershell
$env:TEST_BROWSER_CHANNEL="msedge"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

若安装 Playwright Chromium，可取消该环境变量使用默认浏览器；Linux/macOS 也可用 TEST_CHROMIUM 指定实际已安装的测试浏览器路径，例如 TEST_CHROMIUM=/usr/bin/chromium python -m unittest discover -s tests -v。

本次云端开发环境通过 26 项测试，包括真实 Chromium 156 的 HTML fixture、隔离 Cookie 文件导入、通过完整 CLI 运行 check-login → prepare → publish → 重复提交拒绝的端到端模拟。测试路由拦截所有外部网络请求，使用虚构测试账号和 Cookie，未真实登录/提交头条。实际账号仍须通过合法授权完成登录验证与现场页面校准。

参考： [图文创作帮助](https://baike.toutiao.com/detail/211/212/214)，[文章创作收益](https://baike.toutiao.com/detail/192/198/0)，[Playwright 持久会话](https://playwright.dev/python/docs/api/class-browsertype#browser-type-launch-persistent-context)，[AI 创作者要求](https://www.toutiao.com/zixun/7517058547260803099/)。
