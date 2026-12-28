"""Owner-upload event publishing with exact-version test and durable no-repeat guard."""
import json, os, re, subprocess, sys, tempfile
from pathlib import Path
from article_bundle import owner_upload_bundle, BundleError
from publish_bundle import require_production
from cloud_job import GitHubLedger, local_now, read_secret, ROOT, run_browser, Stop, login_diagnostic

REPO="the-nine-nation/toutiao-cloud-publisher"
OWNER="the-nine-nation"
REQUEST="state/publish-test-request.json"
TEST_FOLDER="2026-12-27-少用社交媒体多修本心"
RECONCILED_TEST_RUN="52074378032:1"
RECONCILIATION_PROBE=52237751823
FINAL_TEST_RUN="52240284966:1"
FINAL_TEST_PROBE=52240683016
CONTINUING_TEST_RUN="52241649080:1"
CONTINUING_TEST_PROBE=52242043152
RETRY_PROBES={RECONCILED_TEST_RUN:RECONCILIATION_PROBE,FINAL_TEST_RUN:FINAL_TEST_PROBE,CONTINUING_TEST_RUN:CONTINUING_TEST_PROBE}
RETRY_CHAINS={RECONCILED_TEST_RUN:(RECONCILED_TEST_RUN,),FINAL_TEST_RUN:(RECONCILED_TEST_RUN,FINAL_TEST_RUN),CONTINUING_TEST_RUN:(RECONCILED_TEST_RUN,FINAL_TEST_RUN,CONTINUING_TEST_RUN)}

def changed_paths(root,event):
    if event.get("ref")!="refs/heads/main" or event.get("deleted"):
        raise Stop("仅处理 main 分支的有效上传。")
    before,after=event.get("before",""),event.get("after","")
    if not all(re.fullmatch(r"[0-9a-f]{40}",x) and x!="0"*40 for x in (before,after)):
        raise Stop("无法核实 GitHub 提交版本。")
    if subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip()!=after:
        raise Stop("当前 checkout 不是本次上传的提交。")
    result=subprocess.check_output(["git","diff","--diff-filter=AM","--name-only","-z",before,after],cwd=root)
    return result.decode("utf8").split("\0")

def folders_from_paths(paths):
    folders=set()
    for path in paths:
        p=path.split("/")
        if len(p) not in (3,4) or p[0]!="outbox" or not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:-[\w-]{1,100})?",p[1]):
            continue
        if (len(p)==3 and p[2]=="article.md") or (len(p)==4 and p[2]=="asset" and Path(p[3]).suffix.lower() in (".jpg",".jpeg",".png",".webp")):
            folders.add(p[1])
    return sorted(folders)

def check_test_request(root,paths):
    if REQUEST not in paths:
        raise Stop("没有新提交的测试请求。")
    p=root/REQUEST
    if p.is_symlink() or p.stat().st_size>10000:
        raise Stop("测试请求不合法。")
    obj=json.loads(p.read_text())
    if obj.get("folder")!=TEST_FOLDER:
        raise Stop("测试仅允许用户明确指定的《少用社交媒体，多修本心》。")
    sha=obj.get("article_commit","")
    if not re.fullmatch(r"[0-9a-f]{40}",sha):
        raise Stop("测试稿件版本不可核实。")
    if subprocess.run(["git","diff","--quiet",sha,"HEAD","--","outbox/"+TEST_FOLDER],cwd=root).returncode!=0:
        raise Stop("测试文章与用户指定版本不一致。")
    return TEST_FOLDER

class UploadLedger(GitHubLedger):
    def claim(self,account,day,article,run_id,retry_of=None):
        from cloud_job import sha
        rows,version=self.load()
        exempt=set()
        if retry_of is not None:
            # Only the exact separately approved test reconciliation(s).
            # Both earlier unknown records remain permanently in the ledger.
            if retry_of not in RETRY_PROBES or article["folder_name"]!=TEST_FOLDER:
                raise Stop("重试不属于获准的单篇测试。")
            chain=RETRY_CHAINS[retry_of]
            exempt=set(chain)
            for index,prior_run in enumerate(chain):
                prior=[r for r in rows if r.get("run")==prior_run and r.get("status")=="unknown"
                       and r.get("account_hash")==sha(account.encode()) and r.get("folder")==article["folder_name"]
                       and r.get("title_hash")==article["title_hash"] and r.get("body_hash")==article["body_hash"]
                       and r.get("bundle")==article["digest"]]
                if len(prior)!=1 or (index>0 and prior[0].get("retry_of")!=chain[index-1]):
                    raise Stop("旧尝试与已核对的精确稿件版本不一致。")
            if any(r.get("retry_of")==retry_of for r in rows):
                raise Stop("一次重试许可已使用。")
        for r in rows:
            if r.get("run") in exempt:
                continue
            if r.get("account_hash")!=sha(account.encode()) or r.get("status")=="pre_submit_failed":
                continue
            if r.get("folder")==article["folder_name"] or r.get("title_hash")==article["title_hash"] or r.get("body_hash")==article["body_hash"]:
                raise Stop("该稿件已有发布尝试，不重复发表；先核对后台。")
        entry={"account_hash":sha(account.encode()),"day":day,"folder":article["folder_name"],"title_hash":article["title_hash"],
               "body_hash":article["body_hash"],"bundle":article["digest"],"run":run_id,"status":"attempted_unconfirmed","at":local_now().isoformat()}
        if retry_of is not None:
            entry.update({"retry_of":retry_of,"reconciliation_probe":RETRY_PROBES[retry_of],"owner_confirmed_no_record":True})
        rows.append(entry)
        self.save(rows,version,"Record approved owner upload attempt [skip ci]")

