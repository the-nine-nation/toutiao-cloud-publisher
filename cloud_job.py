"""Small, deterministic GitHub-hosted runner wrapper; no AI calls or undisclosed API."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from toutiao import normalized, validate_article, Stop

ROOT = Path(__file__).resolve().parent
TZ = ZoneInfo("Asia/Shanghai")
LEDGER = "state/publish-ledger.json"
MAX = 1_000_000
BRANCH = "main"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def local_now():
    return datetime.now(TZ)


def day_key(value):
    try:
        d = date.fromisoformat(value)
    except ValueError:
        raise Stop("日期必须是 YYYY-MM-DD。") from None
    if d.isoformat() != value:
        raise Stop("日期格式不合法。")
    return d


def safe_file(folder, name, suffixes):
    # Only direct children. Never resolve arbitrary paths, symlinks, or outside repository.
    if not isinstance(name, str) or Path(name).name != name or "/" in name or "\\" in name or name in (".", ".."):
        raise Stop("稿件文件名不合法。")
    p = folder / name
    if p.is_symlink() or not p.is_file() or p.suffix.lower() not in suffixes:
        raise Stop(f"缺少所需稿件文件：{name}")
    return p


def bundle(root, day):
    d = day_key(day)
    folder = root / "outbox" / day
    if folder.is_symlink() or folder.parent.is_symlink():
        raise Stop("不接受符号链接目录。")
    m = safe_file(folder, "manifest.json", {".json"})
    if m.stat().st_size > 200_000:
        raise Stop("稿件清单过大。")
    obj = json.loads(m.read_text(encoding="utf-8"))
    if not isinstance(obj, dict) or obj.get("date") != d.isoformat():
        raise Stop("清单日期与任务日期不符。")
    if not isinstance(obj.get("title"), str) or not isinstance(obj.get("ai"), bool):
        raise Stop("必须填写标题和真实的 AI 声明。")
    if not isinstance(obj.get("sources"), list) or not obj["sources"]:
        raise Stop("必须记录经核实的来源。")
    if not all(isinstance(v, str) and v.startswith("https://") for v in obj["sources"]):
        raise Stop("来源应为 HTTPS 链接。")
    if not isinstance(obj.get("cover_rights"), str) or not obj["cover_rights"].strip():
        raise Stop("必须记录封面使用依据。")
    body = safe_file(folder, obj.get("body"), {".txt", ".md"})
    cover = safe_file(folder, obj.get("cover"), {".jpg", ".jpeg", ".png", ".webp"})
    if body.stat().st_size > 1_000_000 or not 0 < cover.stat().st_size <= 20_000_000:
        raise Stop("正文或封面文件尺寸不合适。")
    body_bytes = body.read_bytes()
    cover_bytes = cover.read_bytes()
    title, text = validate_article(obj["title"], body_bytes.decode("utf-8-sig"))
    if obj.get("body_sha256") != sha(body_bytes) or obj.get("cover_sha256") != sha(cover_bytes):
        raise Stop("稿件正文或封面哈希与清单不一致。请重新生成审核摘要。")
    # Every manifest field (including facts/rights/disclosure), body, and cover is covered.
    review = sha(canonical({"manifest": obj, "body_sha256": sha(body_bytes), "cover_sha256": sha(cover_bytes)}))
    return {"manifest": obj, "title": title, "text": text, "body": body, "cover": cover, "digest": review,
            "title_hash": sha(normalized(title).encode()), "body_hash": sha(normalized(text).encode())}


def require_config(root):
    p = root / "selectors.production.json"
    if p.is_symlink() or not p.is_file():
        raise Stop("未通过真实编辑器校准（缺 selectors.production.json），拒绝发布。")
    obj = json.loads(p.read_text(encoding="utf-8"))
    keys = ["account", "cover_ready", "ad", "ai", "first", "original", "schedule", "sync", "publish", "security", "success"]
    if not isinstance(obj, dict) or not all(isinstance(obj.get(k), list) and obj[k] and all(isinstance(v,str) and v.strip() for v in obj[k]) for k in keys):
        raise Stop("生产选择器不完整，拒绝无人值守发布。")
    if not (obj.get("cover_input") or obj.get("cover_upload")):
        raise Stop("未校准封面上传控件。")
    return p


def check_duplicate(rows, account, day, article):
    for r in rows:
        if r.get("account_hash") != sha(account.encode()):
            continue
        if r.get("day") == day or r.get("title_hash") == article["title_hash"] or r.get("body_hash") == article["body_hash"]:
            raise Stop("远端台账已有同账号今日/相同标题/相同正文的尝试，联查平台作品管理；禁止自动重试。")


class GitHubLedger:
    """REST Contents API + SHA compare-and-swap. A failed/uncertain write must never trigger a publish."""
    def __init__(self, repo, token):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo or "") or not token:
            raise Stop("缺少合法 GitHub 仓库/运行器授权。")
        self.url = f"https://api.github.com/repos/{repo}/contents/{LEDGER}"
        self.token = token

    def request(self, method, url, body=None):
        data = None if body is None else canonical(body)
        req = Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        })
        try:
            with urlopen(req, timeout=20) as r:
                return json.loads(r.read(MAX + 1))
        except (HTTPError, URLError, OSError, ValueError):
            # Do not expose URLs, response body, request headers or credentials.
            raise Stop("远端台账读写失败/状态未知，禁止提交或重复提交。") from None

    def load(self):
        result = self.request("GET", f"{self.url}?ref={BRANCH}")
        if not isinstance(result, dict) or result.get("encoding") != "base64" or not result.get("sha"):
            raise Stop("远端台账格式错误。")
        try:
            rows = json.loads(base64.b64decode(result["content"]))
        except (KeyError, ValueError):
            raise Stop("远端台账不能解析。") from None
        if not isinstance(rows, list) or not all(isinstance(x, dict) for x in rows):
            raise Stop("远端台账不能解析。")
        return rows, result["sha"]

    def save(self, rows, old_sha, message):
        r = self.request("PUT", self.url, {
            "message": message, "branch": BRANCH, "sha": old_sha,
            "content": base64.b64encode(json.dumps(rows,ensure_ascii=False,indent=2).encode()).decode(),
        })
        if not isinstance(r, dict) or not r.get("commit", {}).get("sha"):
            raise Stop("远端台账写入结果未确认，停止。")

    def claim(self, account, day, article, run_id):
        rows, version = self.load()
        check_duplicate(rows, account, day, article)
        rows.append({"account_hash": sha(account.encode()), "day": day, "title_hash": article["title_hash"],
                     "body_hash": article["body_hash"], "bundle": article["digest"], "run": run_id,
                     "status": "attempted_unconfirmed", "at": local_now().isoformat()})
        self.save(rows, version, f"Record publish attempt {day} [skip ci]")

    def finish(self, run_id, status):
        rows, version = self.load()
        matches = [r for r in rows if r.get("run") == run_id and r.get("status") == "attempted_unconfirmed"]
        if len(matches) != 1:
            raise Stop("无法唯一匹配本次提交记录，保持未知状态。")
        matches[0]["status"] = status
        matches[0]["finished_at"] = local_now().isoformat()
        self.save(rows, version, f"Record publish result [skip ci]")


def read_secret():
    cookie = os.environ.get("TOUTIAO_COOKIES_JSON", "")
    account = os.environ.get("TOUTIAO_ACCOUNT", "").strip()
    if not cookie or not account:
        raise Stop("缺少 TOUTIAO_COOKIES_JSON 或 TOUTIAO_ACCOUNT；请通过仓库 Secret/变量配置，不要在聊天中分享。")
    if len(cookie.encode()) > 48_000:
        raise Stop("Cookie 原文过大，请使用平台支持的安全配置方式，不得公开。")
    return cookie, account


def login_diagnostic(output):
    """Map only known, constant messages to safe summaries; never expose raw logs."""
    text = output.decode("utf-8", errors="replace") if isinstance(output, bytes) else str(output)
    # Fixed header parser codes distinguish syntax, copy style and ambiguous duplicate names.
    for code in ('NOT_TEXT','EMPTY','INVALID_CONTROL','MULTIPLE_LINES','INVALID_NAME_OR_ATTRIBUTE','INVALID_VALUE','CONFLICTING_DUPLICATE'):
        if 'COOKIE_HEADER_' + code in text:
            return 'COOKIE_HEADER_' + code
    known = [
        (("回读与输入不一致", "发布前稿件回读不一致"), "EDITOR_READBACK_MISMATCH"),
        (("编辑器已有不同内容",), "EDITOR_ALREADY_HAS_CONTENT"),
        (("未找到唯一文章编辑器", "还是找不到唯一标题/正文输入框"), "EDITOR_SELECTOR_NOT_VERIFIED"),
        (("Cookie 文件不存在", "无法读取 Cookie JSON", "Cookie JSON 应为", "Cookie JSON 应包含", "Cookie 请求头", "无法读取 Cookie 文件", "Cookie 项缺少", "Cookie 内容格式", "Cookie 域名格式", "Cookie path 格式", "必须明确指定", "Cookie 不能同时包含", "Cookie 有效期格式", "Cookie 安全字段", "Cookie sameSite", "不支持分区 Cookie", "Cookie 文件含重复项"), "COOKIE_INVALID_FORMAT"),
        (("Cookie 文件包含非 toutiao.com 域", "仅接受头条官方 HTTPS Cookie URL"), "COOKIE_WRONG_DOMAIN"),
        (("Cookie 已全部过期",), "COOKIE_EXPIRED_FILE"),
        (("Cookie 导入失败", "Cookie 文件权限过宽"), "COOKIE_IMPORT_FAILED"),
        (("头条号会话未登录或已过期",), "SESSION_NOT_RECOGNIZED"),
        (("出现安全验证",), "PLATFORM_VERIFICATION_REQUIRED"),
        (("当前无法唯一确认账号昵称",), "ACCOUNT_NICKNAME_NOT_VERIFIED"),
        (("当前不是头条号官方域名",), "REDIRECT_OUTSIDE_CREATOR_SITE"),
        (("net::ERR_", "Page.goto: Timeout", "Navigation timeout", "ERR_HTTP_RESPONSE_CODE_FAILURE"), "SITE_ACCESS_OR_NETWORK_FAILED"),
        (("BrowserType.launch", "Executable doesn't exist", "Target page, context or browser has been closed"), "BROWSER_RUNTIME_FAILED"),
    ]
    for markers, code in known:
        if any(m in text for m in markers):
            return code
    return "UNKNOWN_SAFE_STOP"


LOGIN_RETRY_DELAYS = (5, 10, 20)


def _run_browser_process(action, args, root, env):
    """Retry only the read-only check. Each process opens a fresh browser profile."""
    delays = LOGIN_RETRY_DELAYS if action == "check-login" else ()
    for attempt in range(len(delays) + 1):
        result = subprocess.run(args, cwd=root, env=env, capture_output=True, timeout=180)
        if result.returncode == 0 or attempt == len(delays):
            return result
        diagnostic = login_diagnostic(result.stdout + b"\n" + result.stderr)
        if diagnostic != "SITE_ACCESS_OR_NETWORK_FAILED":
            return result
        delay = delays[attempt]
        print(f"AUTH_RETRY={attempt + 1}/{len(delays)} reason={diagnostic} delay={delay}s", flush=True)
        time.sleep(delay)


def run_browser(action, root, cookie, account, article=None, config=None):
    with tempfile.TemporaryDirectory(prefix="tt-private-") as temp:
        tmp = Path(temp)
        # Only ephemeral runner file. Never commit, upload or print credential.
        p = tmp / "cookies.json"
        with os.fdopen(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            f.write(cookie)
        args = [sys.executable, str(root / "toutiao.py"), "--headless", "--profile", str(tmp / "profile"), "--cookies", str(p)]
        if config:
            args += ["--selectors", str(config)]
        if os.environ.get("TEST_CHROMIUM") and os.environ.get("GITHUB_ACTIONS") != "true":
            args += ["--browser-executable", os.environ["TEST_CHROMIUM"]]
        args += [action, "--account", account]
        if article:
            args += ["--title", article["title"], "--file", str(article["body"]), "--cover", str(article["cover"]),
                     "--ai", "yes" if article["manifest"]["ai"] else "no"]
        if action == "publish":
            args += ["--reviewed", "--checked-duplicates", "--non-interactive"]
        # Credential exists only in file, not terminal args or child environment.
        env = {k: v for k, v in os.environ.items()
               if k not in {"TOUTIAO_COOKIES_JSON","GH_TOKEN","GITHUB_TOKEN","ACTIONS_RUNTIME_TOKEN"}}
        try:
            result = _run_browser_process(action, args, root, env)
        except (OSError, subprocess.TimeoutExpired):
            if action in ('check-login','inspect-editor','calibrate-draft','inspect-test-draft','inspect-test-publication'):
                print('AUTH_DIAGNOSTIC=RUNNER_TIMEOUT_OR_LAUNCH_ERROR')
            return 3
        # Only the fixed classification is emitted; never copy raw browser output or credentials.
        if action in ('check-login','inspect-editor','calibrate-draft','inspect-test-draft','inspect-test-publication'):
            diagnostic = 'ACCOUNT_VERIFIED' if result.returncode == 0 else login_diagnostic(result.stdout + b'\n' + result.stderr)
            print('AUTH_DIAGNOSTIC=' + diagnostic)
        if action in ('inspect-editor','calibrate-draft','inspect-test-draft','inspect-test-publication') and result.returncode == 0:
            marker = {'inspect-editor':'TT_INSPECT_JSON=','calibrate-draft':'TT_DRAFT_JSON=','inspect-test-draft':'TT_EXISTING_DRAFT_JSON=','inspect-test-publication':'TT_PUBLICATION_JSON='}[action]
            for line in result.stdout.decode('utf-8',errors='replace').splitlines():
                if line.startswith(marker):
                    try:
                        metadata=json.loads(line[len(marker):])
                        if isinstance(metadata,dict) and len(line) < 120_000:
                            print(marker+json.dumps(metadata,ensure_ascii=False))
                    except ValueError:
                        return 2
        return result.returncode


def assert_publish_allowed(args, root):
    if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("GITHUB_REF") != f"refs/heads/{BRANCH}" or os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch":
        raise Stop("仅允许受信任 main 分支上的人工 workflow_dispatch 正式发布。")
    if os.getenv("ENABLE_PUBLISH") != "true" or not args.confirm_duplicates:
        raise Stop("发布开关未启用或尚未确认平台查重。")
    d = day_key(args.date)
    now = local_now()
    if d != now.date() or now.weekday() == 0:
        raise Stop("只允许当天已审核文章，周一不发文。")
    article = bundle(root, args.date)
    if args.approval_sha256 != article["digest"]:
        raise Stop("审批摘要与内容不符，禁止提交；重新审核完整稿件。")
    conf = require_config(root)
    return article, conf


def report(root, today):
    # This report is execution telemetry only. No impressions/read/earnings data exists in this ledger.
    rows = json.loads((root / LEDGER).read_text(encoding="utf-8"))
    end = today - timedelta(days=today.weekday())
    start = end - timedelta(days=7)
    subset = [r for r in rows if start.isoformat() <= r.get("day", "") < end.isoformat()]
    counts = {s: sum(r.get("status") == s for r in subset) for s in ("attempted_unconfirmed","submitted_feedback","unknown")}
    print(json.dumps({"week_start":start.isoformat(),"week_end_exclusive":end.isoformat(),
                      "attempts":len(subset),"counts":counts,
                      "platform_metrics":"未读取头条后台，展现/阅读/收益均未知；提交反馈不是公开状态"}, ensure_ascii=False))


def main(argv=None, root=ROOT):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="action", required=True)
    review = sub.add_parser("review", help="计算稿件审核摘要（只读）")
    review.add_argument("--date", required=True)
    sub.add_parser("check-login", help="云端只读认证检查")
    sub.add_parser("inspect-test-publication", help="只读核对用户测试文章状态")
    sub.add_parser("inspect-editor", help="只读获取编辑器控件元数据，不填写不发布")
    sub.add_parser("calibrate-draft", help="只写一次测试草稿，不发布")
    sub.add_parser("inspect-test-draft", help="仅查看已有测试草稿")
    pub = sub.add_parser("publish", help="需显式授权；默认关闭")
    pub.add_argument("--date", required=True)
    pub.add_argument("--approval-sha256", required=True)
    pub.add_argument("--confirm-duplicates", action="store_true")
    sub.add_parser("week-report", help="只读 AWS/GitHub 状态台账摘要，不访问头条")
    args = p.parse_args(argv)
    try:
        if args.action == "review":
            print(bundle(root,args.date)["digest"])
            return 0
        if args.action == "week-report":
            report(root, local_now().date())
            return 0
        if args.action == "calibrate-draft":
            if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("GITHUB_REF") != "refs/heads/main" or os.getenv("GITHUB_RUN_ATTEMPT") != "1":
                raise Stop("测试草稿仅允许明确的一次受信任工作流，禁止重跑。")
            cookie,account = read_secret()
            config=root/"selectors.calibration.json"
            if not config.is_file():
                raise Stop("未提供已现场识别的校准选择器。")
            status=run_browser("calibrate-draft",root,cookie,account,config=config)
            print("测试草稿回读检查完成；未点击发布。" if status==0 else "测试草稿结果未确认；可能自动保存，请不要重复创建。")
            return status
        if args.action in ("check-login","inspect-editor","inspect-test-draft","inspect-test-publication"):
            cookie,account = read_secret()
            config = root / ("selectors.calibration.json" if args.action=="inspect-test-draft" else "selectors.production.json")
            status = run_browser(args.action,root,cookie,account,config=config if config.exists() else None)
            print("登录账号已识别（只读；不代表可发文）" if not status else "登录未确认/网络或验证阻塞；未尝试发布。")
            return status
        article,config = assert_publish_allowed(args,root)
        cookie,account = read_secret()
        # Verify login in the current cloud runner before recording any publish intent.
        if run_browser("check-login", root, cookie, account, config=config):
            raise Stop("云端只读登录未确认，未创建发布尝试。")
        run = os.environ.get("GITHUB_RUN_ID","") + ":" + os.environ.get("GITHUB_RUN_ATTEMPT","")
        if not re.fullmatch(r"\d+:\d+", run):
            raise Stop("缺失运行标识。")
        ledger = GitHubLedger(os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GH_TOKEN"))
        # Durable external reservation before starting any possible submission. This is intentionally conservative.
        ledger.claim(account,args.date,article,run)
        status = run_browser("publish",root,cookie,account,article,config)
        ledger.finish(run,"submitted_feedback" if status == 0 else "unknown")
        print("收到提交反馈；须核对审核和公开状态。" if status == 0 else "未确认发布结果；已记录尝试，先查平台，不会重试。")
        return status
    except (Stop, ValueError, OSError, UnicodeError) as e:
        # Source validation errors do not include credential content. Avoid printing arbitrary parse errors.
        print(f"停止：{e if isinstance(e, Stop) else '配置/输入/执行异常，未继续'}",file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
