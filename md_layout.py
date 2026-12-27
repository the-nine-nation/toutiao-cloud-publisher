"""Ordered Markdown-to-editor rendering using only standard visible UI/clipboard operations."""
from __future__ import annotations

import time

from article_bundle import expected_sequence, asset_path
from toutiao import Stop, PWError, configured, official, security, value, normalized, verify_content


def editor_sequence(body):
    """Read the editor DOM in document order, excluding non-content controls."""
    return body.evaluate(r"""root => {
      const seq=[]; let buffer=[];
      const block=new Set(['P','DIV','H1','H2','H3','H4','H5','H6','LI','UL','OL','BLOCKQUOTE','FIGURE','FIGCAPTION','BR']);
      const flush=()=>{const t=buffer.join('').replace(/\s+/g,' ').trim();if(t)seq.push(t);buffer=[];};
      function visit(n){
        if(n.nodeType===Node.TEXT_NODE){buffer.push(n.nodeValue||'');return;}
        if(n.nodeType!==Node.ELEMENT_NODE)return;
        const e=n;
        // The real editor adds an error/loading UI beside the actual pgc-img.
        // Do not count these UI assets as manuscript images.
        if(e.matches('.img-loading-container') || e.closest('.img-loading-container'))return;
        // MASK is the editor-only overlay of the observed image widget, not a caption.
        if(e.tagName==='MASK' && e.parentElement?.querySelector('img'))return;
        if(e.tagName==='IMG'){flush();seq.push('<IMAGE>');return;}
        if(e.matches('button,script,style,[role=button],[aria-hidden=true]'))return;
        if(e.getAttribute('contenteditable')==='false' && !e.querySelector('img'))return;
        const isBlock=block.has(e.tagName);
        if(isBlock)buffer.push(' ');
        for(const child of e.childNodes)visit(child);
        if(isBlock)buffer.push(' ');
      }
      for(const n of root.childNodes)visit(n);
      flush();return seq;
    }""")


def ready_images(body):
    # Broken, placeholder and transient local preview images do not count as verified uploads.
    return body.evaluate("""e => Array.from(e.querySelectorAll('img')).filter(img=>!img.closest('.img-loading-container')).map(img=>({
        loaded:img.complete && img.naturalWidth>0 && img.naturalHeight>0,
        classes:Array.from(img.classList||[]).slice(0,6),
        parent_classes:Array.from(img.parentElement?.classList||[]).slice(0,6),
        src_kind:img.currentSrc.startsWith('https://')?'https':img.currentSrc.startsWith('http://')?'http':img.currentSrc.startsWith('blob:')?'blob':img.currentSrc.startsWith('data:')?'data':'other'
    }))""")


def focus_end(body):
    body.press("ControlOrMeta+End")
    if not body.evaluate("(e) => e === document.activeElement || e.contains(document.activeElement)"):
        body.click(timeout=5000)
        body.press("ControlOrMeta+End")
    if not body.evaluate("(e) => e === document.activeElement || e.contains(document.activeElement)"):
        raise Stop("正文编辑器未获得焦点。停止图文填入。")


def paste_html_block(page,body,b):
    """Use native paste so headings/emphasis/link semantics are delivered together."""
    try:
        page.context.grant_permissions(["clipboard-read","clipboard-write"], origin="https://mp.toutiao.com")
        page.evaluate("""async ({markup,plain}) => await navigator.clipboard.write([new ClipboardItem({
              'text/html':new Blob([markup],{type:'text/html'}),
              'text/plain':new Blob([plain],{type:'text/plain'})
            })])""", {"markup":b.html,"plain":b.text})
        body.press("ControlOrMeta+v")
    except PWError:
        raise Stop("浏览器 HTML 粘贴未确认；不尝试覆盖编辑器或降级为不完整文章。") from None


IMAGE_ANCHOR = "TT_IMAGE_ANCHOR_7E2C"

def image_anchor(body):
    """Use a temporary paragraph as the editor's replace-on-image target."""
    if IMAGE_ANCHOR in body.inner_text():
        raise Stop("图片临时占位符已存在，停止。")
    body.page.keyboard.insert_text(IMAGE_ANCHOR)
    # The live editor replaces its most recent nonempty paragraph when an image
    # is confirmed. Verify that the paragraph it can replace is only the marker.
    if not body.evaluate("""(e,marker)=>{
      const s=window.getSelection(),n=s?.anchorNode;
      const block=n?.nodeType===Node.TEXT_NODE?n.parentElement:n;
      const p=block?.closest('p,div');
      return !!(s?.isCollapsed && p && p.parentElement===e && p.innerText.trim()===marker);
    }""",IMAGE_ANCHOR):
        raise Stop("图片临时独立段落未验证，停止。")

