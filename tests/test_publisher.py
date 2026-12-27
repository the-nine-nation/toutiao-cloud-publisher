import json
import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from playwright.sync_api import sync_playwright
from toutiao import (Stop, load_config, validate_article, normalized, editor_fields,
                     fill_article, verify_content, settings, publish_once, duplicate,
                     read_journal, profile_lock, cover_verified, cover_prepare,
                     option_locator, checked, inspect_controls, calibrate_test_draft)


HTML = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><body>
<div id="account">测试账号</div>
<textarea placeholder="请输入标题（2-30字）"></textarea>
<div class="ProseMirror" contenteditable="true"></div>
<label><input id="ad" type="checkbox">投放广告赚收益</label>
<label><input id="ai" type="checkbox">引用AI</label>
<label><input id="first" type="checkbox" checked>首发</label>
<label><input id="original" type="checkbox" checked>声明原创</label>
<label><input id="scheduled" type="checkbox" checked>定时发布</label>
<label><input id="sync" type="checkbox" checked>同步发布</label>
<input id="cover" type="file" accept="image/*" onchange="document.getElementById('cover-preview').hidden=false">
<div id="cover-preview" hidden>封面已选</div>
<button onclick="document.getElementById('status').hidden=false; window.clicks=(window.clicks||0)+1">立即发布</button>
<div id="status" role="status" hidden>提交成功</div>
</body></html>'''


class PureTests(unittest.TestCase):
    def test_validation_and_lines(self):
        self.assertEqual(validate_article("  标题  ", " 正文 "), ("标题", "正文"))
        self.assertEqual(normalized("甲\r\n\r\n乙 "), "甲\n乙")
        for title, body in [("题", "x"), ("标题", ""), ("字"*31, "内容"), ("标题\n下一行","内容")]:
            with self.assertRaises(Stop):
                validate_article(title, body)

    def test_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "profile"
            with profile_lock(p):
                with self.assertRaises(Stop):
                    with profile_lock(p):
                        pass
            self.assertFalse((Path(tmp) / "profile.lock").exists())

    def test_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sel.json"
            p.write_text('{"invalid": ["x"]}')
            with self.assertRaises(Stop):
                load_config(p)
            p.write_text('{"cover_ready": ["#cover-preview"]}')
            self.assertEqual(load_config(p)["cover_ready"], ["#cover-preview"])


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        path = os.getenv("TEST_CHROMIUM") or None
        kwargs = {"headless": True}
        if path:
            kwargs["executable_path"] = path
        if os.getenv("TEST_BROWSER_CHANNEL"):
            kwargs["channel"] = os.environ["TEST_BROWSER_CHANNEL"]
        cls.browser = cls.pw.chromium.launch(**kwargs)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.page = self.browser.new_page()
        self.page.set_content(HTML)
        self.config = load_config(None)
        self.config["sync"] = ["#sync"]
        self.config["cover_input"] = ["#cover"]
        self.config["cover_ready"] = ["#cover-preview"]

    def tearDown(self):
        self.page.close()

    def test_fill_roundtrip(self):
        f = editor_fields(self.page, self.config)
        self.assertIsNotNone(f)
        fill_article(f, "测试标题", "第一段。\n\n第二段：测试。")
        self.assertTrue(verify_content(f, "测试标题", "第一段。\n\n第二段：测试。"))
        with self.assertRaises(Stop):
            fill_article(f, "不同标题", "新正文")
        self.assertEqual(self.page.evaluate("window.clicks || 0"), 0)

    def test_inspector_metadata_only(self):
        self.page.locator("body").evaluate("(e)=>e.insertAdjacentHTML('beforeend','<input type=password value=never-print-this><div>private-sentinel</div>')")
        metadata=inspect_controls(self.page,"测试账号")
        self.assertTrue(any(x["match"]=="TITLE" for x in metadata))
        self.assertTrue(any(x["match"]=="CONTENTEDITABLE" for x in metadata))
        self.assertTrue(any(x["match"]=="投放广告赚收益" for x in metadata))
        self.assertNotIn("never-print-this",str(metadata))
        self.assertNotIn("private-sentinel",str(metadata))
        self.assertNotIn("测试账号",str(metadata))
        self.assertEqual(self.page.evaluate("window.clicks || 0"),0)

    def test_calibration_never_clicks_submit_and_reads_hidden_options(self):
        self.page.locator("#ad").evaluate("(e)=>e.hidden=true")
        self.page.locator("#ai").evaluate("(e)=>e.hidden=true")
        self.config["ad"]=["label:has(#ad)"]
        self.config["ai"]=["label:has(#ai)"]
        with patch("toutiao.official"):
            r=calibrate_test_draft(self.page,self.config,"测试账号")
        self.assertTrue(r["title_body_verified"])
        self.assertTrue(r["ad_verified"])
        self.assertTrue(r["ai_verified"])
        self.assertEqual(self.page.evaluate("window.clicks || 0"),0)

    def test_settings_and_cover(self):
        s = settings(self.page, self.config, True, change=True)
        self.assertTrue(all(s.values()), s)
        self.assertTrue(checked(option_locator(self.page, self.config, "ad", "投放广告赚收益")))
        self.assertFalse(checked(option_locator(self.page, self.config, "schedule", "定时发布")))
        self.assertFalse(cover_verified(self.page, self.config))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "test.png"
            p.write_bytes(b"test image fixture")
            self.assertTrue(cover_prepare(self.page, self.config, p))

    def test_publish_once_confirmed_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "journal.json"
            answer = publish_once(self.page, self.config, path, "测试账号", "测试标题", "测试正文")
            self.assertIn("已看到提交成功", answer)
            self.assertEqual(read_journal(path)[0]["state"], "submitted")
            self.assertEqual(self.page.evaluate("window.clicks"), 1)
            with self.assertRaises(Stop):
                publish_once(self.page, self.config, path, "测试账号", "测试标题", "测试正文")
            self.assertEqual(self.page.evaluate("window.clicks"), 1)
            self.assertTrue(duplicate(read_journal(path), "测试账号", "其他标题", "测试正文"))

    def test_timeout_before_confirmation_is_recorded(self):
        def fail():
            raise RuntimeError("模拟点击超时")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "journal.json"
            with self.assertRaises(RuntimeError):
                publish_once(self.page, self.config, path, "测试账号", "测试标题", "测试正文", actual_click=fail)
            self.assertEqual(read_journal(path)[0]["state"], "attempted_unconfirmed")
            with self.assertRaises(Stop):
                publish_once(self.page, self.config, path, "测试账号", "测试标题", "测试正文")

    def test_multiple_title_controls_fail(self):
        self.page.locator("body").evaluate("(e) => e.insertAdjacentHTML('beforeend','<textarea placeholder=标题></textarea>')")
        self.assertIsNone(editor_fields(self.page, self.config))

    def test_unknown_option_no_guess(self):
        self.page.locator("#ad").evaluate("(e)=>e.remove()")
        self.assertFalse(settings(self.page, self.config, True, change=False)["投放广告赚收益"])


if __name__ == "__main__":
    unittest.main()
