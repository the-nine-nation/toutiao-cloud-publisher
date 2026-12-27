"""Image-dialog interaction with verified controls and bounded visible choices."""
import time, json, re, base64
from urllib.parse import urlparse
from toutiao import Stop, security, official, configured

def verify_uploaded_image(page, locator, original, cache):
    """Require a decoded HTTPS image within the official editor itself.

    A URL, thumbnail blob or failed image is not sufficient. Do not make a
    detached request to a private image host when normal rendering fails.
    """
    return locator.evaluate("""e => e.currentSrc.startsWith('https://')
        && e.complete && e.naturalWidth > 0 && e.naturalHeight > 0""") is True

def visible_exact_button(page, names, scope=None):
    # Never use partial names or generic submit controls. Match only rendered,
    # enabled buttons in a visible upload dialog, not the article or publisher footer.
    base=scope or page
    found=[]
    for name in names:
        q=base.get_by_role("button",name=re.compile(r"^"+re.escape(name)+r"(?:[（(]\d+[）)])?$"))
        for i in range(q.count()):
            el=q.nth(i)
            if el.is_visible() and el.is_enabled():
                found.append(el)
    return found[0] if len(found)==1 else None

def upload_scope(page):
    # The actual editor exposed these exact inputs; find common ancestor with a
    # visible image upload UI without ever including the article body.
    q=page.locator("#upload-drag-input, div.btn-upload-handle.upload-handler > input[type=file]")
    for i in range(q.count()):
        loc=q.nth(i)
        if not loc.is_visible() and not loc.evaluate("(e)=>!!e.closest('.upload-handler')"):
            continue
        for level in range(1,9):
            a=loc.locator("xpath="+"../"*level+".")
            if a.count()!=1:continue
            if a.locator(".ProseMirror, .publish-footer").count():break
            if a.get_by_text("本地上传",exact=True).count() and a.get_by_text("上传图片",exact=True).count():
                return a
    return None

def upload_file(page,c,path,input_selectors):
    # Cover picker may default to pictures taken from the article. Select the
    # actual upload-tab only if one exact visible tab is present.
    if not any(page.locator(sel).count() for sel in input_selectors):
        tabs=page.get_by_text("上传图片",exact=True)
        visible=[tabs.nth(i) for i in range(tabs.count()) if tabs.nth(i).is_visible()]
        if len(visible)==1:
            visible[0].click(timeout=5000)
    for sel in input_selectors:
        q=page.locator(sel)
        try:q.first.wait_for(state="attached",timeout=5000)
        except Exception:continue
        if q.count()==1 and q.evaluate("(e)=>e.matches('input[type=file]')"):
            if "upload-handler" in sel and not q.evaluate("(e)=>!!e.closest('button')?.getClientRects().length"):
                continue
            q.set_input_files(str(path),timeout=10000)
            print("TT_STAGE=IMAGE_FILE_SELECTED")
            return
    raise Stop("图片上传弹窗未出现唯一文件控件。")