def layout_metadata(body):
    # Never return manuscript text; the structural metadata identifies editor UI.
    return body.evaluate("""e=>Array.from(e.children).slice(-12).map(x=>({
      tag:x.tagName,classes:Array.from(x.classList).slice(0,8),length:(x.innerText||'').trim().length,
      img_count:x.querySelectorAll('img').length,
      children:Array.from(x.children).slice(0,8).map(z=>({tag:z.tagName,classes:Array.from(z.classList).slice(0,8),length:(z.innerText||'').trim().length,editable:z.getAttribute('contenteditable')}))
    }))""")

def inline_upload(page,body,c,path):
    """Upload via observed editor toolbar, never via private HTTP API."""
    toolbar=configured(page,c,"inline_image_button")
    if toolbar is None or not toolbar.is_enabled():
        raise Stop("正文图片按钮尚未唯一校准。未提交。")
    from upload_ui import upload_file, await_upload, verify_uploaded_image
    before=len(ready_images(body))
    toolbar.click(timeout=5000)
    upload_file(page,c,path,c["inline_image_input"])
    cache={}
    def done():
        ims=ready_images(body)
        if len(ims)>before+1:
            print("TT_UPLOAD_UI_JSON="+__import__("json").dumps({"before":before,"image_count":len(ims),"images":ims}))
            raise Stop("正文图片新增数量不一致。停止。")
        if len(ims)!=before+1 or ims[-1]["src_kind"]!="https":
            return False
        if ims[-1]["loaded"]:return True
        loc=body.locator("img:not(.img-loading-container img)")
        return loc.count()==before+1 and verify_uploaded_image(page,loc.last,path,cache)
    await_upload(page,c,done)
    print("TT_STAGE=BODY_IMAGE_VERIFIED")


def fill_markdown(page,fields,bundle,c,upload=inline_upload):
    """Insert and verify each ordered block. Never publish here."""
    title,body=fields
    if normalized(value(title)) or editor_sequence(body):
        raise Stop("编辑器非空，拒绝覆盖或重复插图。")
    title.fill(bundle["title"])
    body.click(timeout=5000)
    expected=[]
    for i,block in enumerate(bundle["blocks"]):
        official(page);security(page,c)
        focus_end(body)
        # New paragraph, not a batch attachment: preserve source position.
        if i:
            body.press("Enter")
        if block.kind=="text":
            paste_html_block(page,body,block)
            print("TT_STAGE=TEXT_BLOCK_PASTED")
        else:
            if upload is inline_upload:
                print("TT_UPLOAD_UI_JSON="+__import__("json").dumps({"phase":"before_image","dom":layout_metadata(body)}))
                image_anchor(body)
            upload(page,body,c,asset_path(bundle["folder"],block.asset))
        expected.append(block)
        for _ in range(10):
            if editor_sequence(body)==expected_sequence(expected):
                break
            time.sleep(.3)
        else:
            actual=editor_sequence(body);target=expected_sequence(expected)
            print("TT_STAGE=LAYOUT_READBACK_MISMATCH")
            print("TT_UPLOAD_UI_JSON="+__import__("json").dumps({"block":i+1,"actual_lengths":[-1 if x=="<IMAGE>" else len(x) for x in actual],"expected_lengths":[-1 if x=="<IMAGE>" else len(x) for x in target]}))
            if block.kind=="image": print("TT_UPLOAD_UI_JSON="+__import__("json").dumps({"phase":"after_image","dom":layout_metadata(body)}))
            raise Stop(f"Markdown 第 {i+1} 个块读回顺序或文本不一致；停止且保留草稿。")
    if normalized(value(title))!=normalized(bundle["title"]) or editor_sequence(body)!=expected_sequence(bundle["blocks"]):
        raise Stop("图文最终顺序和标题未通过核对。")
    images=ready_images(body)
    if len(images)!=sum(x.kind=="image" for x in bundle["blocks"]):
        raise Stop("正文图片数量不一致。")
    return {"verified":True,"blocks":len(bundle["blocks"]),"images":len(images)}
