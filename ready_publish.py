"""Trusted owner push with a newly added READY marker: one approved version, one attempt."""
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


def select_added_folder(root,event):
    if event.get("ref")!="refs/heads/main" or event.get("deleted"):
        raise Stop("只允许 main 分支新增发布标记。")
    before,after=event.get("before",""),event.get("after","")
    import re
    if not re.fullmatch(r"[0-9a-f]{40}",before) or not re.fullmatch(r"[0-9a-f]{40}",after) or before=="0"*40:
        raise Stop("不能确认变更版本，停止。")
    head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip()
    if head!=after:
        raise Stop("当前 checkout 不是批准的提交版本。")
    diff=subprocess.check_output(["git","diff","--diff-filter=A","--name-only","-z",before,after],cwd=root)
    found=[]
    for p in diff.decode("utf8").split("\0"):
        parts=p.split("/")
        if len(parts)==3 and parts[0]=="outbox" and parts[2]=="publish.ready.json":
            found.append(parts[1])
    if len(found)!=1:
        raise Stop("每次仅允许新增一个 publish.ready.json；修改旧标记不触发重新发布。")
    return found[0]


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
        if os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("GITHUB_EVENT_NAME")!="push" or os.getenv("GITHUB_ACTOR")!="the-nine-nation":
            raise Stop("只接受已授权仓库本人的直接 push。")
        if os.getenv("ENABLE_PUBLISH")!="true":
            raise Stop("正式发布尚未启用。")
        event=json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        folder=select_added_folder(ROOT,event)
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
        ledger.claim(account,local_now().date().isoformat(),article,run)
        code=run_md(ROOT,cookie,account,folder)
        ledger.finish(run,"submitted_feedback" if code==0 else "unknown")
        print("收到提交反馈；还须核对审核及公开状态。" if code==0 else "未确认提交结果；持久化尝试已记录，禁止重复。")
        return code
    except (Stop,BundleError,ValueError,OSError,subprocess.SubprocessError,KeyError) as e:
        print("已停止："+(str(e) if isinstance(e,(Stop,BundleError)) else "配置或执行异常，未继续。"),file=sys.stderr)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
