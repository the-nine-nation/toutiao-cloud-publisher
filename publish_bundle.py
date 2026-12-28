"""Publish a human-written Markdown bundle from an explicitly marked private folder."""
from __future__ import annotations

import argparse
import json
import sys
import time
from urllib.parse import urlparse
from pathlib import Path
from playwright.sync_api import sync_playwright, Error as PWError

from article_bundle import human_ready_bundle, owner_upload_bundle, BundleError, preview_html
from md_layout import fill_markdown, editor_sequence
from upload_ui import cover_upload
from toutiao import (HOME, Stop, DEFAULT_PROFILE, browser_profile, profile_lock, read_cookies,
                     import_cookies, load_config, verify_account, find_editor, cover_prepare, cover_verified,
                     security, official, set_option, option_locator, checked, configured, visible_text,
                     publish_once, read_journal, normalized, value)

ROOT = Path(__file__).resolve().parent


def require_production(root, bundle, config=None):
    p=config or root/"selectors.production.json"
    if not p.is_file():
        raise Stop("生产编辑器配置未验收，不能正式发布。")
    c=load_config(p)
    required=["account","title","body","cover_mode","cover_ready","ad","ai","first","praise",
              "publish"]
    if not all(c.get(k) for k in required):
        raise Stop("实际生产控件未全部校准，不能发布。")
    if not (c["cover_input"] or c["cover_upload"]):
        raise Stop("封面上传控件未确认。")
    if any(b.kind=="image" for b in bundle["blocks"]) and not (
        c["inline_image_button"] and (c["inline_image_input"] or c["inline_image_upload"])):
        raise Stop("正文图片上传控件未实际校准。")
    return c


def settings_for_bundle(page,c,bundle):
    cfg=bundle["ready"]
    ai=cfg.get("ai",False)
    first=cfg.get("first_release",False)
    original=cfg.get("original",False)
    if ai and (first or original):
        raise Stop("AI参与生成的稿件不能声明原创或首发。")
    targets=[("ad","投放广告赚收益",True,True),
             ("ai","引用AI",ai,True),
             ("first","头条首发",first,True),
             ("praise","允许赞赏",False,True),
             ("network","取材网络",False,False),
             ("fiction","虚构演绎，故事经历",False,False),
             ("sync","同步发布",False,False),
             ("original","声明原创",original,False)]
    result={}
    for key,label,desired,required in targets:
        loc=option_locator(page,c,key,label)
        if loc is None:
            if required or c.get(key) or visible_text(page,label) is not None:
                result[label]=False
            elif key=="original" and original:
                # Latest real editor exposes 头条首发; it is subject to originality criteria.
                # No independent original switch found: never claim it was clicked.
                if first:
                    print("当前页面只有头条首发选项，没有观察到独立原创声明开关。")
                else:
                    result[label]=False
            continue
        result[label]=set_option(page,c,key,label,desired) is True
    return result


