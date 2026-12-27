"""One-time user-operated login/export of domain-preserving Toutiao cookies.

Requires Python and Playwright. Opens a fresh browser; the owner signs in
normally. No credential values are printed, and no repository file is written.
Use the generated JSON solely as the value of the private actions secret.
"""
import json
import os
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright

def official(domain):
    host=domain.lstrip(".").lower()
    return host=="toutiao.com" or host.endswith(".toutiao.com")

def main():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=False)
        try:
            context=browser.new_context(locale="zh-CN")
            page=context.new_page()
            page.goto("https://mp.toutiao.com/")
            print("请在打开的浏览器正常登录头条号。登录成功后，进入文章编辑器，并打开一张已有的图片或封面；不要发表测试内容。")
            input("完成后，回到此终端按 Enter 导出（不输出 Cookie 值）：")
            cookies=[c for c in context.cookies() if official(c.get("domain",""))]
            if not cookies:
                raise SystemExit("没有头条域名 Cookie；请登录后再试。")
            if not any(c["domain"].lstrip(".")=="toutiao.com" or c["domain"].lstrip(".")=="image-tt-private.toutiao.com" for c in cookies):
                print("注意：未检测到头条主域或私有图床域 Cookie。可尝试在编辑器查看实际图片后再导出。")
            fd,name=tempfile.mkstemp(prefix="toutiao-private-cookie-",suffix=".json",dir=str(Path.home()))
            with os.fdopen(fd,"w",encoding="utf-8") as f:
                json.dump({"cookies":cookies},f,ensure_ascii=False,indent=2)
            print("已保存到本人主目录："+name)
            print("仅在 GitHub 私库 Settings → Secrets and variables → Actions 中更新 TOUTIAO_COOKIES_JSON。不要上传到仓库或发到聊天，用完删除该本地文件。")
        finally:
            browser.close()

if __name__=="__main__":main()