def await_upload(page,c,verified,confirm_names=("确定","确认","完成","插入","插入图片","确认插入","使用图片","添加图片","插入正文","确认添加","选定","使用","下一步","确定上传","保存")):
    # Use only the exact live, visible label inside the upload scope or a
    # visible modal; no guessed click or generic page-wide publish action.
    from playwright.sync_api import Error as PWError
    clicked=set()
    settle_until=0
    for _ in range(80):
        official(page);security(page,c)
        if verified():return
        if time.monotonic()<settle_until:
            time.sleep(.5);continue
        # Confirm button observed on the real platform after upload. Exact
        # scope and exact visible text are necessary; no generic submit button.
        direct=page.locator('.upload-image-panel:visible .footer .confirm-btns').get_by_role('button',name='确定',exact=True)
        if direct.count()==1 and direct.is_visible() and direct.is_enabled() and "upload_confirm" not in clicked:
            clicked.add("upload_confirm")
            direct.click(timeout=5000)
            print("TT_STAGE=IMAGE_DIALOG_CONFIRMED")
            settle_until=time.monotonic()+2.0
            time.sleep(.5)
            continue
        if direct.count()==1 and direct.is_visible() and not direct.is_enabled() and "upload_select" not in clicked:
            thumb=page.locator(".upload-image-panel:visible .upload-image-wrapper img")
            if thumb.count()==1 and thumb.is_visible() and thumb.evaluate("(e)=>e.complete && e.naturalWidth>0"):
                clicked.add("upload_select")
                thumb.click(timeout=5000)
                print("TT_STAGE=IMAGE_THUMBNAIL_SELECTED")
                time.sleep(.5)
                continue
        try:
            scope=upload_scope(page)
            btn=visible_exact_button(page,confirm_names,scope) if scope is not None else None
        except PWError:
            # Transient read-only query of a dialog that was just removed.
            time.sleep(.5);continue
        if scope is not None:
            if btn is not None:
                name=btn.inner_text().strip()
                if name not in clicked:
                    clicked.add(name)
                    btn.click(timeout=5000)
                    print("TT_STAGE=IMAGE_DIALOG_CONFIRMED")
        else:
            # Some uploaders replace the file dialog with a crop modal.
            dialogs=page.locator("[role=dialog]:visible, .byte-modal:visible")
            if dialogs.count()==1:
                btn=visible_exact_button(page,confirm_names,dialogs.first)
                if btn is not None:
                    name=btn.inner_text().strip()
                    if name not in clicked:
                        clicked.add(name);btn.click(timeout=5000)
                        print("TT_STAGE=IMAGE_DIALOG_CONFIRMED")
        time.sleep(.5)
    # Only safe control names and counts for next calibration, not user text or URLs.
    print("TT_STAGE=IMAGE_CONFIRMATION_UNVERIFIED")
    print("TT_UPLOAD_UI_JSON="+json.dumps({"content_images":page.locator(".ProseMirror").evaluate("""e=>Array.from(e.querySelectorAll('img')).map(x=>({loaded:x.complete && x.naturalWidth>0,complete:x.complete,classes:Array.from(x.classList||[]),parent:Array.from(x.parentElement?.classList||[]),scheme:x.currentSrc.startsWith('https://')?'https':'other'}))""") if page.locator(".ProseMirror").count()==1 else []}))
    qs=page.locator(".upload-image-panel:visible .footer .confirm-btns").get_by_role("button",name="确定",exact=True)
    print("TT_UPLOAD_UI_JSON="+json.dumps({"confirm_count":qs.count(),"confirm_visible":[qs.nth(i).is_visible() for i in range(qs.count())],"confirm_enabled":[qs.nth(i).is_enabled() for i in range(qs.count())]}))
    probe=page.evaluate(r"""() => {
      const safe=x=>/^[A-Za-z0-9_:-]{1,80}$/.test(x);
      const visible=e=>!!(e.getClientRects().length && getComputedStyle(e).visibility!=='hidden');
      const cls=e=>Array.from(e?.classList||[]).filter(safe).slice(0,8);
      const out=[];
      for(const e of document.querySelectorAll('button,[role=button],input[type=file],[class*=footer],[class*=dialog],[class*=modal],[class*=upload],[class*=crop]')){
        if(!visible(e)||e.closest('.ProseMirror'))continue;
        const tag=e.tagName.toLowerCase(); const txt=(e.innerText||'').trim();
        const label=(txt.length<=30 && /^(?:上传|插入|确定|确认|完成|选择|使用|添加|返回|取消|关闭|预览|发布|保存|已选|下一步|裁剪|选中|重新|继续|本地)/.test(txt))?txt:null;
        if(out.length<100 && (label || tag==='input' || tag==='button' || cls(e).some(x=>/dialog|modal|upload|crop/.test(x))))out.push({tag,classes:cls(e),label,disabled:!!e.disabled,parent:cls(e.parentElement),grandparent:cls(e.parentElement?.parentElement)});
      }
      const panel=document.querySelector('.upload-image-panel');
      const thumbs=panel?Array.from(panel.querySelectorAll('.upload-image-wrapper *, img')).filter(visible).slice(0,40).map(e=>({tag:e.tagName.toLowerCase(),classes:cls(e),parent:cls(e.parentElement),image_loaded:e.tagName==='IMG'?e.complete&&e.naturalWidth>0:null,aria_disabled:e.getAttribute('aria-disabled'),aria_checked:e.getAttribute('aria-checked')})):[];
      return {controls:out,thumbs,image_count:document.querySelectorAll('.ProseMirror img').length};
    }""")
    print("TT_UPLOAD_UI_JSON="+json.dumps(probe,ensure_ascii=False))
    raise Stop("图片没有获得上传完成和可读回确认，停止。")

