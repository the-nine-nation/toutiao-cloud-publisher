from pathlib import Path
import tempfile, unittest
from immediate_publish import folders_from_paths, UploadLedger, Stop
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
