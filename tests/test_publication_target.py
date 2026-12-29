import json
import unittest

import test_article_bundle as fixtures
from article_bundle import owner_upload_bundle
from toutiao import Stop, digest, publication_target


class PublicationTargetTests(unittest.TestCase):
    def test_ledger_request_requires_exact_owner_and_version(self):
        fixture = fixtures.BundleTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        root = fixture.root
        article = owner_upload_bundle(root, fixture.name)
        state = root / "state"
        state.mkdir()
        request = state / "preflight-request.json"
        request.write_text('{"request":"inspect-test-publication"}')
        self.assertEqual(publication_target(root, "fixture"), "少用社交媒体，多修本心")
        request.write_text('{"request":"inspect-test-publication","run":"123:1"}')
        row = dict(run="123:1", account_hash=digest("fixture"), folder=fixture.name,
                   bundle=article["digest"], title_hash=article["title_hash"])
        ledger = state / "publish-ledger.json"
        ledger.write_text(json.dumps([row]))
        self.assertEqual(publication_target(root, "fixture"), article["title"])
        with self.assertRaises(Stop):
            publication_target(root, "other")
        ledger.write_text(json.dumps([row, row]))
        with self.assertRaises(Stop):
            publication_target(root, "fixture")
        ledger.write_text(json.dumps([row]))
        article["body"].write_text(fixture.text + "\n")
        with self.assertRaises(Stop):
            publication_target(root, "fixture")
