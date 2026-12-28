"""Offline fixture for the real preview-to-confirm footer transition."""
import os,tempfile,unittest
from pathlib import Path
from playwright.sync_api import sync_playwright
from toutiao import load_config,publish_once,read_journal,Stop
HTML="""<!doctype html><meta charset=utf-8>
<div class="publish-footer inline-editor"><div class="garr-footer-publish-content publish-footer-content">
 <button class="byte-btn byte-btn-default publish-btn" id="preview">预览</button>
 <button class="byte-btn byte-btn-primary byte-btn-size-large publish-btn publish-btn-last" id="submit"><span>预览并发布</span></button>
</div></div><div role="status" id="receipt"></div>
<script>
let count=0;
document.querySelector('#submit').onclick=function(){
 count++;
 if(count===1){
   const node=document.createElement('div');
   node.setAttribute('role','button');node.className=this.className;
   const label=document.createElement('span');label.textContent='确认发布';node.append(label);
   node.style.display='inline-block';node.style.padding='10px';
   node.onclick=()=>{count++;document.querySelector('#receipt').textContent='已提交审核';};
   this.replaceWith(node);
 }
};
</script>"""
class FooterTests(unittest.TestCase):
    def test_exact_confirm_in_same_footer_and_no_repeat(self):
        with tempfile.TemporaryDirectory() as td,sync_playwright() as pw:
            kw={"headless":True}
            if os.getenv("TEST_CHROMIUM"):kw["executable_path"]=os.environ["TEST_CHROMIUM"]
            b=pw.chromium.launch(**kw)
            try:
                ctx=b.new_context()
                ctx.route("**/*",lambda route:route.abort())
                ctx.route("https://mp.toutiao.com/**",lambda route:route.fulfill(status=200,content_type="text/html; charset=utf-8",body=HTML))
                page=ctx.new_page()
                page.goto("https://mp.toutiao.com/")
                cfg=load_config(Path(__file__).resolve().parents[1]/"selectors.production.json")
                journal=Path(td)/"journal.json"
                publish_once(page,cfg,journal,"fixture-account","fixture title","fixture body")
                self.assertEqual(page.evaluate("count"),2)
                self.assertEqual(read_journal(journal)[-1]["state"],"submitted")
                with self.assertRaises(Stop):publish_once(page,cfg,journal,"fixture-account","fixture title","fixture body")
                self.assertEqual(page.evaluate("count"),2)
            finally:b.close()
