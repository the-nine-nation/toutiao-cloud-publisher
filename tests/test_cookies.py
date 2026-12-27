"""No real credentials: use synthetic cookie values in offline browser tests."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from playwright.sync_api import Error as PWError, sync_playwright
from toutiao import Stop, import_cookies, read_cookies, main, browser_profile, cookies_from_header

DUMMY = {"name": "fixture_session", "value": "synthetic-demo-only", "domain": ".toutiao.com",
         "path": "/", "secure": True, "httpOnly": True, "sameSite": "lax"}


def make_file(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")
    if os.name == "posix":
        path.chmod(0o600)
    return path


class CookieTests(unittest.TestCase):
    def test_format_array_and_storage_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "cookies.json"
            c = read_cookies(make_file(p, [DUMMY]))
            self.assertEqual(c[0]["sameSite"], "Lax")
            self.assertEqual(c, read_cookies(make_file(p, {"cookies": [DUMMY], "origins": []})))

    def test_request_header_safe_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "cookies.json"
            p.write_text("Cookie: fixture_one=foo%20bar; fixture_two=abc==", encoding="utf-8")
            if os.name == "posix":
                p.chmod(0o600)
            cookies = read_cookies(p)
            self.assertEqual(len(cookies), 2)
            self.assertEqual(cookies[1]["value"], "abc==")
            self.assertTrue(all(c["url"] == "https://mp.toutiao.com/" and c["httpOnly"] and c["secure"] for c in cookies))
            self.assertEqual(read_cookies(make_file(p, {"cookie":"fixture_one=foo%20bar; fixture_two=abc=="})), cookies)

    def test_devtools_label_wrap_and_duplicate(self):
        self.assertEqual(len(cookies_from_header("cookie\nfixture_one=foo;\n fixture_two=bar")), 2)
        self.assertEqual(len(cookies_from_header("Cookie: fixture_one=foo; fixture_one=foo")), 1)
        self.assertEqual(cookies_from_header('Cookie: fixture_one="foo"')[0]["value"], '"foo"')
        self.assertEqual(cookies_from_header('cookie: fixture_legacy={"name":"a b","count":2}')[0]["value"], '{"name":"a b","count":2}')
        self.assertEqual(cookies_from_header("cookie: fixture_legacy=a b,c")[0]["value"], "a b,c")
        with self.assertRaisesRegex(Stop, "COOKIE_HEADER_CONFLICTING_DUPLICATE"):
            cookies_from_header("a=one; a=two")
        with self.assertRaisesRegex(Stop, "COOKIE_HEADER_MULTIPLE_LINES"):
            cookies_from_header("Cookie: a=one\nAuthorization: unrelated")

    def test_header_rejects_injection_and_attributes(self):
        for bad in ("a=x; Domain=.example.com", "a=x" + chr(13) + chr(10) + "Cookie: b=y", "a=x; a=y", "{broken json}", "Set-Cookie: a=x", "a=x" + chr(9) + "y"):
            with self.assertRaises(Stop):
                cookies_from_header(bad)

    def test_reject_other_domain(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "cookies.json"
            with self.assertRaisesRegex(Stop, "非 toutiao.com"):
                read_cookies(make_file(p, [{**DUMMY, "domain": ".evil-toutiao.com"}]))

    def test_reject_expired_and_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "cookies.json"
            with self.assertRaisesRegex(Stop, "过期"):
                read_cookies(make_file(p, [{**DUMMY, "expirationDate": time.time() - 100}]))
            with self.assertRaisesRegex(Stop, "重复"):
                read_cookies(make_file(p, [DUMMY, DUMMY]))

    @unittest.skipIf(os.name != "posix", "POSIX permissions")
    def test_insecure_permissions_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make_file(Path(tmp) / "cookies.json", [DUMMY])
            p.chmod(0o644)
            with self.assertRaisesRegex(Stop, "权限过宽"):
                read_cookies(p)

    def test_error_redaction(self):
        ctx = MagicMock()
        ctx.add_cookies.side_effect = PWError("synthetic-demo-only should never appear")
        with self.assertRaises(Stop) as exc:
            import_cookies(ctx, [DUMMY])
        self.assertNotIn(DUMMY["value"], str(exc.exception))

    def test_cookie_mode_isolated_and_reusable(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "profile"
            profile.mkdir()
            (profile / "existing").write_text("fixture")
            with browser_profile(profile, True) as first:
                self.assertNotEqual(first, profile)
                self.assertEqual(list(first.iterdir()), [])
            self.assertFalse(first.exists())
            with browser_profile(profile, True) as second:
                self.assertNotEqual(first, second)
                self.assertEqual(list(second.iterdir()), [])
            self.assertTrue((profile / "existing").exists())
            self.assertFalse(second.exists())

    def test_headless_login_requires_check(self):
        with patch("toutiao.sync_playwright") as launch:
            self.assertEqual(main(["--headless", "login"]), 2)
        launch.assert_not_called()


class CookieBrowserTests(unittest.TestCase):
    def test_synthetic_cookie_in_persistent_headless_context(self):
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
            opts = {"headless": True}
            if os.getenv("TEST_CHROMIUM"):
                opts["executable_path"] = os.environ["TEST_CHROMIUM"]
            elif os.getenv("TEST_BROWSER_CHANNEL"):
                opts["channel"] = os.environ["TEST_BROWSER_CHANNEL"]
            profile = Path(tmp) / "profile"
            c = pw.chromium.launch_persistent_context(str(profile), **opts)
            try:
                cookie = {**DUMMY, "expires": int(time.time()) + 3600}
                p = make_file(Path(tmp) / "session.json", [cookie])
                import_cookies(c, read_cookies(p))
                import_cookies(c, cookies_from_header("Cookie: fixture_header=demo"))
                self.assertTrue(any(x["name"] == "fixture_header" for x in c.cookies("https://mp.toutiao.com/")))
                self.assertFalse(any(x["name"] == "fixture_header" for x in c.cookies("https://www.toutiao.com/")))
                result = c.cookies("https://mp.toutiao.com/")
                self.assertTrue(any(x["name"] == DUMMY["name"] and x["value"] == DUMMY["value"] for x in result))
            finally:
                c.close()
            # Persisted browser profile reopens with the synthetic cookie; no network request.
            c = pw.chromium.launch_persistent_context(str(profile), **opts)
            try:
                result = c.cookies("https://mp.toutiao.com/")
                self.assertTrue(any(x["name"] == DUMMY["name"] and x["value"] == DUMMY["value"] for x in result))
            finally:
                c.close()


if __name__ == "__main__":
    unittest.main()