def run_upload(root,cookie,account,folder,prepare_only=False,freshness_check=None):
    with tempfile.TemporaryDirectory(prefix="tt-private-") as td:
        base=Path(td)
        p=base/"cookies.json"
        with os.fdopen(os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w",encoding="utf8") as f:
            f.write(cookie)
        env={k:v for k,v in os.environ.items() if k not in {"TOUTIAO_COOKIES_JSON","GH_TOKEN","GITHUB_TOKEN","ACTIONS_RUNTIME_TOKEN"}}
        args=[sys.executable,str(root/"publish_bundle.py"),"--root",str(root),"--cookies",str(p),"--profile",str(base/"profile"),"--headless","--selectors",str(root/"selectors.production.json"),"prepare" if prepare_only else "publish","--folder",folder,"--account",account]
        stop=worker=None
        if freshness_check is not None:
            from threading import Event,Thread
            from freshness import run_guard_server
            directory=base/"freshness"
            directory.mkdir(mode=0o700)
            # Before action positional arguments; pass no token to child.
            action_index=args.index("prepare" if prepare_only else "publish",2)
            args[action_index:action_index]=["--freshness-dir",str(directory)]
            stop=Event()
            worker=Thread(target=run_guard_server,args=(directory,freshness_check,stop),daemon=True)
            worker.start()
        try:
            result=subprocess.run(args,cwd=root,env=env,capture_output=True,timeout=360)
        except (OSError,subprocess.TimeoutExpired):
            return 3,"unknown"
        finally:
            if stop is not None:
                stop.set()
                worker.join(timeout=45)
        # Emit fixed diagnostic tokens, never raw stdout/stderr or article text.
        for line in result.stdout.decode("utf8",errors="replace").splitlines():
            if re.fullmatch(r"TT_STAGE=[A-Z_]+",line):
                print(line)
            elif line.startswith(("TT_UPLOAD_UI_JSON=","TT_IMAGE_NET_JSON=")) and len(line)<40000:
                try:
                    obj=json.loads(line.split("=",1)[1])
                    if isinstance(obj,dict): print(line.split("=",1)[0]+"="+json.dumps(obj,ensure_ascii=False))
                except ValueError:pass
        if result.returncode==0:
            return 0,"prepared_verified" if prepare_only else "submitted_feedback"
        print("UPLOAD_DIAGNOSTIC="+login_diagnostic(result.stdout+b"\n"+result.stderr))
        if not (base/"profile-journal.json").exists() and result.returncode==2:
            return 2,"pre_submit_failed"
        return result.returncode,"unknown"

def main():
    try:
        if (os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("GITHUB_EVENT_NAME")!="push" or
            os.getenv("GITHUB_REPOSITORY")!=REPO or os.getenv("GITHUB_ACTOR")!=OWNER or os.getenv("GITHUB_REF")!="refs/heads/main"):
            raise Stop("仅信任该私有仓库所有者的 main 上传。")
        paths=changed_paths(ROOT,json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text()))
        test="--test" in sys.argv[1:]
        if test:
            folder=check_test_request(ROOT,paths)
        else:
            if os.getenv("ENABLE_PUBLISH")!="true":
                print("正式自动发布尚未开启。");return 0
            folders=folders_from_paths(paths)
            if not folders:
                print("没有新增或更新的文章，跳过。");return 0
            if len(folders)!=1:
                raise Stop("一次请上传一篇文章，避免多篇并发。")
            folder=folders[0]
        try:
            article=owner_upload_bundle(ROOT,folder)
        except BundleError:
            if test:raise
            print("稿件尚不完整或格式无效；不会登录或发布，上传剩余文件后再检查。")
            return 0
        require_production(ROOT,article)
        cookie,account=read_secret()
        if run_browser("check-login",ROOT,cookie,account,config=ROOT/"selectors.production.json"):
            raise Stop("登录未确认，未创建发布尝试。")
        if test and json.loads((ROOT/REQUEST).read_text()).get("mode")=="prepare":
            code,status=run_upload(ROOT,cookie,account,folder,prepare_only=True)
            print("PREPARE_RESULT="+status.upper())
            return code
        run=os.environ.get("GITHUB_RUN_ID","")+":"+os.environ.get("GITHUB_RUN_ATTEMPT","")
        if not re.fullmatch(r"\d+:\d+",run):raise Stop("无有效运行标识。")
        ledger=UploadLedger(REPO,os.getenv("GH_TOKEN"))
        retry_of=None
        if test:
            request=json.loads((ROOT/REQUEST).read_text())
            if "retry_of" in request:
                candidate=request.get("retry_of")
                if candidate not in RETRY_PROBES or request.get("reconciliation_probe")!=RETRY_PROBES[candidate] or request.get("owner_approved_once") is not True:
                    raise Stop("重试请求未经单篇核对和授权。")
                retry_of=candidate
        freshness_check=None
        if not test:
            from freshness import verify_current_folder
            freshness_check=lambda:verify_current_folder(ROOT,folder,ledger)
            freshness_check()
        ledger.claim(account,local_now().date().isoformat(),article,run,retry_of=retry_of)
        code,status=run_upload(ROOT,cookie,account,folder,freshness_check=freshness_check)
        ledger.finish(run,status)
        print("PUBLISH_RESULT="+status.upper())
        return code
    except (Stop,BundleError,ValueError,OSError,subprocess.SubprocessError,KeyError) as e:
        print("停止："+(str(e) if isinstance(e,(Stop,BundleError)) else "配置、网络或浏览器运行异常。"),file=sys.stderr)
        return 2

if __name__=="__main__":
    raise SystemExit(main())
