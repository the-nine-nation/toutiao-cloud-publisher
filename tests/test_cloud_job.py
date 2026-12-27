import argparse
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch, MagicMock

from cloud_job import (Stop, bundle, sha, TZ, assert_publish_allowed, check_duplicate, GitHubLedger, login_diagnostic,
                       main, LEDGER)
from test_publisher import HTML
from playwright.sync_api import sync_playwright

TODAY = "2026-12-27"  # Sunday
NOW = datetime(2026,12,27,21,0,tzinfo=TZ)
ENV = {"GITHUB_ACTIONS":"true","GITHUB_REF":"refs/heads/main","GITHUB_EVENT_NAME":"workflow_dispatch",
       "ENABLE_PUBLISH":"true","GITHUB_RUN_ID":"123","GITHUB_RUN_ATTEMPT":"1","GITHUB_REPOSITORY":"owner/repo",
       "GH_TOKEN":"synthetic", "TOUTIAO_ACCOUNT":"TEST","TOUTIAO_COOKIES_JSON":"synthetic-redacted"}
CONFIG = {k:["#"+k] for k in ("account","cover_ready","cover_input","ad","ai","first","original",
                                  "schedule","sync","publish","security","success")}


def make_bundle(root, day=TODAY):
    p = root / "outbox" / day
    p.mkdir(parents=True)
    body = p / "article.txt"
    body.write_text("测试文章正文，仅用于模拟。",encoding="utf-8")
    cover = p / "cover.png"
    cover.write_bytes(b"fake cover fixture")
    m = {"date":day, "title":"测试文章标题", "body":body.name, "cover":cover.name, "ai":True,
         "sources":["https://example.org/fixture"], "cover_rights":"synthetic test fixture",
         "body_sha256":sha(body.read_bytes()), "cover_sha256":sha(cover.read_bytes())}
    (p / "manifest.json").write_text(json.dumps(m,ensure_ascii=False),encoding="utf-8")
    (root / "selectors.production.json").write_text(json.dumps(CONFIG))
    return p


