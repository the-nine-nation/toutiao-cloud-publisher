# 今日头条云端发布器：自动排版发布

**不自动写文章。** 写好稿件与合法图片，直接上传 GitHub 私有仓库；GitHub-hosted Actions 在主分支收到完整上传后即将 Markdown 还原为图文并发布，不需要本地服务器。

## 放在哪里？

每篇文章一个独立文件夹，文件夹名以日期开头，可加主题，例如：

    outbox/
      2026-12-27-我的文章/
        article.md
        asset/
          cover.jpg
          01.png
          02.png

article.md 第一段为 # 标题（2–30 字），其余自然段、小标题 ## / ###、加粗、简单列表及引用。每张内文图片独立一行放在相关段落后：

    # 我的真实文章标题

    第一段正文。

    ## 小标题

    这里是与第一张图有关的内容。

    ![图片说明](asset/01.png)

    这里继续写相关观点。

    ![第二张图说明](asset/02.png)

    这里是结尾。

- 图片使用 asset/相对文件名，不用外链、绝对路径或其他目录。封面建议 cover.jpg，也支持 cover.png/webp；图片按位置编号。作者需拥有使用权。
- 程序解析为有序文字块和图片块，使用原生富文本粘贴与平台图片上传操作，逐块核对文字、图片顺序和数量。未知或不一致即停止，不会把图片集中堆在末尾或提交半截文章。
- 支持第一行 H1、正文 H2/H3、普通段落、强调、普通链接、简单列表、引用、独立图片。其他格式（原始 HTML、表格、代码块或文字行中的图片）暂时拒绝，不悄悄丢内容。
- 离线预览命令：python publish_bundle.py preview --folder 2026-12-27-我的文章 --output outbox/2026-12-27-我的文章/preview.html。这不会访问头条。Markdown 仍是唯一正文源。

## 什么时候自动发布？

1. 作者本人将完整 article.md 与 asset/ 上传到私有 main 分支的独立文章目录。一篇一目录，一次提交整篇。浏览器中打开私库的 outbox，Add file → Upload files，拖入解压后的完整文件夹，确认相对路径正确后 Commit changes 到 main。无需终端、服务器或逐篇确认。文件夹日期统一北京时间，主题只用中文/字母/数字/下划线/连字符，避免空格和标点；完整文章标题在 Markdown 中可正常使用标点。
2. 完整文件上传即为明确发文指令。无需 ready 文件、人工作品标记或单独审核步骤；不完整时跳过，补齐所引用图片和封面后触发检测。
3. 自动检查格式、标题/正文/图文顺序、封面、平台选项和持久化去重记录；未确认的发布尝试禁止重复。所有时间统一以 Asia/Shanghai 记账，不再等待晚间计划。GitHub 将发布任务串行排队（最多 100 个待执行）；执行前和每次可能提交的点击之前重新核对当前 main 上的同一稿件目录，稿件已更改或删除即停止。启用后只处理新提交，不补发先前上传的历史稿件。绿色 Actions 状态可能代表跳过，正式发表以头条后台实际状态为准。

**真实测试已经成功：** 《少用社交媒体，多修本心》实际提交并在头条作品管理核实为「已发布、首发」，作品 ID 7724244090984104474，测试运行 52242757937。正式自动发布已于北京时间 2026-12-28 15:41 获作者批准并开启；两个全局开关均已核实为 true。

## 发布选项

- 开启普通头条广告收益，不购买推广；其他不适用可选项关闭，包括赞赏、额外同步、虚构演绎，不使用定时发布。
- 本人独立原创且符合条件的稿件开启头条首发；若有独立原创按钮才勾选。现场已观察到头条首发按钮，独立声明原创未确认。
- 只读登录检查遇到网络或页面导航异常（`SITE_ACCESS_OR_NETWORK_FAILED`），依次等待 5、10、20 秒，最多重试 3 次。仍失败则在登记发布尝试前停止。登录过期、安全验证和账号不符立即停止。上传、发布及结果未知时均不自动重试。
- 提交成功不等于文章公开。官方规则：[原创](https://baike.toutiao.com/detail/242/243/0)；[首发](https://baike.toutiao.com/detail/242/566/0)；[信用分](https://baike.toutiao.com/detail/236/470/0)；[AI 标识](https://www.cac.gov.cn/2025-03/14/c_1743654684782215.htm)。

## 云端工作流

- CI：运行离线真实浏览器与模拟编辑器 fixture，不使用实际账号。
- Preflight：只读账号/控件探查；Cookie 仅通过 GitHub Actions Secrets。在 `state/preflight-request.json` 中使用 `inspect-test-publication` 并提供台账里的 `run` 值，可只读核实对应稿件的作品状态。若图床返回403，参见 [一次性登录配置](COOKIE_SETUP.md)。
- publish-on-ready：仓库本人 main 上传 Markdown 或图片即触发，需要 GitHub 仓库变量 ENABLE_PUBLISH=true，且 state/production-enabled.json 的 enabled 为 true（全局开关，并非单篇标记）。仅完整稿件，检查生产控件、登录、文件与哈希，记录远端发布尝试，再按 Markdown 原位置填图文。暂停可将任一开关设为 false，程序仍保留去重记录。
- publish-test：只接受用户明确指定的测试文章的精确版本；不以模拟文章对外发布。
- Legacy text-only publisher 禁用。自动写作已停止。周一独立只读复盘不参与发布。

验证命令：

    python -m pip install -r requirements.txt
    python -m playwright install --with-deps chromium
    python -m unittest discover -s tests -v

测试使用虚构内容和拦截外网的模拟页面，不上传实际文章。
