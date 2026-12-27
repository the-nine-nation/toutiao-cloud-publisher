"""Regression for explicit cancel/unknown feedback; synthetic browser only."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from toutiao import security, Stop, publish_once, read_journal, load_config


class VerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        kw = {"headless":True}
        if os.getenv("TEST_CHROMIUM"):
            kw["executable_path"]=os.environ["TEST_CHROMIUM"]
        elif os.getenv("TEST_BROWSER_CHANNEL"):
            kw["channel"]=os.environ["TEST_BROWSER_CHANNEL"]
        cls.browser=cls.pw.chromium.launch(**kw)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.page=self.browser.new_page()
        self.addCleanup(self.page.close)

    def test_verification_after_first_click_never_clicks_second(self):
        self.page.set_content('''
          <button id="publish" onclick="document.querySelector('dialog').showModal()">立即发布</button>
          <dialog><h2>手机验证</h2><button id="second" onclick="window.secondClicked=true">确认</button></dialog>''')
        c=load_config(None)
        c["submit_confirm"]=["#second"]
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"journal.json"
            with self.assertRaises(Stop):
                publish_once(self.page,c,path,"fake","测试标题","测试正文")
            self.assertFalse(self.page.evaluate("window.secondClicked || false"))
            self.assertEqual(read_journal(path)[0]["state"],"clicked_unconfirmed")

    def test_unknown_feedback_blocks_duplicate(self):
        self.page.set_content('<button onclick="window.clicks=(window.clicks||0)+1">立即发布</button>')
        with tempfile.TemporaryDirectory() as td, patch("toutiao.time.sleep"):
            path=Path(td)/"journal.json"
            c=load_config(None)
            self.assertIn("未确认",publish_once(self.page,c,path,"fake","测试标题","测试正文"))
            with self.assertRaises(Stop):
                publish_once(self.page,c,path,"fake","测试标题","测试正文")
            self.assertEqual(self.page.evaluate("window.clicks"),1)
            self.assertEqual(read_journal(path)[0]["state"],"clicked_unconfirmed")


if __name__ == "__main__":
    unittest.main()
