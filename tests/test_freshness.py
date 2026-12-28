import base64,json,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from freshness import verify_current_folder,run_guard_server,require_fresh,VERIFIED_TEST,VERIFIED_WORK
from toutiao import Stop
FOLDER="2026-12-28-示例"
TREE="a"*40

def gate(enabled=True):
    return {"encoding":"base64","content":base64.b64encode(json.dumps({"enabled":enabled,"verified_test":VERIFIED_TEST,"verified_work":VERIFIED_WORK}).encode()).decode()}

class FreshnessTests(unittest.TestCase):
    def ledger(self,listing,enabled=True):
        x=Mock()
        x.url="https://api.github.com/repos/example/private/contents/state/publish-ledger.json"
        x.request.side_effect=[gate(enabled),listing]
        return x

    @patch("freshness.subprocess.check_output",return_value=TREE+"\n")
    def test_exact_tree_survives_unrelated_commit_or_folder(self,git):
        self.assertTrue(verify_current_folder(Path("."),FOLDER,self.ledger([{"name":FOLDER,"type":"dir","sha":TREE},{"name":"unrelated","type":"dir","sha":"b"*40}])))
    @patch("freshness.subprocess.check_output",return_value=TREE+"\n")
    def test_modified_or_deleted_folder_stops(self,git):
        for rows in ([],[{"name":FOLDER,"type":"dir","sha":"b"*40}],[{"name":FOLDER,"type":"file","sha":TREE}]):
            with self.assertRaises(Stop):verify_current_folder(Path("."),FOLDER,self.ledger(rows))
    @patch("freshness.subprocess.check_output",return_value=TREE+"\n")
    def test_disabled_or_unavailable_gate_stops(self,git):
        with self.assertRaises(Stop):verify_current_folder(Path("."),FOLDER,self.ledger([],False))
        x=self.ledger([]);x.request.side_effect=Stop("remote unavailable")
        with self.assertRaises(Stop):verify_current_folder(Path("."),FOLDER,x)
    def test_two_phases_and_one_use_response(self):
        with tempfile.TemporaryDirectory() as td:
            stop=threading.Event()
            checker=Mock(side_effect=[True,False])
            t=threading.Thread(target=run_guard_server,args=(td,checker,stop))
            t.start()
            try:
                require_fresh(td,"before-preview",timeout=2)
                with self.assertRaises(Stop):require_fresh(td,"before-preview",timeout=2)
                with self.assertRaises(Stop):require_fresh(td,"before-confirm",timeout=2)
                self.assertEqual(checker.call_count,2)
            finally:stop.set();t.join()
    def test_no_parent_answer_stops(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(Stop):require_fresh(td,"before-preview",timeout=.1)
