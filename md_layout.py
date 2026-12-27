"""Ordered Markdown-to-editor rendering using only standard visible UI/clipboard operations."""
from __future__ import annotations

import time

from article_bundle import expected_sequence, asset_path, Block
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
    # Give the live framework a short chance to settle its native selection.
    for _ in range(6):
        if body.evaluate("""e=>{
          e.focus({preventScroll:true});
          const last=e.lastElementChild;
          const target=last && ['P','DIV','H1','H2','H3','BLOCKQUOTE'].includes(last.tagName) && !last.querySelector('img') ? last : e;
          const r=document.createRange();r.selectNodeContents(target);r.collapse(false);
          const s=window.getSelection();s.removeAllRanges();s.addRange(r);
          return s.isCollapsed && e.contains(s.anchorNode) && (e===document.activeElement||e.contains(document.activeElement));
        }"""):
            return
        time.sleep(.2)
    raise Stop("正文末尾光标未验证，停止。")

def new_paragraph(body):
    # Reuse an existing terminal empty paragraph, otherwise create one via
    # native Enter. Check selection again before clipboard paste.
    if body.evaluate("e=>{const p=e.lastElementChild;return !!(p && ['P','DIV'].includes(p.tagName) && !p.innerText.trim() && !p.querySelector('img'));}"):
        return
    body.page.keyboard.press("Enter")
    focus_end(body)


def paste_html_block(page,body,b,restoration_slot=None):
    """Use native paste so headings/emphasis/link semantics are delivered together."""
    try:
        page.context.grant_permissions(["clipboard-read","clipboard-write"], origin="https://mp.toutiao.com")
        page.evaluate("""async ({markup,plain}) => await navigator.clipboard.write([new ClipboardItem({
              'text/html':new Blob([markup],{type:'text/html'}),
              'text/plain':new Blob([plain],{type:'text/plain'})
            })])""", {"markup":b.html,"plain":b.text})
        if restoration_slot is None:
            focus_end(body)
        else:
            if not restoration_slot.evaluate("""e=>{
              if(e.tagName!=='P' || e.innerText.trim() || e.querySelector('img'))return false;
              e.parentElement.focus({preventScroll:true});
              const r=document.createRange();r.selectNodeContents(e);r.collapse(true);
              const s=window.getSelection();s.removeAllRanges();s.addRange(r);
              return s.isCollapsed && e.contains(s.anchorNode);
            }"""):
                raise Stop("插图后还原段落光标未确认，停止。")
        for _ in range(8):
            if body.evaluate("e=>{const s=window.getSelection();return !!(s?.isCollapsed && e.contains(s.anchorNode));}"):
                break
            if restoration_slot is not None:
                raise Stop("插图后还原段落光标未确认，停止。")
            focus_end(body)
            time.sleep(.1)
        else:
            raise Stop("原生粘贴前编辑器选区未确认，停止。")
        page.keyboard.press("ControlOrMeta+v")
    except PWError:
        raise Stop("浏览器 HTML 粘贴未确认；不尝试覆盖编辑器或降级为不完整文章。") from None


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
    # A contiguous Markdown text section is one rich-text paste, including its
    # native paragraph boundaries. This avoids needless clipboard/focus races.
    groups=[]
    for item in bundle["blocks"]:
        if groups and item.kind=="text" and groups[-1][0].kind=="text":
            groups[-1].append(item)
        else:
            groups.append([item])
    for i,group in enumerate(groups):
        block=group[0] if group[0].kind=="image" else Block("text","\n".join(x.text for x in group),"\n".join(x.html for x in group))
        official(page);security(page,c)
        focus_end(body)
        # New paragraph, not a batch attachment: preserve source position.
        if i:
            new_paragraph(body)
        if block.kind=="text":
            paste_html_block(page,body,block)
            print("TT_STAGE=TEXT_BLOCK_PASTED")
        else:
            upload(page,body,c,asset_path(bundle["folder"],block.asset))
            # The live editor sometimes replaces the preceding paragraph when
            # confirming an image. Recover only that exact, observable mutation.
            if expected and expected[-1].kind=="text":
                before=expected_sequence(expected+[block])
                missing=expected_sequence(expected[:-1]+[block])
                observed=editor_sequence(body)
                if observed!=before and observed==missing:
                    candidate=body.evaluate("""e=>{
                      const kids=Array.from(e.children);
                      const images=kids.map((x,i)=>x.querySelector('img:not(.img-loading-container img)')?i:-1).filter(i=>i>=0);
                      const last=images.at(-1),p=kids[last-1];
                      return {index:(p && p.tagName==='P' && !p.innerText.trim() && !p.querySelector('img'))?last-1:-1,
                              count:kids.length,image_index:last??-1,previous_tag:p?.tagName||'',previous_length:(p?.innerText||'').trim().length};
                    }""")
                    print("TT_UPLOAD_UI_JSON="+__import__("json").dumps({"restore_slot":candidate}))
                    if candidate["index"]<0:
                        print("TT_STAGE=RESTORE_SLOT_UNVERIFIED")
                        raise Stop("插图导致上一段缺失，但未找到可核实的还原位置，停止。")
                    slot=body.locator(":scope > *").nth(candidate["index"])
                    if slot.count()!=1 or not slot.evaluate("e=>e.tagName==='P' && !e.innerText.trim() && !e.querySelector('img')"):
                        print("TT_STAGE=RESTORE_LOCATOR_UNVERIFIED")
                        raise Stop("插图后还原段落定位不一致，停止。")
                    # Set only the browser's standard DOM caret in the verified
                    # empty paragraph. No ProseMirror internals or content mutation.
                    if not slot.evaluate("""e=>{
                      const root=e.parentElement;
                      root.focus();
                      const range=document.createRange();
                      range.selectNodeContents(e);range.collapse(true);
                      const sel=window.getSelection();
                      sel.removeAllRanges();sel.addRange(range);
                      return sel.isCollapsed && e.contains(sel.anchorNode);
                    }"""):
                        print("TT_STAGE=RESTORE_CARET_UNVERIFIED")
                        raise Stop("插图后还原段落光标未确认，停止。")
                    paste_html_block(page,body,expected[-1],restoration_slot=slot)
                    print("TT_STAGE=PREVIOUS_PARAGRAPH_RESTORED")
        expected.extend(group)
        for _ in range(10):
            if editor_sequence(body)==expected_sequence(expected):
                break
            time.sleep(.3)
        else:
            actual=editor_sequence(body);target=expected_sequence(expected)
            print("TT_STAGE=LAYOUT_READBACK_MISMATCH")
            print("TT_UPLOAD_UI_JSON="+__import__("json").dumps({"block":i+1,"actual_lengths":[-1 if x=="<IMAGE>" else len(x) for x in actual],"expected_lengths":[-1 if x=="<IMAGE>" else len(x) for x in target]}))
            raise Stop(f"Markdown 第 {i+1} 个块读回顺序或文本不一致；停止且保留草稿。")
    if normalized(value(title))!=normalized(bundle["title"]) or editor_sequence(body)!=expected_sequence(bundle["blocks"]):
        raise Stop("图文最终顺序和标题未通过核对。")
    images=ready_images(body)
    if len(images)!=sum(x.kind=="image" for x in bundle["blocks"]):
        raise Stop("正文图片数量不一致。")
    return {"verified":True,"blocks":len(bundle["blocks"]),"images":len(images)}
