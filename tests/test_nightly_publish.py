from datetime import datetime, timezone, date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from ready_publish import select_today_folder, select_nightly, verify_approved_version, Stop
from unittest.mock import patch
from subprocess import CompletedProcess
class NightlyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        (self.root/"outbox").mkdir()
        self.day=date(2026,12,27)
    def add(self,name,ready=True):
        p=self.root/"outbox"/name
        p.mkdir()
        if ready:(p/"publish.ready.json").write_text("{}")
        return p
    def test_today_only(self):
        self.add("2026-12-26-past")
        self.add("2026-12-28-future")
        self.add("2026-12-27-draft",False)
        self.assertIsNone(select_today_folder(self.root,self.day))
        self.add("2026-12-27-稿件")
        self.assertEqual(select_today_folder(self.root,self.day),"2026-12-27-稿件")
    def test_duplicate_today(self):
        self.add("2026-12-27-a");self.add("2026-12-27-b")
        with self.assertRaises(Stop):select_today_folder(self.root,self.day)
    def test_utc_to_beijing_exact_time(self):
        self.add("2026-12-27-稿件")
        self.assertIsNone(select_nightly(self.root,datetime(2026,12,27,12,59,tzinfo=timezone.utc)))
        self.assertEqual(select_nightly(self.root,datetime(2026,12,27,13,0,tzinfo=timezone.utc)),"2026-12-27-稿件")
        self.assertEqual(select_nightly(self.root,datetime(2026,12,27,15,59,tzinfo=timezone.utc)),"2026-12-27-稿件")
        self.assertIsNone(select_nightly(self.root,datetime(2026,12,27,16,0,tzinfo=timezone.utc)))
    def test_symlink_marker_rejected(self):
        p=self.add("2026-12-27",False)
        (p/"publish.ready.json").symlink_to(self.root/"no")
        with self.assertRaises(Stop):select_today_folder(self.root,self.day)
    def test_approved_version_not_modified(self):
        with patch("ready_publish.subprocess.check_output",return_value="a"*40), patch("ready_publish.subprocess.run",return_value=CompletedProcess([],0)):
            verify_approved_version(self.root,"2026-12-27")
        with patch("ready_publish.subprocess.check_output",return_value="a"*40), patch("ready_publish.subprocess.run",return_value=CompletedProcess([],1)):
            with self.assertRaises(Stop):verify_approved_version(self.root,"2026-12-27")
