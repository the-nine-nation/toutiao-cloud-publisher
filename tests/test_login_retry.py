import io
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import call, patch

from cloud_job import run_browser


def failure(message):
    return subprocess.CompletedProcess([], 2, b"", message.encode())


NETWORK = failure("Page.goto: Timeout 45000ms exceeded private-value")
SUCCESS = subprocess.CompletedProcess([], 0, b"", b"")


class LoginRetryTests(unittest.TestCase):
    def simulate(self, results, action="check-login"):
        output = io.StringIO()
        with patch("cloud_job.time.sleep") as sleep, patch("cloud_job.subprocess.run", side_effect=results) as run, redirect_stdout(output):
            code = run_browser(action, Path("."), "private-cookie", "fixture")
        self.assertNotIn("private", output.getvalue())
        return code, run.call_count, sleep.call_args_list, output.getvalue()

    def test_transient_failure_then_recovery(self):
        code, count, waits, log = self.simulate([NETWORK, failure("net::ERR_CONNECTION_RESET"), SUCCESS])
        self.assertEqual((code, count, waits), (0, 3, [call(5), call(10)]))
        self.assertIn("AUTH_RETRY=2/3", log)
        self.assertIn("AUTH_DIAGNOSTIC=ACCOUNT_VERIFIED", log)

    def test_exhausted_stops_after_three_retries(self):
        code, count, waits, log = self.simulate([NETWORK] * 4)
        self.assertEqual((code, count, waits), (2, 4, [call(5), call(10), call(20)]))
        self.assertIn("AUTH_DIAGNOSTIC=SITE_ACCESS_OR_NETWORK_FAILED", log)

    def test_stop_as_soon_as_failure_is_not_network(self):
        for msg in ("头条号会话未登录或已过期", "出现安全验证", "当前无法唯一确认账号昵称",
                    "Cookie 已全部过期", "unknown private-value"):
            with self.subTest(message=msg):
                self.assertEqual(self.simulate([NETWORK, failure(msg)])[:3], (2, 2, [call(5)]))

    def test_never_replay_other_actions_or_ambiguous_timeout(self):
        for action in ("publish", "calibrate-draft", "inspect-editor"):
            with self.subTest(action=action):
                self.assertEqual(self.simulate([NETWORK], action)[:3], (2, 1, []))
        self.assertEqual(self.simulate([subprocess.TimeoutExpired([], 180)])[:3], (3, 1, []))
        self.assertEqual(self.simulate([SUCCESS])[:3], (0, 1, []))
