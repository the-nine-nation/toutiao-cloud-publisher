# 一次性登录配置（GitHub 云端长期复用）

云端已确认创作者后台可以登录；如果图床 `image-tt-private.toutiao.com` 返回 HTTP 403，单独复制 `mp.toutiao.com` 的 Cookie 请求头可能没有覆盖图床的真实登录域。不要把同一份请求头直接扩散到其他域名。

## 推荐：保留真实域名的 Cookie JSON

一次性在自己的电脑正常登录，之后发文全部由 GitHub 执行，无需常驻本地服务器：

    python -m pip install playwright
    python -m playwright install chromium
    python tools/export_toutiao_cookies.py

登录头条号，在编辑器打开已有图片/封面，再返回终端按 Enter。把脚本生成在用户主目录的 JSON 所有内容更新到私库 Settings → Secrets and variables → Actions → TOUTIAO_COOKIES_JSON。操作完成后删除本地导出文件。

## 已熟悉浏览器 Network 的用户

如果自己的正常浏览器中可以看到成功加载的 `image-tt-private.toutiao.com` 图片请求，也可以分别复制两个真实请求的 Cookie 请求头，使用以下 JSON 结构（占位符替换为从对应域实际复制的值）更新同一个 Secret：

    {
      "cookie_headers": {
        "mp.toutiao.com": "后台实际 Cookie 请求头",
        "image-tt-private.toutiao.com": "图床成功请求的实际 Cookie 请求头"
      }
    }

不要分享 Cookie、不要复制整段 cURL 命令、不要将 Cookie 上传到 outbox 或 Git。配置后重新测试登录和图片读取。