class CloudGuards(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.folder = make_bundle(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def args(self):
        return argparse.Namespace(date=TODAY,approval_sha256=bundle(self.root,TODAY)["digest"],confirm_duplicates=True)

    def test_manifest_hash_and_tampering(self):
        a = self.args()
        with patch.dict("os.environ",ENV,clear=True),patch("cloud_job.local_now",return_value=NOW):
            assert_publish_allowed(a,self.root)
            (self.folder / "article.txt").write_text("changed")
            with self.assertRaisesRegex(Stop,"哈希"):
                assert_publish_allowed(a,self.root)

    def test_digest_includes_ai_and_rights(self):
        a = self.args()
        m = self.folder / "manifest.json"
        j=json.loads(m.read_text())
        j["ai"]=False
        m.write_text(json.dumps(j))
        with patch.dict("os.environ",ENV,clear=True),patch("cloud_job.local_now",return_value=NOW):
            with self.assertRaisesRegex(Stop,"审批摘要"):
                assert_publish_allowed(a,self.root)

    def test_disabled_wrong_branch_and_scheduled_publish(self):
        for key,bad in (("ENABLE_PUBLISH","false"),("GITHUB_REF","refs/heads/other"),("GITHUB_EVENT_NAME","schedule")):
            with patch.dict("os.environ",{**ENV,key:bad},clear=True),patch("cloud_job.local_now",return_value=NOW):
                with self.assertRaises(Stop):
                    assert_publish_allowed(self.args(),self.root)

    def test_monday_and_previous_day_blocked(self):
        with patch.dict("os.environ",ENV,clear=True),patch("cloud_job.local_now",return_value=datetime(2026,12,28,21,tzinfo=TZ)):
            with self.assertRaises(Stop):
                assert_publish_allowed(self.args(),self.root)

    def test_missing_prod_selectors_blocks_before_browser(self):
        (self.root/"selectors.production.json").unlink()
        with patch.dict("os.environ",ENV,clear=True),patch("cloud_job.local_now",return_value=NOW),patch("cloud_job.run_browser") as b:
            self.assertEqual(main(["publish","--date",TODAY,"--approval-sha256",self.args().approval_sha256,"--confirm-duplicates"],root=self.root),2)
        b.assert_not_called()

    def test_prior_attempt_blocks_same_day_or_text(self):
        article=bundle(self.root,TODAY)
        rows=[{"account_hash":sha(b"TEST"),"day":TODAY,"body_hash":"different","title_hash":"different","status":"unknown"}]
        with self.assertRaises(Stop):
            check_duplicate(rows,"TEST",TODAY,article)
        rows[0]["day"]="2026-12-26"
        rows[0]["body_hash"]=article["body_hash"]
        with self.assertRaises(Stop):
            check_duplicate(rows,"TEST",TODAY,article)
        check_duplicate(rows,"OTHER",TODAY,article)

    def test_durable_claim_before_click_and_unknown_result(self):
        timeline=[]
        ledger=MagicMock()
        ledger.claim.side_effect=lambda *x: timeline.append("durable claim")
        ledger.finish.side_effect=lambda *x: timeline.append(x[-1])
        def runner(action,*a,**kw):
            timeline.append(action)
            return 0 if action=="check-login" else 3
        with patch.dict("os.environ",ENV,clear=True),patch("cloud_job.local_now",return_value=NOW),patch("cloud_job.GitHubLedger",return_value=ledger),patch("cloud_job.run_browser",side_effect=runner):
            self.assertEqual(main(["publish","--date",TODAY,"--approval-sha256",self.args().approval_sha256,"--confirm-duplicates"],root=self.root),3)
        self.assertEqual(timeline,["check-login","durable claim","publish","unknown"])

    def test_failed_remote_claim_prevents_publish(self):
        ledger=MagicMock()
        ledger.claim.side_effect=Stop("模拟台账写入失败")
        with patch.dict("os.environ",ENV,clear=True),patch("cloud_job.local_now",return_value=NOW),patch("cloud_job.GitHubLedger",return_value=ledger),patch("cloud_job.run_browser",return_value=0) as runner:
            self.assertEqual(main(["publish","--date",TODAY,"--approval-sha256",self.args().approval_sha256,"--confirm-duplicates"],root=self.root),2)
        self.assertEqual(runner.call_count,1)
        self.assertEqual(runner.call_args.args[0],"check-login")

    def test_login_failure_prevents_claim(self):
        with patch.dict("os.environ",ENV,clear=True),patch("cloud_job.local_now",return_value=NOW),patch("cloud_job.GitHubLedger") as ledger,patch("cloud_job.run_browser",return_value=2):
            self.assertEqual(main(["publish","--date",TODAY,"--approval-sha256",self.args().approval_sha256,"--confirm-duplicates"],root=self.root),2)
        ledger.assert_not_called()

    def test_auth_diagnostic_redacts_secrets(self):
        self.assertEqual(login_diagnostic('无法读取 Cookie JSON 文件, private-value'), 'COOKIE_INVALID_FORMAT')
        self.assertEqual(login_diagnostic('Cookie 文件包含非 toutiao.com 域 sensitive-token'), 'COOKIE_WRONG_DOMAIN')
        self.assertEqual(login_diagnostic('头条号会话未登录或已过期'), 'SESSION_NOT_RECOGNIZED')
        self.assertEqual(login_diagnostic('private-value'), 'UNKNOWN_SAFE_STOP')

    def test_remote_cas_and_no_retry(self):
        client=GitHubLedger("owner/repo","synthetic")
        with patch.object(client,"load",return_value=([],"old-sha")),patch.object(client,"save") as save:
            client.claim("TEST",TODAY,bundle(self.root,TODAY),"123:1")
            rows,version,_=save.call_args.args
            self.assertEqual(version,"old-sha")
            self.assertEqual(rows[0]["status"],"attempted_unconfirmed")
            self.assertNotIn("TEST",str(rows))


if __name__ == "__main__":
    unittest.main()