def cover_upload(page,c,cover):
    mode=configured(page,c,"cover_mode")
    if mode is None:raise Stop("封面模式不可确认。")
    from toutiao import checked
    mode.scroll_into_view_if_needed(timeout=10000)
    if checked(mode) is not True:
        mode.click(timeout=10000)
    print("TT_STAGE=COVER_MODE_SINGLE")
    add=page.locator(".article-cover .article-cover-add")
    if add.count()!=1 or not add.is_visible():
        # Single-image mode may automatically populate the cover from the body.
        # The real editor exposes one thumbnail wrapper; use its normal edit UI,
        # never accept the automatically chosen image as the requested cover.
        selected=page.locator(".article-cover .article-cover-img-wrap")
        if selected.count()==1 and selected.is_visible():
            selected.scroll_into_view_if_needed(timeout=10000)
            print("TT_STAGE=COVER_EXISTING_THUMBNAIL")
            selected.hover(timeout=10000)
            print("TT_STAGE=COVER_THUMBNAIL_HOVERED")
            menu=selected.locator(".article-cover-img-menu")
            add=menu if menu.count()==1 and menu.is_visible() else selected
    if add.count()!=1 or not add.is_visible():
        scopes=page.locator(".article-cover")
        if scopes.count()==1:
            metadata=scopes.evaluate("""e=>Array.from(e.querySelectorAll('button,label,div,img,input,span')).filter(x=>x.getBoundingClientRect().width>0 && x.getBoundingClientRect().height>0).slice(0,100).map(x=>({
              tag:x.tagName,classes:Array.from(x.classList).slice(0,8),role:x.getAttribute('role'),
              text:['单图','三图','无封面','选择封面','添加封面','更换封面','编辑封面','修改封面','换一张','上传图片','设置封面','重新上传','添加图片'].includes((x.innerText||'').trim())?(x.innerText||'').trim():'',
              img_count:x.querySelectorAll('img').length,kind:x.tagName==='IMG'?(x.currentSrc.startsWith('https://')?'https':'other'):'',button:x.matches('button,[role=button]')
            }))""")
            print("TT_UPLOAD_UI_JSON="+json.dumps({"phase":"cover_controls","controls":metadata},ensure_ascii=False))
        raise Stop("单图封面添加控件不可确认。")
    existing=page.locator(".article-cover .article-cover-images img")
    old_url=existing.first.evaluate("e=>e.currentSrc||e.src") if existing.count()==1 else ""
    add.scroll_into_view_if_needed(timeout=10000)
    add.click(timeout=10000)
    print("TT_STAGE=COVER_EDIT_CLICKED")
    upload_file(page,c,cover,c["cover_input"])
    def done():
        # The thumbnail can disappear and be recreated after dialog confirmation.
        # Take one DOM snapshot rather than counting, then awaiting two locators.
        from playwright.sync_api import Error as PWError
        try:
            return page.evaluate("""old=>{
                const imgs=document.querySelectorAll('.article-cover .article-cover-images img');
                if(imgs.length!==1)return false;
                const e=imgs[0],src=e.currentSrc||e.src;
                return (!old||src!==old) && src.startsWith('https://') && e.complete
                    && e.naturalWidth>0 && e.naturalHeight>0;
            }""",old_url) is True
        except PWError:
            # Read-only transient DOM replacement. Never retry a click here.
            return False
    await_upload(page,c,done)
    for _ in range(6):
        if done():return True
        time.sleep(.25)
    return False
