# 今日头条云端发布器：人工写稿 / 自动排版发布

**不自动写文章。** 作者本人写好稿件与合法图片，直接上传 GitHub 私有仓库；GitHub-hosted Actions 每晚北京时间 21:00 在受控条件下将 Markdown 还原为图文并发布，不需要本地服务器。

## 放在哪里？

每篇文章一个独立文件夹，文件夹名以日期开头，可加主题，例如：

    outbox/
      2026-12-27-我的文章/
        article.md
        asset/
          cover.jpg
          01.png
          02.png
        publish.ready.json  # 最后才添加：代表作者明确授权发布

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

1. 先把完整 article.md 与 asset/ 上传到 main 分支的文章目录。只上传文章不会发布。
2. 作者本人检查正文、配图和版式，确认独立创作、不包含 AI 生成文字或图片、拥有素材使用权、未重复发布、符合头条首发及72小时独家条件。
3. 最后在同一目录 **新建** publish.ready.json（模板见 examples/human-article/publish.ready.example.json。按真实情况填写，不需要手工算哈希）。

示例（仅用于真的符合条件的人写原创稿）：

    {
      "ready": true,
      "reviewed": true,
      "checked_duplicates": true,
      "images_authorized": true,
      "human_written": true,
      "ai": false,
      "original": true,
      "first_release": true,
      "exclusive_72h": true,
      "cover": "asset/cover.jpg"
    }

如果不要求首发，把 first_release 和 exclusive_72h 改为 false。每晚北京时间 21:00（GitHub cron UTC 13:00）检查当日日期开头的文件夹。没有 ready 标记就跳过，有多篇 ready 稿件就停止并提示；不会补发昨天稿件。上传或修改文件不立即发布。稿件在发布标记之后有改动时，作者必须重新审核并提交更新的标记（如增加 reviewed_at 字段）。程序校验实际资产，计算整个版本的哈希并在任何可能提交前持久写入远端台账。提交未知时禁止重试，先查平台。

**正式发布尚未启用：** 真实账号 Cookie 登录成功；真实文章编辑器已识别；正文图片上传、封面确认、预览并发布二次确认尚需完成实际验收。没有伪造的 selectors.production.json，ENABLE_PUBLISH 保持关闭。当前可先上传 article.md / asset/，但不要添加真实发布标记，直至另行通知。

## 发布选项

- 开启普通头条广告收益，不购买推广；其他不适用可选项关闭，包括赞赏、额外同步、虚构演绎，不使用定时发布。
- 本人独立原创且符合条件的稿件按标记开启头条首发；若有独立原创按钮才勾选。现场已观察到头条首发按钮，独立声明原创未确认。
- 不包含 AI 创作的文字或者图片时，AI 声明关闭；如果作品含 AI 生成成分，必须如实标识，不能声明为人工原创或头条首发，本入口不自动发布这类稿件。
- 任何额外必需声明必须真实，不能隐瞒。遇登录/安全验证/上传/版面/读回异常，保留稿件并停止；未知状态拒绝重试。
- 提交成功不等于文章公开。官方规则：[原创](https://baike.toutiao.com/detail/242/243/0)；[首发](https://baike.toutiao.com/detail/242/566/0)；[信用分](https://baike.toutiao.com/detail/236/470/0)；[AI 标识](https://www.cac.gov.cn/2025-03/14/c_1743654684782215.htm)。

## 云端工作流

- CI：运行离线真实浏览器与模拟编辑器 fixture，不使用实际账号。
- Preflight：只读账号/控件探查；Cookie 仅通过 GitHub Actions Secrets。
- publish-on-ready：每日北京时间 21:00（UTC 13:00），仅 main 分支且 ENABLE_PUBLISH=true 后运行；只读取当天唯一标记 ready 的文章，跨日延迟跳过。GitHub 调度可能延迟。先检查生产控件、登录、文件与哈希，记录远端发布尝试，再按 Markdown 原位置填图文。
- Legacy text-only publisher 禁用。自动写作已停止。周一独立只读复盘不参与发布。

验证命令：

    python -m pip install -r requirements.txt
    python -m playwright install --with-deps chromium
    python -m unittest discover -s tests -v

测试使用虚构内容和拦截外网的模拟页面，不上传实际文章。
