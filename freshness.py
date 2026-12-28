"""Fresh remote folder and production-gate checks, without sending the GitHub token to the browser."""
from __future__ import annotations
import base64,json,re,subprocess,threading,time
from pathlib import Path
from toutiao import Stop

PHASES=("before-preview","before-confirm")
GATE="state/production-enabled.json"
VERIFIED_TEST=52242757937
VERIFIED_WORK="7724244090984104474"

def verify_current_folder(root,folder,ledger):
    """Compare only the exact article directory tree, not unrelated main commits."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:-[\w-]{1,100})?",folder):
        raise Stop("无法核实稿件目录。")
    try:
        original=subprocess.check_output(["git","rev-parse","HEAD:outbox/"+folder],cwd=root,text=True).strip()
    except (OSError,subprocess.SubprocessError):
        raise Stop("原始稿件版本不可核实。") from None
    if not re.fullmatch(r"[0-9a-f]{40}",original):
        raise Stop("原始稿件版本不可核实。")
    # This is a GitHub REST Contents read, never a private Toutiao endpoint.
    base=ledger.url.rsplit("/contents/",1)[0]+"/contents/"
    config=ledger.request("GET",base+GATE+"?ref=main")
    try:
        if config["encoding"]!="base64":raise ValueError()
        settings=json.loads(base64.b64decode(config["content"],validate=False))
    except (KeyError,TypeError,ValueError):
        raise Stop("正式发布开关不可核实。") from None
    if not isinstance(settings,dict) or settings.get("enabled") is not True or settings.get("verified_test")!=VERIFIED_TEST or settings.get("verified_work")!=VERIFIED_WORK:
        raise Stop("正式发布已暂停或未验收。")
    listing=ledger.request("GET",base+"outbox?ref=main")
    if not isinstance(listing,list):
        raise Stop("当前远端稿件目录无法核实。")
    rows=[x for x in listing if isinstance(x,dict) and x.get("name")==folder and x.get("type")=="dir"]
    if len(rows)!=1 or rows[0].get("sha")!=original:
        raise Stop("稿件已修改、删除或远端版本不明，禁止提交旧版本。")
    return True

def run_guard_server(directory,verify,stop):
    """Local file handshake. Parent alone owns the GitHub credential."""
    directory=Path(directory)
    served=set()
    while not stop.is_set():
        for phase in PHASES:
            request=directory/(phase+".request")
            if phase in served or not request.is_file():continue
            served.add(phase)
            try:
                ok=verify() is True
            except Exception:
                ok=False
            temp=directory/(phase+".tmp")
            temp.write_text("ok" if ok else "stop",encoding="ascii")
            temp.replace(directory/(phase+".answer"))
        stop.wait(.1)

def require_fresh(directory,phase,timeout=75):
    if phase not in PHASES:
        raise Stop("未知提交前检查阶段。")
    directory=Path(directory)
    if not directory.is_dir():raise Stop("提交前远端检查不可用。")
    request=directory/(phase+".request")
    answer=directory/(phase+".answer")
    # Each phase is allowed exactly once and no stale response may be reused.
    if request.exists() or answer.exists():raise Stop("提交前检查已使用。")
    request.write_text("check",encoding="ascii")
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if answer.is_file():
            if answer.read_text(encoding="ascii")=="ok":return
            raise Stop("远端版本或正式开关变化，未继续提交。")
        time.sleep(.1)
    raise Stop("提交前远端版本检查超时，未继续提交。")
