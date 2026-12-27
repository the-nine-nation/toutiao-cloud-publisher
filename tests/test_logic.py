"""Fast offline tests for the actual publishing and safety controller."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from toutiao import Stop, HOME, checked, duplicate, fill_article, load_config, main, publish_once, read_journal, settings


class LogicTests(unittest.TestCase):
    def test_fill_does_not_overwrite_nonmatching_draft(self):
        title, body = MagicMock(), MagicMock()
        with patch("toutiao.value", side_effect=["旧标题", "旧正文", "旧标题", "旧正文"]):
            with self.assertRaises(Stop):
                fill_article((title, body), "新标题", "新正文")
        title.fill.assert_not_called()
        body.fill.assert_not_called()

    def test_fill_and_verify(self):
        title, body = MagicMock(), MagicMock()
        with patch("toutiao.value", side_effect=["", "", "新标题", "新正文"]):
            fill_article((title, body), "新标题", "新正文")
        title.fill.assert_called_once_with("新标题")
        body.fill.assert_called_once_with("新正文")

    def test_ledger_persist_before_click_and_dedupe(self):
        page = MagicMock()
        btn, toast = MagicMock(), MagicMock()
        c = load_config(None)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "journal.json"
            def submit():
                self.assertEqual(read_journal(path)[0]["state"], "attempted_unconfirmed")
            with patch("toutiao.configured", side_effect=[btn, None, toast]), patch("toutiao.security"):
                result = publish_once(page, c, path, "账号", "新标题", "新正文", actual_click=submit)
            self.assertIn("已看到提交成功", result)
            self.assertEqual(read_journal(path)[0]["state"], "submitted")
            self.assertTrue(duplicate(read_journal(path), "账号", "改了标题", "新正文"))
            with self.assertRaises(Stop):
                publish_once(page, c, path, "账号", "新标题", "新正文")

    def test_timeout_never_retries(self):
        page, btn = MagicMock(), MagicMock()
        c = load_config(None)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "journal.json"
            with patch("toutiao.configured", side_effect=[btn, None]):
                with self.assertRaises(TimeoutError):
                    publish_once(page, c, path, "账号", "新标题", "新正文", actual_click=lambda: (_ for _ in ()).throw(TimeoutError()))
            self.assertEqual(read_journal(path)[0]["state"], "attempted_unconfirmed")
            with self.assertRaises(Stop):
                publish_once(page, c, path, "账号", "新标题", "新正文")

    def test_noninteractive_fails_without_review_and_config(self):
        self.assertEqual(main(["publish","--account","账号","--title","标题","--text","内容","--non-interactive"]), 2)

    def test_publish_requires_cover(self):
        self.assertEqual(main(["publish","--account","账号","--title","标题","--text","内容"]), 2)

    def test_option_state(self):
        loc = MagicMock()
        loc.evaluate.return_value = True
        self.assertIs(checked(loc), True)
        self.assertIsNone(checked(None))

    def test_status_stale_prevents_click(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "journal.json"
            callback = MagicMock()
            with patch("toutiao.configured", side_effect=[MagicMock(), MagicMock()]):
                with self.assertRaises(Stop):
                    publish_once(MagicMock(), load_config(None), path, "账号", "新标题", "新正文", actual_click=callback)
            callback.assert_not_called()
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