def main(argv=None):
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,default=ROOT)
    p.add_argument("--profile",type=Path,default=DEFAULT_PROFILE)
    p.add_argument("--cookies",type=Path)
    p.add_argument("--selectors",type=Path)
    p.add_argument("--headless",action="store_true")
    p.add_argument("--freshness-dir",type=Path,help="credential-isolated parent guard for queued production uploads")
    sub=p.add_subparsers(dest="action",required=True)
    for name in ("validate","preview","prepare","publish"):
        s=sub.add_parser(name)
        s.add_argument("--folder",required=True)
        if name=="preview":
            s.add_argument("--output",type=Path,required=True)
        if name in ("prepare","publish"):
            s.add_argument("--account",required=True)
    args=p.parse_args(argv)
    try:
        root=args.root.resolve()
        b=owner_upload_bundle(root,args.folder) if args.action in ("publish","prepare") else human_ready_bundle(root,args.folder,require_ready=False)
        if args.action in ("validate","preview"):
            if args.action=="preview":
                args.output.write_text(preview_html(b["title"],b["blocks"]),encoding="utf-8")
            print(json.dumps({"title":b["title"],"body_blocks":len(b["blocks"]),
                             "inline_images":sum(x.kind=="image" for x in b["blocks"]),
                             "digest":b["digest"],"assets":b["assets"]},ensure_ascii=False))
            return 0
        print("TT_STAGE=BUNDLE_VALIDATED")
        c=require_production(root,b,args.selectors) if args.action=="publish" else load_config(args.selectors or root/"selectors.calibration.json")
        print("TT_STAGE=CONFIG_LOADED")
        cookies=read_cookies(args.cookies) if args.cookies else None
        print("TT_STAGE=COOKIE_PARSED")
        profile=args.profile.expanduser().resolve()
        journal=profile.parent/(profile.name+"-journal.json")
        with profile_lock(profile),browser_profile(profile,cookies is not None) as run_profile,sync_playwright() as pw:
            ctx=pw.chromium.launch_persistent_context(str(run_profile),headless=args.headless,locale="zh-CN",viewport={"width":1440,"height":1000})
            print("TT_STAGE=BROWSER_LAUNCHED")
            try:
                if cookies is not None:import_cookies(ctx,cookies)
                page=ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(HOME,wait_until="domcontentloaded",timeout=45000)
                print("TT_STAGE=HOME_LOADED")
                for _ in range(30):
                    try:
                        official(page)
                        if "/auth/" not in urlparse(page.url).path:
                            loc=configured(page,c,"account")
                            if loc is not None and normalized(loc.inner_text())==normalized(args.account):
                                break
                    except PWError:
                        pass
                    time.sleep(.4)
                verify_account(page,c,args.account,noninteractive=True)
                print("TT_STAGE=ACCOUNT_VERIFIED")
                security(page,c)
                page,fields=find_editor(page,c,noninteractive=True)
                print("TT_STAGE=EDITOR_VERIFIED")
                result=fill_markdown(page,fields,b,c)
                print("TT_STAGE=BODY_LAYOUT_VERIFIED")
                if not cover_upload(page,c,b["cover"]):
                    raise Stop("封面预览未读回确认，停止。")
                result["cover_verified"]=True
                print("TT_STAGE=COVER_VERIFIED")
                checks=settings_for_bundle(page,c,b)
                if not all(checks.values()):
                    raise Stop("稿件发文选项未全部读回确认，停止。")
                print("TT_STAGE=OPTIONS_VERIFIED")
                if args.action=="prepare":
                    print("仅准备稿件；未点击预览并发布。平台自动保存状态未核实。")
                    return 0
                official(page);security(page,c)
                # The trusted owner upload is the release instruction; no platform scheduling.
                if normalized(value(fields[0]))!=normalized(b["title"]):
                    raise Stop("提交前标题变化。")
                from article_bundle import expected_sequence
                if editor_sequence(fields[1])!=expected_sequence(b["blocks"]):
                    raise Stop("提交前图文顺序变化。")
                print("TT_STAGE=SUBMIT_STARTED")
                before_submit=None
                if args.freshness_dir is not None:
                    from freshness import require_fresh
                    before_submit=lambda phase: require_fresh(args.freshness_dir,phase)
                print(publish_once(page,c,journal,args.account,b["title"],b["body"].read_text(encoding="utf8"),before_submit=before_submit))
                return 0 if read_journal(journal)[-1]["state"]=="submitted" else 3
            finally:ctx.close()
    except (BundleError,Stop,PWError,OSError,ValueError) as exc:
        print("TT_STAGE="+("BUNDLE_ERROR" if isinstance(exc,BundleError) else "GUARD_STOP" if isinstance(exc,Stop) else "PLAYWRIGHT_ERROR" if isinstance(exc,PWError) else "IO_OR_VALUE_ERROR"))
        if isinstance(exc,PWError):
            import traceback
            allowed={"publish_bundle.py","upload_ui.py","md_layout.py","toutiao.py"}
            for frame in traceback.extract_tb(exc.__traceback__):
                if Path(frame.filename).name in allowed:
                    print("TT_UPLOAD_UI_JSON="+json.dumps({"pw_error_location":Path(frame.filename).name,"function":frame.name,"line":frame.lineno,"error_type":type(exc).__name__}))
        if isinstance(exc,Stop):
            reasons={"正文编辑器未获得焦点":"BODY_FOCUS_LOST","正文末尾光标未验证":"BODY_END_CARET_LOST","新段落光标未确认":"BODY_PARAGRAPH_CARET_LOST","原生粘贴前编辑器选区未确认":"BODY_PASTE_SELECTION_LOST","浏览器 HTML 粘贴未确认":"HTML_PASTE_FAILED","正文图片新增数量不一致":"BODY_DUPLICATE_IMAGES","正文图片上传没有获得":"BODY_IMAGE_UNVERIFIED","图文最终顺序":"BODY_FINAL_READBACK_MISMATCH","正文图片数量不一致":"BODY_FINAL_IMAGE_COUNT_MISMATCH","编辑器非空":"EDITOR_NOT_EMPTY","封面模式不可确认":"COVER_MODE_UNKNOWN","单图封面添加控件不可确认":"COVER_ADD_UNKNOWN","封面预览未读回确认":"COVER_READBACK_MISMATCH","稿件发文选项未全部读回确认":"OPTIONS_MISMATCH","出现安全验证":"SECURITY_VERIFICATION","当前不是头条号官方域名":"UNEXPECTED_DOMAIN","发布按钮":"PUBLISH_BUTTON_UNKNOWN"}
            for prefix,code in reasons.items():
                if prefix in str(exc):
                    print("TT_STAGE="+code)
                    break
        print("停止："+(str(exc) if isinstance(exc,(BundleError,Stop)) else "输入、浏览器或本地配置失败。"),file=sys.stderr)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
