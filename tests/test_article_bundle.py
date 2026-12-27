from __future__ import annotations
import base64,json,tempfile,unittest
from pathlib import Path
from article_bundle import (parse_md,asset_path,expected_sequence,human_ready_bundle,BundleError,preview_html)
from ready_publish import select_added_folder
from unittest.mock import patch

PNG=base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZQmcAAAAASUVORK5CYII=")

class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.name="2026-12-27-demo"
        self.folder=self.root/"outbox"/self.name
        (self.folder/"asset").mkdir(parents=True)
        for n in ["cover.png","01.png","02.png"]:(self.folder/"asset"/n).write_bytes(PNG)
        self.text="# 测试文章标题\n\n第一段 **加粗**。\n\n![图1](asset/01.png)\n\n## 小标题\n\n第二段。\n\n![图2](asset/02.png)\n\n最后一段。\n"
        (self.folder/"article.md").write_text(self.text,encoding="utf8")
        self.ready={"ready":True,"reviewed":True,"checked_duplicates":True,"images_authorized":True,"human_written":True,"ai":False,"original":True,"first_release":True,"exclusive_72h":True,"cover":"asset/cover.png"}
        self.save()
    def tearDown(self):self.temp.cleanup()
    def save(self):(self.folder/"publish.ready.json").write_text(json.dumps(self.ready))
    def test_order_and_html(self):
        b=human_ready_bundle(self.root,self.name)
        self.assertEqual(expected_sequence(b["blocks"]),["第一段 加粗。","<IMAGE>","小标题 第二段。","<IMAGE>","最后一段。"])
        h=preview_html(b["title"],b["blocks"])
        self.assertLess(h.index("第一段"),h.index("asset/01.png"))
        self.assertLess(h.index("asset/01.png"),h.index("小标题"))
        self.assertLess(h.index("第二段"),h.index("asset/02.png"))
        self.assertIn("<strong>加粗</strong>",h)
    def test_digest_changes(self):
        old=human_ready_bundle(self.root,self.name)["digest"]
        (self.folder/"asset"/"02.png").write_bytes(PNG+b"fixture-change")
        self.assertNotEqual(old,human_ready_bundle(self.root,self.name)["digest"])
    def test_unsafe_remote_or_inline_images(self):
        for raw in ["# 标题\n\n![x](https://example.org/x.jpg)\n\n正文",
                    "# 标题\n\n![x](../a.png)\n\n正文",
                    "# 标题\n\n文字![x](asset/01.png)\n"]:
            with self.assertRaises(BundleError):parse_md(self.folder,raw)
    def test_missing_image_blocks(self):
        (self.folder/"asset"/"01.png").unlink()
        with self.assertRaises(BundleError):human_ready_bundle(self.root,self.name)
    def test_unreviewed_and_ai_original_rejected(self):
        self.ready["reviewed"]=False;self.save()
        with self.assertRaises(BundleError):human_ready_bundle(self.root,self.name)
        self.ready["reviewed"]=True;self.ready["ai"]=True;self.save()
        with self.assertRaises(BundleError):human_ready_bundle(self.root,self.name)
    def test_first_requires_exclusive(self):
        self.ready["exclusive_72h"]=False;self.save()
        with self.assertRaises(BundleError):human_ready_bundle(self.root,self.name)
    def test_ready_only_added_marker(self):
        event={"ref":"refs/heads/main","before":"1"*40,"after":"2"*40}
        with patch("ready_publish.subprocess.check_output",side_effect=["2"*40,b"outbox/2026-12-27-demo/publish.ready.json\x00"]):
            self.assertEqual(select_added_folder(self.root,event),self.name)
        with patch("ready_publish.subprocess.check_output",side_effect=["2"*40,b"outbox/2026-12-27-demo/article.md\x00"]):
            with self.assertRaises(Exception):select_added_folder(self.root,event)


if __name__=="__main__":unittest.main()
