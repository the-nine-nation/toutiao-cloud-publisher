"""End-to-end CLI against a Chromium-routed synthetic HTML page. No external requests."""
import json
import os
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from toutiao import main, read_journal
from test_publisher import HTML as BASE_HTML
from test_cookies import DUMMY, make_file

HTML = BASE_HTML.replace('<button onclick=', '<button id="publish" onclick=')


@contextmanager
def browser_for_fixture():
    with sync_playwright() as pw:
        def launch_persistent_context(path, **kw):
            if os.getenv("TEST_CHROMIUM"):
                kw["executable_path"] = os.environ["TEST_CHROMIUM"]
            elif os.getenv("TEST_BROWSER_CHANNEL"):
                kw["channel"] = os.environ["TEST_BROWSER_CHANNEL"]
            c = pw.chromium.launch_persistent_context(path, **kw)
            c.route("**/*", lambda route: route.abort())
            c.route("https://mp.toutiao.com/**", lambda route: route.fulfill(
                status=200, content_type="text/html; charset=utf-8", body=HTML))
            return c
        yield SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=launch_persistent_context))


class CloudCLI(unittest.TestCase):
    def test_cookie_check_then_prepare_then_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cookiefile = make_file(root / "cookies.json", [{**DUMMY, "expires": int(time.time()) + 300}])
            config = root / "selectors.json"
            config.write_text(json.dumps({
                "account": ["#account"], "cover_input": ["#cover"], "cover_ready": ["#cover-preview"],
                "ai": ["#ai"], "ad": ["#ad"], "first": ["#first"], "original": ["#original"],
                "schedule": ["#scheduled"], "sync": ["#sync"], "publish": ["#publish"], "success": ["#status"]
            }), encoding="utf-8")
            cover = root / "cover.png"
            cover.write_bytes(b"synthetic test file")
            shared = ["--headless", "--profile", str(root / "profile"), "--selectors", str(config),
                      "--cookies", str(cookiefile)]
            draft = ["--account", "测试账号", "--title", "测试标题", "--text", "测试正文。\n这里是第二行。",
                     "--cover", str(cover)]
            with patch("toutiao.sync_playwright", browser_for_fixture):
                self.assertEqual(main(shared + ["check-login", "--account", "测试账号"]), 0)
                self.assertEqual(main(shared + ["prepare"] + draft), 0)
                self.assertFalse((root / "profile-journal.json").exists())
                self.assertEqual(main(shared + ["publish"] + draft + [
                    "--reviewed", "--checked-duplicates", "--non-interactive"]), 0)
                self.assertEqual(read_journal(root / "profile-journal.json")[0]["state"], "submitted")
                self.assertEqual(main(shared + ["publish"] + draft + [
                    "--reviewed", "--checked-duplicates", "--non-interactive"]), 2)
            self.assertFalse(list(root.glob("toutiao-cookie-*")))


if __name__ == "__main__":
    unittest.main()
