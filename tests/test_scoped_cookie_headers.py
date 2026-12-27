import json, tempfile, unittest
from pathlib import Path
from toutiao import read_cookies, Stop, HOME
class ScopedHeaders(unittest.TestCase):
    def read(self,value):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"cookies.json"
            p.write_text(json.dumps(value));p.chmod(0o600)
            return read_cookies(p)
    def test_separate_hosts(self):
        c=self.read({"cookie_headers":{"mp.toutiao.com":"session=creator","image-tt-private.toutiao.com":"session=media"}})
        self.assertEqual([(x["url"],x["value"]) for x in c],[(HOME,"creator"),("https://image-tt-private.toutiao.com/","media")])
    def test_reject_other_hosts(self):
        with self.assertRaises(Stop):
            self.read({"cookie_headers":{"mp.toutiao.com":"session=creator","example.org":"session=media"}})
    def test_no_cross_domain_expansion(self):
        c=self.read({"cookie_headers":{"mp.toutiao.com":"session=creator"}})
        self.assertEqual(len(c),1);self.assertEqual(c[0]["url"],HOME)
