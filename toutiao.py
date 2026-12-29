"""今日头条个人号长图文发布助手。仅操作可见、获准使用的网页控件。"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import stat
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import Error as PWError, sync_playwright

HOME = "https://mp.toutiao.com/"
DEFAULT_PROFILE = Path.home() / ".toutiao-publisher" / "profile"
DEFAULT_SELECTORS = {
    "article_entry": [],
    "account": [],
    "title": ['textarea[placeholder*="标题"]', 'input[placeholder*="标题"]'],
    "body": ['.ProseMirror[contenteditable="true"]', '.tiptap[contenteditable="true"]',
             '[contenteditable="true"][role="textbox"]', '[contenteditable="true"]'],
    "cover_mode": [],
    "cover_input": [],
    "cover_upload": [],
    "cover_confirm": [],
    "cover_ready": [],
    "inline_image_button": [],
    "inline_image_input": [],
    "inline_image_upload": [],
    "inline_image_confirm": [],
    "praise": [],
    "network": [],
    "fiction": [],
    "ai": [],
    "ad": [],
    "first": [],
    "original": [],
    "schedule": [],
    "sync": [],
    "publish": [],
    "submit_confirm": [],
    "success": [],
    "security": [],
}


class Stop(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def normalized(s):
    # Preserve paragraph/word boundaries; normalize presentation-only whitespace.
    return "\n".join(re.sub(r"[\t \u00a0]+", " ", line).strip()
                     for line in s.replace("\r\n", "\n").replace("\r", "\n").split("\n")
                     if line.strip())


def validate_article(title, body):
    title = title.strip()
    body = body.strip()
    if not 2 <= len(title) <= 30 or "\n" in title or "\r" in title:
        raise Stop("标题需为单行 2–30 字（当前平台以实际计数为准）。")
    if not body:
        raise Stop("正文为空。")
    return title, body


def load_config(path):
    selectors = {k: list(v) for k, v in DEFAULT_SELECTORS.items()}
    if path:
        obj = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(obj, dict):
            raise Stop("配置文件必须是 JSON 对象。")
        for k, v in obj.items():
            if k not in selectors or not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
                raise Stop(f"未知配置项或格式错误：{k}（值必须为 CSS 选择器字符串数组）。")
            selectors[k] = v
    return selectors



def cookies_from_header(raw, target_url=HOME):
    """Import only a single Cookie request header for the official creator host.
    
    DevTools can copy the label and value on separate lines, or wrap cookie
    pairs at semicolons. Preserve all values; reject unrelated headers or
    conflicting duplicate names rather than guessing cookie paths.
    """
    def fail(code):
        raise Stop("COOKIE_HEADER_" + code + "（Cookie 请求头格式不合法）")

    if target_url not in (HOME,"https://image-tt-private.toutiao.com/"):
        fail("WRONG_TARGET_HOST")
    if not isinstance(raw, str):
        fail("NOT_TEXT")
    raw = raw.strip(" \t\r\n\ufeff")
    if not raw:
        fail("EMPTY")
    # Exactly one optional header name, case-insensitive, including DevTools
    # label on its own line. Never parse an entire curl command or header block.
    raw = re.sub(r"(?i)^cookie(?:[ \t]*:[ \t]*|[ \t]*\r?\n[ \t]*)", "", raw, count=1).strip()
    if not raw:
        fail("EMPTY")
    if "\x00" in raw:
        fail("INVALID_CONTROL")
    # Accept line wraps only at pair boundaries. This neither decodes nor
    # concatenates secret values split across lines or other header fields.
    raw = re.sub(r";[ \t]*(?:\r?\n[ \t]*)+", "; ", raw)
    raw = re.sub(r"[ \t]*(?:\r?\n[ \t]*)+;", ";", raw)
    if "\r" in raw or "\n" in raw:
        fail("MULTIPLE_LINES")
    pairs = raw.split(";")
    if pairs and not pairs[-1].strip():
        pairs.pop()
    cookies = []
    names = {}
    attrs = {"domain", "path", "expires", "max-age", "secure", "httponly", "samesite", "partitioned"}
    for part in pairs:
        name, sep, val = part.strip().partition("=")
        if not sep or not re.fullmatch(r"[!#$%&'*+.^_\x60|~0-9A-Za-z-]+", name) or name.lower() in attrs:
            fail("INVALID_NAME_OR_ATTRIBUTE")
        # Modern browsers accept some legacy non-RFC values. Keep the exact
        # printable value; the browser alone decides whether it is accepted.
        # Never accept control characters or broaden the cookie host.
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in val):
            fail("INVALID_VALUE")
        if name in names:
            if names[name] != val:
                fail("CONFLICTING_DUPLICATE")
            continue
        names[name] = val
        cookies.append({"name":name,"value":val,"url":target_url,"secure":True,"httpOnly":True,"expires":-1})
    if not cookies:
        fail("EMPTY")
    return cookies


def read_cookies(path):
    """Import only a user-supplied Toutiao cookie file; never inspect browser stores."""
    try:
        path = Path(path).expanduser()
        if not path.is_file() or path.stat().st_size > 2_000_000:
            raise Stop("Cookie 文件不存在或过大。")
        if os.name == "posix" and stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise Stop("Cookie 文件权限过宽，请先 chmod 600，再运行。")
        content = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise Stop("无法读取 Cookie 文件。") from None
    try:
        raw = json.loads(content)
    except ValueError:
        return cookies_from_header(content)
    if isinstance(raw, str):
        return cookies_from_header(raw)
    if isinstance(raw, dict):
        if "cookies" in raw:
            raw = raw["cookies"]
        elif set(raw) in ({"cookie"}, {"Cookie"}):
            return cookies_from_header(raw.get("cookie", raw.get("Cookie")))
        elif set(raw)=={"cookie_headers"}:
            headers=raw["cookie_headers"]
            hosts={"mp.toutiao.com":HOME,"image-tt-private.toutiao.com":"https://image-tt-private.toutiao.com/"}
            if not isinstance(headers,dict) or "mp.toutiao.com" not in headers or not set(headers)<=set(hosts):
                raise Stop("仅接受分别从头条创作者及私有图床实际请求中取得的 Cookie 请求头。")
            return [c for host,header in headers.items() for c in cookies_from_header(header,hosts[host])]
        else:
            raise Stop("Cookie JSON 应包含 cookies 数组或 cookie 请求头。")
    if not isinstance(raw, list) or not raw:
        raise Stop("Cookie JSON 应为非空数组，或包含 cookies 数组的 storage_state 文件。")
    allowed = []
    seen = set()
    for row in raw:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not row["name"] or not isinstance(row.get("value"), str):
            raise Stop("Cookie 项缺少合法的 name/value。")
        name, value_ = row["name"], row["value"]
        if any(ch in name+value_ for ch in ("\r", "\n", "\x00")):
            raise Stop("Cookie 内容格式不合法。")
        domain = row.get("domain")
        url = row.get("url")
        if domain:
            if not isinstance(domain, str) or not re.fullmatch(r"\.?[a-zA-Z0-9.-]+", domain):
                raise Stop("Cookie 域名格式不合法。")
            host = domain.lower().lstrip(".")
            if host != "toutiao.com" and not host.endswith(".toutiao.com"):
                raise Stop("Cookie 文件包含非 toutiao.com 域，已停止；请仅提供自己头条账号的 Cookie。")
            cookie_path = row.get("path", "/")
            if not isinstance(cookie_path, str) or not cookie_path.startswith("/"):
                raise Stop("Cookie path 格式不合法。")
            if url:
                raise Stop("Cookie 不能同时包含 url 和 domain。")
            scope = {"domain": domain.lower(), "path": cookie_path}
        elif isinstance(url, str):
            try:
                parsed = urlparse(url)
                host = parsed.hostname or ""
                valid = parsed.scheme == "https" and not parsed.username and not parsed.password and (host == "toutiao.com" or host.endswith(".toutiao.com"))
            except ValueError:
                valid = False
            if not valid:
                raise Stop("仅接受头条官方 HTTPS Cookie URL。")
            scope = {"url": url}
        else:
            raise Stop("Cookie 必须明确指定 domain/path 或 HTTPS url。")
        if row.get("partitionKey"):
            raise Stop("不支持分区 Cookie；为保持安全边界不会移除其分区属性。")
        cookie = {"name": name, "value": value_, **scope}
        exp = row.get("expires", row.get("expirationDate", -1))
        if row.get("session") is True and exp in (None, 0, -1):
            exp = -1
        if exp is not None:
            if not isinstance(exp, (int, float)) or isinstance(exp, bool) or not math.isfinite(exp):
                raise Stop("Cookie 有效期格式不合法。")
            # Chromium expiry values are seconds since Unix epoch; -1 denotes session.
            if exp != -1 and exp <= time.time():
                continue
            cookie["expires"] = exp
        for key in ("secure", "httpOnly"):
            if key in row:
                if not isinstance(row[key], bool):
                    raise Stop("Cookie 安全字段格式不合法。")
                cookie[key] = row[key]
        same = row.get("sameSite")
        if same is not None:
            if not isinstance(same, str):
                raise Stop("Cookie sameSite 格式不合法。")
            normalized_site = {"strict": "Strict", "lax": "Lax", "none": "None", "no_restriction": "None",
                               "unspecified": None, "": None}.get(same.lower(), False)
            if normalized_site is False:
                raise Stop("Cookie sameSite 值不支持。")
            if normalized_site is not None:
                cookie["sameSite"] = normalized_site
        key = (name, scope.get("domain", scope.get("url")), scope.get("path"))
        if key in seen:
            raise Stop("Cookie 文件含重复项；请检查导出的单一账号文件。")
        seen.add(key)
        allowed.append(cookie)
    if not allowed:
        raise Stop("Cookie 已全部过期，无法复用登录。")
    return allowed


def import_cookies(context, cookies):
    """Avoid leaking values from Playwright error messages."""
    try:
        context.add_cookies(cookies)
    except (PWError, ValueError, TypeError):
        raise Stop("Cookie 导入失败：格式或浏览器不支持。未输出 Cookie 内容。") from None
    print(f"已导入 {len(cookies)} 项头条 Cookie（仅导入，不代表账号已登录）。")


def vis(loc):
    return [loc.nth(i) for i in range(loc.count()) if loc.nth(i).is_visible()]


def unique(groups):
    """Use the first group that identifies one visible element; ambiguity fails closed."""
    for group in groups:
        candidates = vis(group)
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            continue
    return None


def configured(page, config, key, fallback=()):
    # Explicit overrides are authoritative, not guessed if missing.
    custom = config[key]
    return unique([page.locator(s) for s in custom] if custom else list(fallback))


def official(page):
    if urlparse(page.url).scheme != "https" or urlparse(page.url).hostname != "mp.toutiao.com":
        raise Stop("当前不是头条号官方域名；请回到官方后台，程序不会继续。")


def visible_text(page, text):
    return unique([page.get_by_text(text, exact=True)])


def button(page, config, key, names):
    groups = []
    for name in names:
        groups.extend([page.get_by_role("button", name=name, exact=True),
                       page.get_by_role("link", name=name, exact=True),
                       page.get_by_text(name, exact=True)])
    return configured(page, config, key, groups)


def security(page, c):
    if c["security"] and any(vis(page.locator(sel)) for sel in c["security"]):
        raise Stop("出现安全验证，停止。请本人在浏览器完成后再继续。")
    # Only explicit login/verification UI; not arbitrary text inside an article.
    for name in ("安全验证", "手机验证", "请完成验证", "滑块验证", "验证码登录"):
        if any(vis(loc) for loc in [page.get_by_role("dialog").get_by_text(name, exact=True),
                   page.get_by_role("heading", name=name, exact=True)]):
            raise Stop("出现安全验证或登录页面，停止。请本人完成验证。")


def confirm(prompt, expected="CONTINUE"):
    if not sys.stdin.isatty():
        raise Stop("当前需要人工确认，请在交互终端运行。")
    if input(prompt).strip() != expected:
        raise Stop("已取消；未继续提交。")


def verify_account(page, c, account, noninteractive=False):
    official(page)
    if "/auth/" in urlparse(page.url).path:
        raise Stop("头条号会话未登录或已过期；请正常登录后再试。")
    if account:
        if c["account"]:
            loc = configured(page, c, "account")
            ok = bool(loc is not None and normalized(loc.inner_text()) == normalized(account))
        else:
            ok = visible_text(page, account) is not None
        if ok:
            print(f"确认账号：{account}")
            return
    if noninteractive:
        raise Stop("当前无法唯一确认账号昵称；停止。")
    confirm(f"请在浏览器确认已登录目标账号{('「'+account+'」') if account else ''}，确认后输入 CONTINUE：")


def editor_fields(page, c):
    title = configured(page, c, "title", [
        page.get_by_placeholder(re.compile("标题")),
        page.get_by_role("textbox", name=re.compile("标题"))])
    body = configured(page, c, "body")
    if title is None or body is None:
        return None
    # Reject mistaken body target equal to title, and non-editable destinations.
    if not title.is_editable() or not body.is_editable():
        return None
    # Exclude shared title/body locator via DOM property comparison.
    th = title.element_handle()
    try:
        if body.evaluate("(el, title) => el === title", th):
            return None
    finally:
        if th:
            th.dispose()
    return title, body


def find_editor(page, c, noninteractive=False):
    fields = editor_fields(page, c)
    if fields:
        return page, fields
    initial_pages = list(page.context.pages)
    entry = button(page, c, "article_entry", ["文章", "写文章", "图文"])
    if entry is not None:
        entry.click(timeout=5000)
        for _ in range(10):
            candidates = [page] + [p for p in page.context.pages if p not in initial_pages]
            found = []
            for candidate in candidates:
                if candidate.is_closed() or urlparse(candidate.url).hostname != "mp.toutiao.com":
                    continue
                try:
                    official(candidate)
                    security(candidate, c)
                    fields = editor_fields(candidate, c)
                    if fields:
                        found.append((candidate, fields))
                except PWError:
                    pass
            if len(found) == 1:
                return found[0]
            if len(found) > 1:
                raise Stop("发现多个编辑器，无法确认准备哪一个。")
            time.sleep(.4)
    if noninteractive:
        raise Stop("未找到唯一文章编辑器；请先确认页面或配置选择器。")
    confirm("请在浏览器打开「文章/写文章」的新建空白编辑器，再回终端输入 CONTINUE：")
    found = []
    for candidate in page.context.pages:
        if candidate.is_closed() or urlparse(candidate.url).hostname != "mp.toutiao.com":
            continue
        official(candidate)
        security(candidate, c)
        fields = editor_fields(candidate, c)
        if fields:
            found.append((candidate, fields))
    if len(found) != 1:
        raise Stop("还是找不到唯一标题/正文输入框。可修改 selectors.json 后重试。")
    return found[0]



def inspect_controls(page, account=None):
    """Read only structural metadata from rendered controls. No values or user content."""
    labels = ["文章", "写文章", "图文", "标题", "正文", "请输入", "单图", "三图", "封面",
              "上传封面", "上传图片", "添加封面", "图片", "插入图片", "添加图片", "选择图片", "本地上传", "确定", "投放广告赚收益", "引用AI", "AI", "首发",
              "声明原创", "定时发布", "同步发布", "立即发布", "发布", "确认发布", "安全验证", "草稿箱", "草稿", "作品管理", "内容管理",
              "手机验证", "验证码", "保存草稿", "预览"]
    return page.evaluate("""({labels, account}) => {
      const out = [];
      const seen = new Set();
      const visible = e => {
        const s = getComputedStyle(e);
        return !!(e.getClientRects().length && s.visibility !== 'hidden' && s.display !== 'none' && Number(s.opacity) !== 0);
      };
      const safe = x => typeof x === 'string' && /^[A-Za-z_][A-Za-z0-9_-]{0,63}$/.test(x) &&
           !/[0-9]{7,}|[a-f0-9]{16,}/i.test(x);
      function simple(e) {
        if (!e || !e.tagName) return null;
        const tag=e.tagName.toLowerCase();
        if (safe(e.id)) return '#' + CSS.escape(e.id);
        const cls = Array.from(e.classList || []).filter(safe).slice(0, 3);
        return tag + cls.map(x => '.'+ CSS.escape(x)).join('');
      }
      function describe(e, match) {
        const tag=e.tagName.toLowerCase();
        const base=simple(e);
        const parent=simple(e.parentElement);
        const grand=simple(e.parentElement?.parentElement);
        const candidates=[base,parent&&parent+' > '+base,grand&&parent&&grand+' > '+parent+' > '+base].filter(Boolean);
        let selectors=[];
        for(const sel of candidates) {
          try {const qs=Array.from(document.querySelectorAll(sel)); selectors.push({selector:sel,count:qs.length,visible_count:qs.filter(visible).length});} catch(_){}
        }
        const role=e.getAttribute('role');
        const checked=e.matches('input[type=checkbox],input[type=radio]') ? e.checked :
            (e.getAttribute('aria-checked')==='true'?true:e.getAttribute('aria-checked')==='false'?false:null);
        const subInputs=Array.from(e.querySelectorAll('input[type=checkbox],input[type=radio]')).slice(0,2).map(x=>({selector:simple(x),visible:visible(x),checked:x.checked}));
        return {match,tag,role:role&&/^[a-z-]+$/.test(role)?role:null,
                type: ['checkbox','radio','file','text','button','submit'].includes(e.getAttribute('type'))?e.getAttribute('type'):null,
                checked, disabled: Boolean(e.disabled || e.getAttribute('aria-disabled')==='true'),
                visible:visible(e), selectors, sub_inputs:subInputs, parent, grandparent:grand};
      }
      const candidates=document.querySelectorAll('input,textarea,[contenteditable],button,[role=checkbox],[role=switch],[role=radio],label,a,span,div,[title],[data-tooltip],[aria-label]');
      for(const e of candidates) {
        if(out.length>=75) break;
        if(!visible(e)) continue;
        const rawPlaceholder=e.getAttribute('placeholder')||'';
        const editable=e.matches('input:not([type=password]):not([type=tel]):not([type=email]),textarea,[contenteditable=true]');
        const exactLabel=editable?'':(e.innerText||'').trim().slice(0,60);
        const aria=e.getAttribute('aria-label')||'';
        const toolTitle=e.getAttribute('title')||e.getAttribute('data-tooltip')||e.getAttribute('data-original-title')||'';
        let match=null;
        if(account && exactLabel === account) match='ACCOUNT';
        else if(editable && (rawPlaceholder.includes('标题') || aria.includes('标题'))) match='TITLE';
        else if(e.getAttribute('contenteditable')==='true') match='CONTENTEDITABLE';
        else if(e.matches('input[type=file]')) match='FILE_INPUT';
        else {
          const exact=labels.find(x=>exactLabel===x||aria===x||toolTitle===x);
          if(exact) match=exact;
          else if(e.matches('input[type=checkbox],input[type=radio],[role=checkbox],[role=switch],[role=radio]')) match='SELECTION_CONTROL';
        }
        const isOption=e.matches('label') && e.querySelector('input[type=checkbox],input[type=radio]');
        const isFooter=e.matches('button') && e.closest('.publish-footer');
        if(!match && isOption) match='PLATFORM_OPTION';
        if(!match && isFooter) match='FOOTER_BUTTON';
        if (!match) continue;
        const d=describe(e,match);
        if((isOption || isFooter) && exactLabel && exactLabel !== account) d.control_label = exactLabel.slice(0,48);
        const k=JSON.stringify([match,d.tag,d.selectors,d.checked,d.parent]);
        if(!seen.has(k)){seen.add(k);out.push(d);}
      }
      // Hidden file inputs and checkbox/radio controls are only reported as
      // control geometry/state, never as values. This assists later UI calibration.
      for(const e of document.querySelectorAll('input[type=file],input[type=checkbox],input[type=radio]')){
        if(out.length>=85) break;
        if(visible(e)) continue;
        if(e.type!=='file' && !visible(e.parentElement)) continue;
        const d=describe(e,e.type==='file'?'FILE_INPUT_HIDDEN':'SELECTION_CONTROL_HIDDEN');
        const k=JSON.stringify([d.match,d.selectors,d.parent]);
        if(!seen.has(k)){seen.add(k);out.push(d);}
      }
      return out;
    }""", {"labels":labels,"account":account})


def inspect_editor_readonly(page, c, account):
    official(page)
    security(page,c)
    # Dashboard selectors include the already-verified account, not the nickname/value.
    dashboard = inspect_controls(page,account)
    editor = page
    recognized = False
    try:
        editor, fields = find_editor(page,c,True)
        recognized = bool(fields)
    except Stop as exc:
        if "未找到唯一文章编辑器" not in str(exc):
            raise
        # If a new official tab opened, inspect its structure without editing.
        pages = [p for p in page.context.pages if not p.is_closed() and urlparse(p.url).hostname=="mp.toutiao.com"]
        if len(pages) != 1:
            editor = pages[-1] if len(pages)==2 and pages[0] == page else page
    official(editor)
    security(editor,c)
    toolbar = editor.evaluate(r"""() => {
      const rx = /^[a-zA-Z0-9_:.#-]{1,80}$/;
      const visible=e=>!!(e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden');
      const shape=e=>e?{tag:e.tagName.toLowerCase(),classes:Array.from(e.classList||[]).filter(x=>rx.test(x)).slice(0,8),
        role:e.getAttribute('role')||null,
        icons:Array.from(e.querySelectorAll('svg,use')).slice(0,4).map(x=>({tag:x.tagName.toLowerCase(),classes:Array.from(x.classList||[]).filter(y=>rx.test(y)).slice(0,8),
          symbol:((x.getAttribute('href')||x.getAttribute('xlink:href')||'').startsWith('#')&&rx.test(x.getAttribute('href')||x.getAttribute('xlink:href')||''))?(x.getAttribute('href')||x.getAttribute('xlink:href')):null}))}:null;
      const groups=Array.from(document.querySelectorAll('.syl-toolbar-tool,[role=toolbar],.syl-toolbar')).filter(visible).slice(0,60);
      return groups.map(g=>({group:shape(g),parent:shape(g.parentElement),items:Array.from(g.querySelectorAll('button,[role=button],a,[class*=item],[class*=Item],[class*=icon],[class*=Icon]')).filter(visible).slice(0,45).map(x=>({item:shape(x),parent:shape(x.parentElement)}))}));
    }""")
    before = inspect_controls(editor,account)
    steps = {}
    if recognized:
        def structural():
            return editor.evaluate(r"""() => {
              const safe=x=>/^[A-Za-z0-9_:-]{1,80}$/.test(x);
              const visible=e=>!!(e.getClientRects().length && getComputedStyle(e).visibility!=='hidden');
              const shape=e=>({tag:e.tagName.toLowerCase(),classes:Array.from(e.classList||[]).filter(safe).slice(0,8),type:e.getAttribute('type')||null,
                parent_classes:Array.from(e.parentElement?.classList||[]).filter(safe).slice(0,8),visible:visible(e)});
              const root=document.querySelector('.article-cover');
              const dialogs=Array.from(document.querySelectorAll('[role=dialog],.byte-modal,[class*=modal-content],[class*=dialog-content]')).filter(visible);
              return {cover:root?Array.from(root.querySelectorAll('div,label,button,input,img,span')).slice(0,80).map(shape):[],
                dialog:dialogs.flatMap(x=>[shape(x),...Array.from(x.querySelectorAll('button,input,label,div,a')).slice(0,90).map(shape)]),
                file_inputs:Array.from(document.querySelectorAll('input[type=file]')).map(shape)};
            }""")
        mode=editor.locator("div.article-cover label.byte-radio").filter(has_text="单图")
        if mode.count()==1 and mode.is_visible():
            mode.click(timeout=4000)
            editor.wait_for_timeout(600)
            steps["single_cover"]={"structure":structural(),"controls":inspect_controls(editor,account)}
        image=editor.locator(".syl-toolbar-tool.image .syl-toolbar-button")
        if image.count()==1 and image.is_visible():
            image.click(timeout=4000)
            editor.wait_for_timeout(700)
            steps["image_dialog"]={"structure":structural(),"controls":inspect_controls(editor,account)}
    return {"editor_recognized":recognized,"dashboard_controls":dashboard,"editor_controls":before,"toolbar_structure":toolbar,"upload_probe":steps}



def calibrate_test_draft(page, c, account):
    """Write one harmless test draft; never click any submit, preview, or schedule button."""
    official(page)
    security(page,c)
    page, fields = find_editor(page,c,True)
    title = "云端自动化联调测试（不发布）"
    body = "这是一篇云端编辑器联调测试草稿，请勿发布。\n\n本次仅核对标题、正文和发文设置，不进行公开发布。"
    fill_article(fields,title,body)
    security(page,c)
    report = {"title_body_verified":verify_content(fields,title,body),
              "ad_verified":False,"ai_verified":False,"single_cover_mode_verified":False}
    # These exact selectors were identified on the live blank editor.
    # Click only controls that positively identify as an option.
    mode = configured(page,c,"cover_mode",[])
    if mode is not None and checked(mode) is not None:
        if not checked(mode):
            mode.click(timeout=5000)
        report["single_cover_mode_verified"] = checked(mode) is True
    report["ad_verified"] = set_option(page,c,"ad","投放广告赚收益",True) is True
    report["ai_verified"] = set_option(page,c,"ai","引用AI",True) is True
    security(page,c)
    report["title_body_verified"] = verify_content(fields,title,body)
    report["controls"] = inspect_controls(page,account)
    return report



def inspect_test_draft(page,c,account,owner_essay=False):
    """Find the one known test title; do not create, fill, save or delete anything."""
    official(page)
    security(page,c)
    report={"draft_navigation_found":False,"test_title_visible":False,"title_body_verified":False}
    def nav(p, patterns):
        groups=[]
        for name in patterns:
            groups.extend([p.get_by_role("link",name=name,exact=True),p.get_by_role("button",name=name,exact=True),
                           p.get_by_role("tab",name=name,exact=True),p.get_by_text(name,exact=True)])
        return unique(groups)
    draft_nav=nav(page,["草稿箱","草稿",re.compile(r"^草稿箱?\s*[（(]?\d+[）)]?$")])
    if draft_nav is None:
        work=nav(page,["作品管理","内容管理"])
        if work is not None:
            work.click(timeout=5000)
            for _ in range(8):
                security(page,c)
                draft_nav=nav(page,["草稿箱","草稿",re.compile(r"^草稿箱?\s*[（(]?\d+[）)]?$")])
                if draft_nav is not None: break
                time.sleep(.4)
    if draft_nav is None:
        report["controls"]=inspect_controls(page,account)
        return report
    report["draft_navigation_found"]=True
    draft_nav.click(timeout=5000)
    test_title="云端自动化联调测试（不发布）"
    test_body="这是一篇云端编辑器联调测试草稿，请勿发布。\n\n本次仅核对标题、正文和发文设置，不进行公开发布。"
    if owner_essay:
        from article_bundle import owner_upload_bundle, expected_sequence
        from md_layout import editor_sequence, ready_images
        bundle=owner_upload_bundle(Path(__file__).resolve().parent,"2026-12-27-少用社交媒体多修本心")
        test_title=bundle["title"]
    for _ in range(10):
        official(page)
        security(page,c)
        target=unique([page.get_by_text(test_title,exact=True)])
        if target is not None:
            report["test_title_visible"]=True
            # Inspect only this specific draft, never another article.
            target.click(timeout=5000)
            for _ in range(10):
                candidates=[p for p in page.context.pages if not p.is_closed() and urlparse(p.url).hostname=="mp.toutiao.com"]
                found=[]
                for p in candidates:
                    security(p,c)
                    fields=editor_fields(p,c)
                    if fields: found.append((p,fields))
                if len(found)==1:
                    editor,fields=found[0]
                    if owner_essay:
                        report["title_matches"]=normalized(value(fields[0]))==normalized(test_title)
                        report["body_matches"]=editor_sequence(fields[1])==expected_sequence(bundle["blocks"])
                        report["title_body_verified"]=report["title_matches"] and report["body_matches"]
                        expected=sum(b.kind=="image" for b in bundle["blocks"])
                        for _ in range(20):
                            ims=ready_images(fields[1])
                            cover=editor.locator(".article-cover .article-cover-images img")
                            cover_loaded=cover.count()==1 and cover.first.evaluate("(e)=>e.complete && e.naturalWidth>0 && e.naturalHeight>0 && e.currentSrc.startsWith('https://')")
                            if len(ims)==expected and all(x["loaded"] and x["src_kind"]=="https" for x in ims) and cover_loaded:
                                break
                            time.sleep(.4)
                        report["expected_inline_images"]=expected
                        report["inline_images"]=[{"loaded":x["loaded"],"src_kind":x["src_kind"]} for x in ims]
                        report["cover_loaded"]=cover_loaded
                    else:
                        report["title_body_verified"]=verify_content(fields,test_title,test_body)
                        report["title_matches"]=normalized(value(fields[0]))==normalized(test_title)
                        report["body_matches"]=normalized(value(fields[1]))==normalized(test_body)
                    report["controls"]=inspect_controls(editor,account)
                    return report
                time.sleep(.4)
            break
        time.sleep(.4)
    # Mere lack of title in one visible list does not prove absence.
    report["controls"]=inspect_controls(page,account)
    return report


def publication_target(root, account):
    """Resolve a read-only status request to the exact owner upload in the ledger."""
    from article_bundle import owner_upload_bundle
    request = json.loads((root / "state/preflight-request.json").read_text(encoding="utf8"))
    if "run" not in request:
        return "少用社交媒体，多修本心"
    run = request["run"]
    if not isinstance(run, str) or not re.fullmatch(r"\d+:\d+", run):
        raise Stop("发布记录编号无效。")
    rows = json.loads((root / "state/publish-ledger.json").read_text(encoding="utf8"))
    matches = [r for r in rows if r.get("run") == run and r.get("account_hash") == digest(account)]
    if len(matches) != 1:
        raise Stop("无法唯一核对当前账号的发布记录。")
    row = matches[0]
    article = owner_upload_bundle(root, row.get("folder"))
    if row.get("bundle") != article["digest"] or row.get("title_hash") != article["title_hash"]:
        raise Stop("稿件版本与发布记录不一致。")
    return article["title"]


def inspect_test_publication(page,c,account):
    """Read only the requested work's visible status."""
    official(page);security(page,c)
    target_title = publication_target(Path(__file__).resolve().parent, account)
    keyword = target_title[:6]
    result={"navigation_found":False,"title_matches":0,"status_candidates":[],"links":[]}
    nav=unique([page.get_by_role("link",name="作品管理",exact=True),page.get_by_role("button",name="作品管理",exact=True),page.get_by_text("作品管理",exact=True),page.get_by_role("link",name="内容管理",exact=True),page.get_by_text("内容管理",exact=True)])
    if nav is not None:
        nav.click(timeout=5000);result["navigation_found"]=True
    search=page.get_by_placeholder("搜索关键词",exact=True)
    result["search_used"]=False
    for _ in range(15):
        if search.count()==1 and search.is_visible():
            search.fill(keyword,timeout=5000)
            search.press("Enter",timeout=5000)
            result["search_used"]=True
            break
        time.sleep(.3)
    for _ in range(20):
        official(page);security(page,c)
        q=page.get_by_text(target_title,exact=True)
        visible=[q.nth(i) for i in range(q.count()) if q.nth(i).is_visible()]
        if visible:
            result["title_matches"]=len(visible)
            for el in visible[:3]:
                info=el.evaluate(r"""e => {
                    const labels=['已发布','发布成功','审核中','待审核','审核通过','未通过','审核未通过','审核不通过','已撤回','草稿','仅自己可见','正常','首发'];
                    const flags=[];
                    let p=e;
                    for(let i=0;i<5&&p;i++,p=p.parentElement){
                      const matches=Array.from(p.querySelectorAll('span,div,a,label')).map(x=>(x.innerText||'').trim()).filter(t=>labels.includes(t));
                      if(matches.length){flags.push(...new Set(matches));break;}
                    }
                    const href=e.closest('a')?.href||null;
                    return {flags,href};
                }""")
                result["status_candidates"].extend(info["flags"])
                href=info["href"]
                if href and urlparse(href).scheme=="https" and urlparse(href).hostname in ("www.toutiao.com","toutiao.com","mp.toutiao.com"):
                    result["links"].append(href.split("?")[0].split("#")[0])
            break
        time.sleep(.5)
    result["status_candidates"]=sorted(set(result["status_candidates"]))
    result["status_filters_checked"]=[]
    if not result["title_matches"] and result["search_used"]:
        for name in ("已发布","审核中","未通过"):
            filt=page.locator(".filter-item").filter(has_text=re.compile("^"+name+"$"))
            if filt.count()!=1 or not filt.is_visible():
                continue
            filt.click(timeout=5000)
            time.sleep(.4)
            if not filt.evaluate("e=>e.classList.contains('selected')"):continue
            search=page.get_by_placeholder("搜索关键词",exact=True)
            if search.count()!=1 or not search.is_visible():continue
            if search.input_value()!=keyword:
                search.fill(keyword,timeout=5000);search.press("Enter",timeout=5000)
            for _ in range(12):
                official(page);security(page,c)
                time.sleep(.3)
            q=page.get_by_text(target_title,exact=True)
            n=sum(q.nth(i).is_visible() for i in range(q.count()))
            result["status_filters_checked"].append({"filter":name,"visible_matches":n})
            if n:
                result["title_matches"]=n
                result["status_candidates"]=[name]
                break
    if not result["title_matches"]:
        # Metadata only; do not print other article titles or any input values.
        result["filter_controls"]=page.evaluate("""()=>{
          const labels=['全部','文章','图文','草稿','草稿箱','已发布','审核中','待审核','审核未通过','未通过','搜索','查询','作品管理','内容管理','全部作品','全部状态'];
          const visible=e=>!!(e.getClientRects().length && getComputedStyle(e).visibility!=='hidden');
          return Array.from(document.querySelectorAll('button,a,[role=tab],input,[role=combobox],select,span,div')).filter(e=>{
            const txt=(e.innerText||'').trim();
            return visible(e)&&(e.matches('input,select,[role=combobox]')||labels.includes(txt));
          }).slice(0,80).map(e=>({tag:e.tagName,role:e.getAttribute('role'),type:e.getAttribute('type'),
            classes:Array.from(e.classList).slice(0,6),text:labels.includes((e.innerText||'').trim())?(e.innerText||'').trim():'',
            placeholder:(e.getAttribute('placeholder')||'').slice(0,60),selected:e.getAttribute('aria-selected')}));
        }""")
    return result


def value(loc):
    return loc.evaluate("(e) => e.matches('input,textarea') ? e.value : e.innerText")


def verify_content(fields, title, body):
    observed = [normalized(value(x)) for x in fields]
    return observed == [normalized(title), normalized(body)]


def fill_article(fields, title, body):
    # Avoid overwriting existing content on a resumed draft.
    existing = [normalized(value(x)) for x in fields]
    if any(existing) and not verify_content(fields, title, body):
        raise Stop("编辑器已有不同内容，避免覆盖旧草稿；请打开空白文章。")
    if not any(existing):
        fields[0].fill(title)
        target = fields[1]
        # ProseMirror needs native paragraph boundaries and input events.
        # Work only in the verified empty editor; no blanket document selection.
        if target.evaluate("(e) => e.isContentEditable") is True:
            target.click(timeout=5000)
            if not target.evaluate("(e) => e === document.activeElement || e.contains(document.activeElement)"):
                raise Stop("正文编辑器未获得焦点，未继续输入。")
            for i, line in enumerate(body.replace("\r\n","\n").replace("\r","\n").split("\n")):
                if i:
                    target.press("Enter")
                if line:
                    target.page.keyboard.insert_text(line)
        else:
            target.fill(body)
    # Framework can update its DOM on the next render cycle.
    for _ in range(6):
        if verify_content(fields,title,body):
            return
        time.sleep(.2)
    title_ok = normalized(value(fields[0])) == normalized(title)
    body_ok = normalized(value(fields[1])) == normalized(body)
    raise Stop(f"回读与输入不一致；标题核对={title_ok}，正文核对={body_ok}，保留页面，不提交。")


def option_locator(page, c, key, label):
    # Custom controls require accessible checked state; never guess based on styling.
    return configured(page, c, key, [
        page.get_by_role("checkbox", name=label, exact=True),
        page.get_by_role("switch", name=label, exact=True),
        page.get_by_label(label, exact=True),
    ])


def checked(loc):
    if loc is None:
        return None
    return loc.evaluate("""e => {
        if (e.matches('input[type=checkbox],input[type=radio]')) return e.checked;
        const inputs=e.querySelectorAll('input[type=checkbox],input[type=radio]');
        if (inputs.length===1) return inputs[0].checked;
        const v=e.getAttribute('aria-checked');
        return v==='true'?true:v==='false'?false:null;
    }""")


def set_option(page, c, key, label, target, *, change=True):
    loc = option_locator(page, c, key, label)
    state = checked(loc)
    if state is None:
        return None
    if state != target and change:
        if not loc.is_enabled():
            return False
        try:
            loc.click(timeout=5000)
        except PWError:
            return None
        state = checked(loc)
    return state == target


def cover_prepare(page, c, cover):
    if not cover:
        return False
    # Only configured cover-specific selectors or clearly labeled upload controls.
    mode = button(page, c, "cover_mode", ["单图"])
    if mode is not None:
        mode.click(timeout=5000)
    if c["cover_input"]:
        for selector in c["cover_input"]:
            loc = page.locator(selector)
            if loc.count() == 1 and loc.evaluate("(e) => e.matches('input[type=file]')"):
                loc.set_input_files(str(cover), timeout=5000)
                break
        else:
            return False
    else:
        up = button(page, c, "cover_upload", ["上传封面", "添加封面"])
        if up is None:
            return False
        try:
            with page.expect_file_chooser(timeout=3500) as fc:
                up.click(timeout=3000)
            fc.value.set_files(str(cover), timeout=5000)
        except PWError:
            # A picker dialog opened or controls differ; user can continue manually.
            return False
    if c["cover_confirm"]:
        loc = configured(page, c, "cover_confirm")
        if loc is None:
            return False
        loc.click(timeout=5000)
    return cover_verified(page, c)


def cover_verified(page, c):
    # No generic page-wide image count (could be logo/avatar).
    return bool(c["cover_ready"] and configured(page, c, "cover_ready") is not None)


def settings(page, c, ai, *, change):
    targets = [
        ("ad", "投放广告赚收益", True, True),
        ("ai", "引用AI", ai, ai),
        ("first", "首发", False, True),
        ("original", "声明原创", False, False),
        ("schedule", "定时发布", False, False),
    ]
    if c["sync"]:
        targets.append(("sync", "同步发布", False, True))
    checks = {}
    for key, label, target, required in targets:
        # Optional controls: if absent, distinguish absence from a visible ambiguous label.
        result = set_option(page, c, key, label, target, change=change)
        label_visible = visible_text(page, label) is not None
        if required or result is not None or label_visible or c[key]:
            checks[label] = result is True
    return checks


def read_journal(path):
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise Stop("发布记录文件异常，停止以免重复发布。")
    return data


def journal_save(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def duplicate(rows, account, title, body):
    return any(row.get("account") == account and
               (row.get("title_hash") == digest(normalized(title)) or
                row.get("body_hash") == digest(normalized(body))) for row in rows)


@contextmanager
def profile_lock(profile):
    profile.parent.mkdir(parents=True, exist_ok=True)
    lock = profile.parent / (profile.name + ".lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise Stop(f"已有运行中的任务或残留锁：{lock}。确认进程退出后才可手动移除。") from exc
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        lock.unlink(missing_ok=True)


@contextmanager
def browser_profile(profile, cookie_mode):
    """Keep the same journal/lock but isolate every explicit Cookie import."""
    if not cookie_mode:
        yield profile
        return
    # Cookie mode never merges with an existing logged-in browser profile.
    # Reusing the same file each execution also works for session cookies.
    profile.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="toutiao-cookie-", dir=profile.parent) as tmp:
        yield Path(tmp)


def publish_once(page, c, journal, account, title, body, actual_click=None, before_submit=None):
    rows = read_journal(journal)
    if duplicate(rows, account, title, body):
        raise Stop("本地记录已有相同标题或正文（包括状态未确认）；请先到作品管理核对，不会再次提交。")
    btn = configured(page, c, "publish", [
        page.get_by_role("button", name="立即发布", exact=True),
        page.get_by_role("button", name="发布", exact=True),
    ])
    if btn is None or not btn.is_enabled():
        raise Stop("未找到唯一可用的立即发布按钮；未提交。")
    def footer_confirm():
        # :text-is targets the smallest text-bearing node. The real button has
        # nested label content; filter the exact button's complete visible text.
        scope=page.locator(".publish-footer.inline-editor .garr-footer-publish-content")
        q=scope.locator("button,[role=button]")
        found=[]
        for i in range(q.count()):
            loc=q.nth(i)
            if not loc.is_visible():continue
            # The same visible innerText and class evidence used by the actual
            # preview diagnostic, not the CSS text-engine's smallest node.
            matched=loc.evaluate("""e=>{
                const cl=e.classList;
                return (e.innerText||'').trim()==='确认发布'
                    && cl.contains('byte-btn-primary') && cl.contains('publish-btn')
                    && cl.contains('publish-btn-last');
            }""")
            if matched:found.append(loc)
        if len(found)!=1:return None
        loc=found[0]
        if not loc.is_enabled() or loc.evaluate("e=>e.classList.contains('byte-btn-loading')"):return None
        return loc
    if footer_confirm() is not None:
        raise Stop("页面已有确认发布按钮，无法区分旧操作；未提交。")
    def success_control():
        return configured(page, c, "success", [
            page.get_by_role("status").get_by_text("发布成功", exact=True),
            page.get_by_role("status").get_by_text("已提交审核", exact=True),
            page.get_by_role("status").get_by_text("提交成功", exact=True),
            page.get_by_role("alert").get_by_text("发布成功", exact=True),
            page.get_by_role("alert").get_by_text("提交成功", exact=True),
            page.get_by_role("dialog").get_by_text("发布成功", exact=True),
            page.get_by_role("dialog").get_by_text("提交成功", exact=True),
        ])
    if success_control() is not None:
        raise Stop("页面提交反馈已存在，无法区分新旧结果，未提交。")
    if before_submit is not None:
        before_submit("before-preview")
        official(page);security(page,c)
        btn=configured(page,c,"publish",[
            page.get_by_role("button",name="立即发布",exact=True),
            page.get_by_role("button",name="发布",exact=True)])
        if btn is None or not btn.is_enabled() or footer_confirm() is not None:
            raise Stop("提交前发布控件变化，未提交。")
    entry = {"account": account, "title_hash": digest(normalized(title)),
             "body_hash": digest(normalized(body)), "at": now(),
             "state": "attempted_unconfirmed"}
    rows.append(entry)
    journal_save(journal, rows)  # record BEFORE clicking; timeout must never retry
    print("TT_STAGE=PREVIEW_OR_SUBMIT_CLICK_STARTED")
    (actual_click or (lambda: btn.click(timeout=10000)))()
    print("TT_STAGE=PREVIEW_OR_SUBMIT_CLICK_RETURNED")
    entry["state"] = "clicked_unconfirmed"
    journal_save(journal, rows)
    security(page, c)
    # Only click further confirmation if explicitly configured and distinguish it.
    clicked_confirm=False
    snapshots=set()
    def preview_metadata():
        # Only a fixed whitelist of genuine publishing/preview actions. Never
        # log the article, full page, URLs, account details or credentials.
        return page.evaluate("""()=>{
          const labels=['发布','立即发布','确认发布','确定发布','确认并发布','预览并发布','提交发布','确认提交','继续发布','确认','确定','取消','返回修改','预览','发布成功','提交成功','已提交审核','审核中'];
          const vis=e=>!!(e.getClientRects().length && getComputedStyle(e).visibility!=='hidden');
          const cls=e=>Array.from(e?.classList||[]).filter(s=>/^[A-Za-z0-9_-]{1,80}$/.test(s)).slice(0,8);
          return Array.from(document.querySelectorAll('button,[role=button]')).filter(e=>vis(e)&&labels.includes((e.innerText||'').trim())).slice(0,30).map(e=>({
            label:(e.innerText||'').trim(),disabled:!!e.disabled||e.getAttribute('aria-disabled')==='true',
            classes:cls(e),parent:cls(e.parentElement),grandparent:cls(e.parentElement?.parentElement),
            dialog:!!e.closest('[role=dialog],.byte-modal'),footer:!!e.closest('.publish-footer')
          }));
        }""")
    # UI must actually render a unique confirmation control. The first click may
    # directly submit; never click again if success is already visible.
    for _ in range(40):
        security(page,c)
        result=success_control()
        if result is not None:
            entry["state"]="submitted"
            journal_save(journal,rows)
            return "已看到提交成功反馈（仍需在作品管理确认审核及公开状态）。"
        try:
            metadata=preview_metadata()
            key=json.dumps(metadata,ensure_ascii=False,sort_keys=True)
            if key not in snapshots:
                snapshots.add(key)
                print("TT_UPLOAD_UI_JSON="+json.dumps({"phase":"publish_preview","controls":metadata},ensure_ascii=False))
        except PWError:
            pass # read-only DOM transitions, never repeat a click
        if c["submit_confirm"] and not clicked_confirm:
            conf=footer_confirm()
            if conf is not None:
                print("TT_STAGE=FOOTER_CONFIRM_VERIFIED")
            if conf is None:
                conf=configured(page,c,"submit_confirm")
            if conf is not None and conf.is_enabled():
                if before_submit is not None:
                    before_submit("before-confirm")
                    official(page);security(page,c)
                    conf=footer_confirm()
                    if conf is None:conf=configured(page,c,"submit_confirm")
                    if conf is None or not conf.is_enabled():
                        raise Stop("最终确认控件变化，停止。")
                print("TT_STAGE=FINAL_CONFIRM_CLICK_STARTED")
                conf.click(timeout=10000)
                clicked_confirm=True
                print("TT_STAGE=FINAL_CONFIRM_CLICKED")
        time.sleep(.5)
    return "已点击发布，但平台最终状态未确认。请到作品管理查同一标题；不要再次提交。"


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="头条号文章自动填写/即时发布")
    p.add_argument("--profile", type=Path, default=DEFAULT_PROFILE, help="独立浏览器用户目录")
    p.add_argument("--selectors", type=Path, help="覆盖网页 CSS 选择器的 JSON 文件")
    p.add_argument("--browser", choices=("chromium", "chrome", "msedge"), default="chromium")
    p.add_argument("--browser-executable", type=Path, help="已安装的 Chromium/无头浏览器可执行文件")
    p.add_argument("--headless", action="store_true", help="云服务器无界面运行")
    p.add_argument("--cookies", "--cookie-file", dest="cookies", type=Path,
                   help="本人授权的头条 Cookie JSON 文件；每次导入隔离的临时浏览器会话")
    sub = p.add_subparsers(dest="action", required=True)
    login = sub.add_parser("login", help="打开官方后台并手动登录")
    login.add_argument("--account", default="")
    check = sub.add_parser("check-login", help="只读校验登录状态和账号（不发布或填写文章）")
    check.add_argument("--account", required=True)
    inspect = sub.add_parser("inspect-editor", help="只读查看文章编辑器控件，不填写不发布")
    inspect.add_argument("--account", required=True)
    calibration = sub.add_parser("calibrate-draft", help="仅填写一次标记勿发布的测试草稿并读回")
    calibration.add_argument("--account", required=True)
    pub_probe=sub.add_parser("inspect-test-publication", help="只读核查用户测试文章状态")
    pub_probe.add_argument("--account",required=True)
    draft_probe = sub.add_parser("inspect-test-draft", help="只读查找唯一的测试草稿，不再新建")
    draft_probe.add_argument("--account", required=True)
    for name in ("prepare", "publish"):
        cmd = sub.add_parser(name, help="填入稿件并留在编辑器" if name == "prepare" else "审核后立即提交")
        cmd.add_argument("--title", required=True)
        source = cmd.add_mutually_exclusive_group(required=True)
        source.add_argument("--file", type=Path, help="UTF-8 纯文本正文")
        source.add_argument("--text", help="直接输入正文")
        cmd.add_argument("--cover", type=Path, help="有权使用的封面图片")
        cmd.add_argument("--account", required=(name == "publish"), default="", help="头条号目标昵称")
        cmd.add_argument("--ai", choices=("yes", "no"), default="yes", help="AI 参与写作或配图应如实选择 yes（默认）")
        if name == "publish":
            cmd.add_argument("--reviewed", action="store_true", help="确认本人已审核完整标题、正文、封面；仍会检查页面")
            cmd.add_argument("--non-interactive", action="store_true", help="跳过人工提示；要求 --reviewed 与 --checked-duplicates，且各项机器验证通过")
            cmd.add_argument("--checked-duplicates", action="store_true", help="确认已在头条作品管理查看是否撞稿")
    return p.parse_args(argv)


def main(argv=None):
    a = parse_args(argv)
    try:
        c = load_config(a.selectors)
        nonint = getattr(a, "non_interactive", False) or a.headless
        if a.headless and a.action == "login":
            raise Stop("无界面环境请使用 check-login，不能完成扫码登录。")
        if a.headless and a.action == "publish" and not a.non_interactive:
            raise Stop("无界面发布必须显式选择 --non-interactive，并完成稿件审核和设置验收。")
        if a.action == "publish" and nonint and not (a.reviewed and a.checked_duplicates and a.cover and c["cover_ready"] and c["account"]):
            raise Stop("无人值守提交需要 --reviewed、--checked-duplicates、--cover 及 account/cover_ready 精确选择器。")
        if a.action in ("prepare", "publish"):
            title, body = validate_article(a.title, a.file.read_text(encoding="utf-8-sig") if a.file else a.text)
            if a.cover:
                a.cover = a.cover.resolve()
                if not a.cover.is_file() or a.cover.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
                    raise Stop("封面须为存在的 JPG/PNG/WEBP 文件。")
            if a.action == "publish" and not a.cover:
                raise Stop("正式发文需提供 --cover 封面文件；可先 prepare 预览。")
        profile = a.profile.expanduser().resolve()
        journal = profile.parent / (profile.name + "-journal.json")
        if a.browser_executable and (a.browser != "chromium" or not a.browser_executable.is_file()):
            raise Stop("--browser-executable 必须对应实际文件且使用 chromium 类型。")
        cookies = read_cookies(a.cookies) if a.cookies else None
        if a.action == "publish" and duplicate(read_journal(journal), a.account, title, body):
            raise Stop("本地记录已有相同标题或正文；请查作品管理，不会重复提交。")
        with profile_lock(profile), browser_profile(profile, cookies is not None) as run_profile, sync_playwright() as pw:
            kwargs = {"headless": a.headless, "viewport": {"width": 1440, "height": 1000}, "locale": "zh-CN"}
            if a.browser != "chromium":
                kwargs["channel"] = a.browser
            if a.browser_executable:
                kwargs["executable_path"] = str(a.browser_executable.resolve())
            context = pw.chromium.launch_persistent_context(str(run_profile), **kwargs)
            page = context.pages[0] if context.pages else context.new_page()
            try:
                if cookies is not None:
                    import_cookies(context, cookies)
                page.goto(HOME, wait_until="domcontentloaded", timeout=45000)
                if a.action in ("check-login", "inspect-editor", "calibrate-draft", "inspect-test-draft", "inspect-test-publication"):
                    # Give the normal SPA redirect/initial account display a bounded wait.
                    for _ in range(10):
                        try:
                            official(page)
                            if "/auth/" not in urlparse(page.url).path:
                                if c["account"]:
                                    loc = configured(page, c, "account")
                                    ready = loc is not None and normalized(loc.inner_text()) == normalized(a.account)
                                else:
                                    ready = visible_text(page, a.account) is not None
                                if ready:
                                    break
                        except PWError:
                            pass
                        time.sleep(.4)
                    verify_account(page, c, a.account, noninteractive=True)
                    security(page, c)
                    print("已验证头条账号登录。未填写或发布文章。")
                    if a.action == "inspect-editor":
                        metadata = inspect_editor_readonly(page,c,a.account)
                        print("TT_INSPECT_JSON=" + json.dumps(metadata,ensure_ascii=False))
                    if a.action == "calibrate-draft":
                        metadata = calibrate_test_draft(page,c,a.account)
                        print("TT_DRAFT_JSON=" + json.dumps(metadata,ensure_ascii=False))
                    if a.action == "inspect-test-publication":
                        print("TT_PUBLICATION_JSON="+json.dumps(inspect_test_publication(page,c,a.account),ensure_ascii=False))
                    if a.action == "inspect-test-draft":
                        metadata = inspect_test_draft(page,c,a.account,owner_essay=True)
                        print("TT_EXISTING_DRAFT_JSON=" + json.dumps(metadata,ensure_ascii=False))
                    return 0
                if a.action == "login":
                    confirm("请在打开的官方头条号页面扫码/正常登录。完成后输入 CONTINUE：")
                    verify_account(page, c, a.account)
                    print("已完成登录检查；浏览器会话保存在独立本地目录。")
                    return 0
                verify_account(page, c, a.account, nonint)
                security(page, c)
                page, fields = find_editor(page, c, nonint)
                fill_article(fields, title, body)
                print("标题和正文已自动填写并回读核对。")
                if a.cover:
                    try:
                        cover_prepare(page, c, a.cover)
                    except PWError:
                        print("封面控件未能自动处理；请检查浏览器并手工选择所提供图片。")
                if a.action == "prepare":
                    print("仅准备稿件，不会点击发布；平台自动保存状态未确认。")
                    if not a.headless:
                        confirm("处理完成后输入 CONTINUE 关闭本次浏览器（不会点击发布）：")
                    return 0

                checks = settings(page, c, a.ai == "yes", change=True)
                print("发文设置核对（True 代表与目标状态一致，并非开关开启）：", checks)
                if nonint:
                    # All unknown required options fail closed. No manual bypass.
                    if not all(checks.values()) or not cover_verified(page, c):
                        raise Stop("封面或必需设置未能机器验证；停止，改用交互模式。")
                    # Require operator-configured selectors for the exact controls.
                    if not all(c[k] for k in ("ad", "first", "original", "schedule", "sync", "publish")) or (a.ai == "yes" and not c["ai"]):
                        raise Stop("尚未配置全部发布设置选择器；停止无人值守提交。")
                else:
                    print("请查看实际封面，核对广告收益开启、AI 声明正确、关闭首发/原创/定时/额外分发。")
                    print("如按钮未自动设置，请在浏览器手动设置。先在作品管理确认没有相同稿件。")
                    print("注意：广告收益不是付费推广。请本人审核全部内容，确保事实与版权合规。")
                    confirm("确认浏览器中的文章、封面、账号和设置均符合要求，立即提交请输入 PUBLISH：", "PUBLISH")
                    # Recheck observable state: do not override user settings after approval.
                    # Explicitly observed opposite checked states are unsafe; unknown states rely on user's confirmation.
                    for key, label, target in (("ad","投放广告赚收益",True),("ai","引用AI",a.ai=="yes"),
                                                ("first","首发",False),("original","声明原创",False),
                                                ("schedule","定时发布",False),("sync","同步发布",False)):
                        state = checked(option_locator(page, c, key, label))
                        if state is not None and state != target:
                            raise Stop(f"最后复查发现「{label}」状态不符，未提交。")
                official(page)
                security(page, c)
                fields = editor_fields(page, c)
                if not fields or not verify_content(fields, title, body):
                    raise Stop("发布前稿件回读不一致，请重新运行并审核对应版本。")
                print(publish_once(page, c, journal, a.account, title, body))
                submitted = read_journal(journal)[-1]["state"] == "submitted"
                if not nonint:
                    # User can see actual confirmation, but tool never retries.
                    confirm("请核对平台结果；输入 CONTINUE 关闭窗口：")
                return 0 if submitted else 3
            finally:
                context.close()
    except (Stop, PWError, OSError, ValueError, KeyboardInterrupt, EOFError) as exc:
        print(f"停止：{exc}", file=sys.stderr)
        print("若已点击发布或发生安全验证，请先在作品管理核查；不要重试同一稿件。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
