import os,tempfile,unittest
from pathlib import Path
from playwright.sync_api import sync_playwright
from article_bundle import human_ready_bundle,expected_sequence
from md_layout import fill_markdown,editor_sequence
from toutiao import load_config,editor_fields
import test_article_bundle as fixtures
PNG=fixtures.PNG

HTML="""<!doctype html><meta charset=utf-8>
<div id=account>测试账号</div>
<textarea placeholder="标题"></textarea>
<div class=ProseMirror contenteditable=true style="min-height:100px"></div>
<button id=inline>图片</button><input id=files type=file hidden>
<script>
document.querySelector('#inline').onclick=()=>{};
document.querySelector('#files').onchange=()=>{
 const body=document.querySelector('.ProseMirror');
 const anchor=Array.from(body.children).find(x=>x.innerText.trim()==='TT_IMAGE_ANCHOR_7E2C');
 if(!anchor)throw new Error('missing verified fixture image anchor');
 anchor.remove();
 const i=document.createElement('img');i.src='https://mp.toutiao.com/test-image.png';i.alt='fixture';
 body.append(i);const loader=document.createElement('div');loader.className='img-loading-container default';const placeholder=document.createElement('img');placeholder.className='error';placeholder.src='https://mp.toutiao.com/test-image.png';loader.append(placeholder);body.append(loader);const p=document.createElement('p');p.innerHTML='<br>';body.append(p);
 body.focus();let r=document.createRange();r.selectNodeContents(p);r.collapse(true);let s=window.getSelection();s.removeAllRanges();s.addRange(r);
};
</script>"""

class LayoutTests(unittest.TestCase):
    def test_markdown_geometry_order_and_no_markers(self):
        fixture=fixtures.BundleTests();fixture.setUp()
        try:
            bundle=human_ready_bundle(fixture.root,fixture.name)
            config=load_config(None)
            config["inline_image_button"]=["#inline"]
            config["inline_image_input"]=["#files"]
            with sync_playwright() as pw:
                kw={"headless":True}
                if os.getenv("TEST_CHROMIUM"):kw["executable_path"]=os.environ["TEST_CHROMIUM"]
                b=pw.chromium.launch(**kw)
                try:
                    context=b.new_context()
                    context.route("**/*",lambda route:route.abort())
                    context.route("https://mp.toutiao.com/**",lambda route: route.fulfill(status=200,content_type="image/png",body=PNG) if route.request.url.endswith(".png") else route.fulfill(status=200,content_type="text/html; charset=utf-8",body=HTML))
                    page=context.new_page()
                    page.goto("https://mp.toutiao.com/")
                    fields=editor_fields(page,config)
                    report=fill_markdown(page,fields,bundle,config)
                    self.assertEqual(report["images"],2)
                    self.assertEqual(editor_sequence(fields[1]),expected_sequence(bundle["blocks"]))
                    self.assertEqual(fields[1].locator("strong").count(),1)
                    self.assertEqual(fields[1].locator("h2").count(),1)
                    self.assertNotIn("asset/01",fields[1].inner_text())
                    self.assertNotIn("TT_IMAGE_ANCHOR_7E2C",fields[1].inner_text())
                finally:b.close()
        finally:fixture.tearDown()

if __name__=="__main__":unittest.main()
