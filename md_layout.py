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
    return body.evaluate("""e => Array.from(e.querySelectorAll('img')).map(img=>({
        loaded:img.complete && img.naturalWidth>0 && img.naturalHeight>0,
        src_kind:img.currentSrc.startsWith('https://')?'https':img.currentSrc.startsWith('http://')?'http':img.currentSrc.startsWith('blob:')?'blob':img.currentSrc.startsWith('data:')?'data':'other'
    }))""")


def focus_end(body):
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


def inline_upload(page,body,c,path):
    """Upload via observed editor toolbar, never via private HTTP API."""
    toolbar=configured(page,c,"inline_image_button")
    if toolbar is None or not toolbar.is_enabled():
        raise Stop("正文图片按钮尚未唯一校准。未提交。")
    before=len(ready_images(body))
    toolbar.click(timeout=5000)
    # Dialog may let a user choose local file/input. Select only configured control.
    input_selector=c["inline_image_input"]
    loaded=False
    for sel in input_selector:
        loc=page.locator(sel)
        if loc.count()==1 and loc.evaluate("(e)=>e.matches('input[type=file]')"):
            loc.set_input_files(str(path),timeout=10000);loaded=True;break
    if not loaded:
        choose=configured(page,c,"inline_image_upload")
        if choose is not None:
            try:
                with page.expect_file_chooser(timeout=6000) as fc:
                    choose.click(timeout=5000)
                fc.value.set_files(str(path),timeout=10000);loaded=True
            except PWError:
                pass
    if not loaded:
        raise Stop("正文图片上传控件未确认；没有退回批量堆图或远程链接。")
    if c["inline_image_confirm"]:
        confirm=configured(page,c,"inline_image_confirm")
        if confirm is None or not confirm.is_enabled():raise Stop("图片确认控件未确认。")
        confirm.click(timeout=10000)
    for _ in range(30):
        security(page,c)
        ims=ready_images(body)
        if len(ims)==before+1 and ims[-1]["loaded"] and ims[-1]["src_kind"]=="https":
            return
        if len(ims)>before+1:raise Stop("正文图片新增数量不一致。停止。")
        time.sleep(.5)
    raise Stop("正文图片上传没有获得可读回确认（包括未完成的本地预览）；不重复上传。")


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
        else:
            upload(page,body,c,asset_path(bundle["folder"],block.asset))
        expected.append(block)
        for _ in range(10):
            if editor_sequence(body)==expected_sequence(expected):
                break
            time.sleep(.3)
        else:
            raise Stop(f"Markdown 第 {i+1} 个块读回顺序或文本不一致；停止且保留草稿。")
    if normalized(value(title))!=normalized(bundle["title"]) or editor_sequence(body)!=expected_sequence(bundle["blocks"]):
        raise Stop("图文最终顺序和标题未通过核对。")
    images=ready_images(body)
    if len(images)!=sum(x.kind=="image" for x in bundle["blocks"]):
        raise Stop("正文图片数量不一致。")
    return {"verified":True,"blocks":len(bundle["blocks"]),"images":len(images)}
