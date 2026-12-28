from pathlib import Path
import tempfile, unittest
from immediate_publish import folders_from_paths, UploadLedger, Stop, TEST_FOLDER, RECONCILED_TEST_RUN, FINAL_TEST_RUN, CONTINUING_TEST_RUN
from cloud_job import sha
from article_bundle import owner_upload_bundle, BundleError
import test_article_bundle as fixtures
from unittest.mock import patch
class ImmediateTests(unittest.TestCase):
    def test_folder_detection(self):
        self.assertEqual(folders_from_paths(["outbox/2026-12-27-文章/article.md","outbox/2026-12-27-文章/asset/cover.jpg","outbox/2026-12-27-文章/asset/sources.md","README.md"]),["2026-12-27-文章"])
        self.assertEqual(folders_from_paths(["outbox/README.md","outbox/2026-12-27/article.txt","outbox/2026-12-27/publish.ready.json"]),[])
        self.assertEqual(folders_from_paths(["outbox/2026-12-27-a/asset/01.jpg","outbox/2026-12-27-b/article.md"]),["2026-12-27-a","2026-12-27-b"])
    def test_owner_upload_without_marker(self):
        f=fixtures.BundleTests();f.setUp()
        try:
            (f.folder/"publish.ready.json").unlink()
            b=owner_upload_bundle(f.root,f.name)
            self.assertTrue(b["manifest"]["original"])
            self.assertTrue(b["manifest"]["first_release"])
            self.assertFalse(b["manifest"]["ai"])
        finally:f.tearDown()
    def test_known_ai_declined(self):
        f=fixtures.BundleTests();f.setUp()
        try:
            f.ready["ai"]=True;f.save()
            with self.assertRaises(BundleError):owner_upload_bundle(f.root,f.name)
        finally:f.tearDown()

    def test_reconciled_one_time_exception_retains_unknown(self):
        account="fixture account"
        article={"folder_name":TEST_FOLDER,"title_hash":"titlehash","body_hash":"bodyhash","digest":"bundlehash"}
        old={"account_hash":sha(account.encode()),"folder":TEST_FOLDER,"title_hash":"titlehash","body_hash":"bodyhash","bundle":"bundlehash","run":RECONCILED_TEST_RUN,"status":"unknown"}
        ledger=object.__new__(UploadLedger)
        rows=[old.copy()]
        with patch.object(ledger,"load",return_value=(rows,"version")),patch.object(ledger,"save") as save:
            with self.assertRaises(Stop):ledger.claim(account,"2026-12-28",article,"11:1")
            ledger.claim(account,"2026-12-28",article,"12:1",retry_of=RECONCILED_TEST_RUN)
            self.assertEqual(rows[0]["status"],"unknown")
            self.assertEqual(rows[1]["retry_of"],RECONCILED_TEST_RUN)
            self.assertEqual(rows[1]["status"],"attempted_unconfirmed")
            rows[1]["status"]="pre_submit_failed"
            with self.assertRaises(Stop):ledger.claim(account,"2026-12-28",article,"13:1",retry_of=RECONCILED_TEST_RUN)
            with self.assertRaises(Stop):ledger.claim(account,"2026-12-28",article,"14:1")
            self.assertEqual(save.call_count,1)
    def test_reconciled_exception_never_accepts_changed_bundle(self):
        account="fixture account"
        old={"account_hash":sha(account.encode()),"folder":TEST_FOLDER,"title_hash":"titlehash","body_hash":"bodyhash","bundle":"bundlehash","run":RECONCILED_TEST_RUN,"status":"unknown"}
        ledger=object.__new__(UploadLedger)
        with patch.object(ledger,"load",return_value=([old],"version")),patch.object(ledger,"save") as save:
            for bad in ({"folder_name":TEST_FOLDER,"title_hash":"titlehash","body_hash":"bodyhash","digest":"changed"}, {"folder_name":"2026-12-28-other","title_hash":"titlehash","body_hash":"bodyhash","digest":"bundlehash"}):
                with self.assertRaises(Stop):ledger.claim(account,"2026-12-28",bad,"12:1",retry_of=RECONCILED_TEST_RUN)
            save.assert_not_called()

    def test_final_reconciliation_requires_both_exact_prior_records(self):
        account="fixture account"
        article={"folder_name":TEST_FOLDER,"title_hash":"titlehash","body_hash":"bodyhash","digest":"bundlehash"}
        first={"account_hash":sha(account.encode()),"folder":TEST_FOLDER,"title_hash":"titlehash","body_hash":"bodyhash","bundle":"bundlehash","run":RECONCILED_TEST_RUN,"status":"unknown"}
        second=dict(first,run=FINAL_TEST_RUN,retry_of=RECONCILED_TEST_RUN)
        ledger=object.__new__(UploadLedger)
        rows=[first.copy(),second.copy()]
        with patch.object(ledger,"load",return_value=(rows,"version")),patch.object(ledger,"save") as save:
            with self.assertRaises(Stop):ledger.claim(account,"2026-12-28",article,"13:1",retry_of=RECONCILED_TEST_RUN)
            ledger.claim(account,"2026-12-28",article,"14:1",retry_of=FINAL_TEST_RUN)
            self.assertEqual([r["status"] for r in rows[:2]],["unknown","unknown"])
            self.assertEqual(rows[-1]["retry_of"],FINAL_TEST_RUN)
            rows[-1]["status"]="pre_submit_failed"
            with self.assertRaises(Stop):ledger.claim(account,"2026-12-28",article,"15:1",retry_of=FINAL_TEST_RUN)
            with self.assertRaises(Stop):ledger.claim(account,"2026-12-28",article,"16:1")
            self.assertEqual(save.call_count,1)
        with patch.object(ledger,"load",return_value=([first],"version")),patch.object(ledger,"save") as save:
            with self.assertRaises(Stop):ledger.claim(account,"2026-12-28",article,"17:1",retry_of=FINAL_TEST_RUN)
            save.assert_not_called()

    def test_continuing_reconciliation_requires_full_three_record_chain(self):
        account="fixture account"
        article={"folder_name":TEST_FOLDER,"title_hash":"titlehash","body_hash":"bodyhash","digest":"bundlehash"}
        first={"account_hash":sha(account.encode()),"folder":TEST_FOLDER,"title_hash":"titlehash","body_hash":"bodyhash","bundle":"bundlehash","run":RECONCILED_TEST_RUN,"status":"unknown"}
        second=dict(first,run=FINAL_TEST_RUN,retry_of=RECONCILED_TEST_RUN)
        third=dict(first,run=CONTINUING_TEST_RUN,retry_of=FINAL_TEST_RUN)
        ledger=object.__new__(UploadLedger)
        rows=[first,second,third]
        with patch.object(ledger,"load",return_value=(rows,"version")),patch.object(ledger,"save") as save:
            ledger.claim(account,"2026-12-28",article,"20:1",retry_of=CONTINUING_TEST_RUN)
            self.assertEqual([r["status"] for r in rows[:3]],["unknown"]*3)
            self.assertEqual(rows[-1]["retry_of"],CONTINUING_TEST_RUN)
            with self.assertRaises(Stop):ledger.claim(account,"2026-12-28",article,"21:1",retry_of=CONTINUING_TEST_RUN)
            self.assertEqual(save.call_count,1)
