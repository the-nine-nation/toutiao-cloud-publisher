"""Scheduled Beijing-time publisher: only today’s manually approved bundle, one attempt."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from datetime import datetime

from article_bundle import human_ready_bundle, BundleError
from publish_bundle import require_production
from cloud_job import GitHubLedger, TZ, local_now, read_secret, ROOT, run_browser, Stop


def select_today_folder(root, day):
    """Find exactly one ready directory matching the local calendar date."""
    import re
    base=root/"outbox"
    if base.is_symlink() or not base.is_dir():
        raise Stop("稿件根目录不存在或不安全。")
    key=day.isoformat()
    folders=[]
    for p in base.iterdir():
        if not re.fullmatch(re.escape(key)+r"(?:-[\w-]{1,100})?",p.name):
            continue
        if p.is_symlink():
            raise Stop("当日稿件目录不能是符号链接。")
        if not p.is_dir():
            continue
        marker=p/"publish.ready.json"
        if marker.is_symlink():
            raise Stop("发布标记不能是符号链接。")
        if marker.is_file():
            folders.append(p.name)
    if len(folders)>1:
        raise Stop("今天存在多个已标记发布的稿件；请只保留一个。")
    return folders[0] if folders else None


def select_nightly(root, now):
    """Skip delayed runs outside today's Beijing 21:00–23:59 window."""
    now=now.astimezone(TZ)
    if now.hour<21:
        return None
    return select_today_folder(root,now.date())


def verify_approved_version(root, folder):
    """Every article or asset edit after approval must be approved again."""
    import re
    path="outbox/"+folder
    marker=path+"/publish.ready.json"
    commit=subprocess.check_output(["git","log","-1","--format=%H","--",marker],cwd=root,text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40}",commit):
        raise Stop("无法核实稿件发布标记的提交。")
    diff=subprocess.run(["git","diff","--quiet",commit,"HEAD","--",path],cwd=root)
    if diff.returncode!=0:
        raise Stop("稿件在发布标记提交后发生修改；请作者重新核对并更新发布标记。")


def run_md(root,cookie,account,folder):
    with tempfile.TemporaryDirectory(prefix="tt-private-") as td:
        p=Path(td)/"cookies.json"
        with os.fdopen(os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w",encoding="utf8") as f:f.write(cookie)
        env={k:v for k,v in os.environ.items() if k not in {"TOUTIAO_COOKIES_JSON","GH_TOKEN","GITHUB_TOKEN","ACTIONS_RUNTIME_TOKEN"}}
        args=[sys.executable,str(root/"publish_bundle.py"),"--root",str(root),"--cookies",str(p),
              "--profile",str(Path(td)/"profile"),"--headless","publish","--folder",folder,"--account",account]
        try:
            r=subprocess.run(args,cwd=root,env=env,capture_output=True,timeout=240)
        except (OSError,subprocess.TimeoutExpired):
            return 3
        # No raw browser logs, cookies, or sensitive data in runner output.
        return r.returncode


def main():
    try:
        if (os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("GITHUB_EVENT_NAME")!="schedule"
                or os.getenv("GITHUB_REPOSITORY")!="the-nine-nation/toutiao-cloud-publisher"
                or os.getenv("GITHUB_REF")!="refs/heads/main"):
            raise Stop("只接受指定私有仓库 main 的夜间定时任务。")
        now=local_now()
        folder=select_nightly(ROOT,now)
        if folder is None:
            print("北京时间今日没有待发布稿件，或已错过当日发布窗口；跳过。")
            return 0
        if os.getenv("ENABLE_PUBLISH")!="true":
            raise Stop("正式发布尚未启用。")
        verify_approved_version(ROOT,folder)
        article=human_ready_bundle(ROOT,folder,require_ready=True)
        if article["ready"].get("human_written") is not True or article["ready"].get("ai") is not False:
            raise Stop("当前自动发布入口仅供本人独立创作且无 AI 生成内容的文章使用。")
        # Verify selectors before writing any external attempt.
        require_production(ROOT,article)
        cookie,account=read_secret()
        if run_browser("check-login",ROOT,cookie,account,config=ROOT/"selectors.production.json"):
            raise Stop("登录未确认，未创建发布尝试。")
        run=os.environ.get("GITHUB_RUN_ID","")+":"+os.environ.get("GITHUB_RUN_ATTEMPT","")
        import re
        if not re.fullmatch(r"\d+:\d+",run):raise Stop("运行标识不可验证。")
        ledger=GitHubLedger(os.environ.get("GITHUB_REPOSITORY"),os.environ.get("GH_TOKEN"))
        if local_now().date()!=now.date():
            raise Stop("北京时间已跨日，取消本次尝试。")
        ledger.claim(account,now.date().isoformat(),article,run)
        code=run_md(ROOT,cookie,account,folder)
        ledger.finish(run,"submitted_feedback" if code==0 else "unknown")
        print("收到提交反馈；还须核对审核及公开状态。" if code==0 else "未确认提交结果；持久化尝试已记录，禁止重复。")
        return code
    except (Stop,BundleError,ValueError,OSError,subprocess.SubprocessError,KeyError) as e:
        print("已停止："+(str(e) if isinstance(e,(Stop,BundleError)) else "配置或执行异常，未继续。"),file=sys.stderr)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
