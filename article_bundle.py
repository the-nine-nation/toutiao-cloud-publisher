"""Human-written private article bundles and an ordered, safe Markdown rendering plan."""
from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse

from markdown_it import MarkdownIt

MD = MarkdownIt("commonmark", {"html": False, "linkify": False})
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
MAX_IMAGE = 20_000_000


class BundleError(ValueError):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def norm(s):
    return re.sub(r"\s+", " ", s).strip()


@dataclass(frozen=True)
class Block:
    kind: str
    text: str = ""
    html: str = ""
    asset: str = ""
    alt: str = ""


def asset_path(folder, ref):
    if not isinstance(ref,str):
        raise BundleError("图片路径必须为字符串。")
    ref=unquote(ref)
    if "\\" in ref or not ref.startswith("asset/") or ref.count("/")!=1:
        raise BundleError("图片须使用 asset/文件名 的本地相对路径，不允许远程URL、转义路径或子目录。")
    name=ref.split("/",1)[1]
    if not name or name in (".","..") or not re.fullmatch(r"[\w .-]+",name) or name.startswith("."):
        raise BundleError("图片文件名不合法。")
    p=folder/"asset"/name
    if p.parent.is_symlink() or p.is_symlink() or not p.is_file() or p.suffix.lower() not in IMAGE_EXT:
        raise BundleError(f"图片不存在或扩展名不支持：{ref}")
    if not 0<p.stat().st_size<=MAX_IMAGE:
        raise BundleError(f"图片大小不合适：{ref}")
    return p


def inline_text(token):
    out=[]
    for x in token.children or []:
        if x.type in ("text","code_inline"):
            out.append(x.content)
        elif x.type in ("softbreak","hardbreak"):
            out.append(" ")
        elif x.type=="image":
            raise BundleError("正文图片必须独立占一段，用 ![说明](asset/文件名)；不能嵌入文字段落。")
        elif x.type=="link_open":
            href=x.attrGet("href") or ""
            if not href.startswith(("https://","http://","#")):
                raise BundleError("正文链接只接受 HTTP(S) 或页内锚点。")
        elif x.type in ("html_inline","html_block"):
            raise BundleError("原始 HTML 不支持。请使用普通 Markdown。")
    return norm("".join(out))


def parse_md(folder, raw):
    if not isinstance(raw,str) or not raw.strip():
        raise BundleError("article.md 不能为空。")
    if re.search(r"(?m)^\s*<\/?[A-Za-z!]",raw):
        raise BundleError("不支持原始 HTML。")
    tokens=MD.parse(raw)
    if len(tokens)<3 or tokens[0].type!="heading_open" or tokens[0].tag!="h1" or tokens[1].type!="inline":
        raise BundleError("article.md 第一段必须是 # 标题。")
    title=inline_text(tokens[1])
    if not 2<=len(title)<=30:
        raise BundleError("头条标题需为 2–30 字。")
    blocks=[]
    i=3
    while i<len(tokens):
        t=tokens[i]
        if t.nesting!=1 or t.type not in ("paragraph_open","heading_open","bullet_list_open","ordered_list_open","blockquote_open"):
            raise BundleError("只支持自然段、二/三级标题、列表、引用和独立图片；不支持代码块、表格、HTML 或分隔线。")
        depth=0;j=i
        for j in range(i,len(tokens)):
            depth+=tokens[j].nesting
            if depth==0: break
        chunk=tokens[i:j+1]
        if t.type=="heading_open" and t.tag not in ("h2","h3"):
            raise BundleError("标题之外只使用 ## / ### 小标题。")
        if t.type=="paragraph_open" and len(chunk)==3 and chunk[1].type=="inline":
            ch=chunk[1].children or []
            if len(ch)==1 and ch[0].type=="image":
                src=ch[0].attrGet("src") or ""
                asset_path(folder,src)
                alt=norm(ch[0].content)
                blocks.append(Block("image",asset=src,alt=alt))
                i=j+1;continue
        inline=[inline_text(x) for x in chunk if x.type=="inline"]
        txt=norm(" ".join(inline))
        if txt:
            if any(x.type=="heading_open" and x.tag not in ("h2","h3") for x in chunk):
                raise BundleError("正文仅支持二/三级标题。")
            markup=MD.renderer.render(chunk,MD.options,{})
            blocks.append(Block("text",text=txt,html=markup))
        i=j+1
    if not blocks or not any(x.kind=="text" for x in blocks):
        raise BundleError("没有可发布的正文。")
    return title,blocks


def expected_sequence(blocks):
    seq=[];text=[]
    def flush():
        if text:
            seq.append(norm(" ".join(text)));text.clear()
    for b in blocks:
        if b.kind=="image":
            flush();seq.append("<IMAGE>")
        else:
            text.append(b.text)
    flush()
    return seq


def preview_html(title,blocks):
    body=[]
    for b in blocks:
        if b.kind=="image":
            body.append(f'<figure><img src="{html.escape(b.asset,quote=True)}" alt="{html.escape(b.alt,quote=True)}"></figure>')
        else:
            body.append(b.html)
    return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>'+html.escape(title)+'</title><style>body{max-width:680px;margin:32px auto;padding:0 20px;font:18px/1.8 system-ui,sans-serif;color:#252525}img{display:block;max-width:100%;height:auto;margin:auto}figure{margin:20px 0}h2,h3{line-height:1.4}a{color:#2364ad}</style><article><h1>'+html.escape(title)+'</h1>'+''.join(body)+'</article></html>'


def human_ready_bundle(root, folder_name, require_ready=True):
    if not isinstance(folder_name,str) or Path(folder_name).name!=folder_name or not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:-[\w-]{1,100})?",folder_name):
        raise BundleError("目录请命名为 YYYY-MM-DD 或 YYYY-MM-DD-主题。")
    folder=root/"outbox"/folder_name
    if folder.is_symlink() or folder.parent.is_symlink() or not folder.is_dir():
        raise BundleError("文章目录不存在或为符号链接。")
    md=folder/"article.md"
    if md.is_symlink() or not md.is_file() or not 0<md.stat().st_size<=1_000_000:
        raise BundleError("需要 article.md（UTF-8，最多1MB）。")
    raw=md.read_bytes()
    title,blocks=parse_md(folder,raw.decode("utf-8-sig"))
    ready=folder/"publish.ready.json"
    cfg={}
    if ready.exists():
        if ready.is_symlink() or ready.stat().st_size>20_000:
            raise BundleError("发布标记文件不合法。")
        cfg=json.loads(ready.read_text(encoding="utf8"))
        if not isinstance(cfg,dict): raise BundleError("发布标记必须是 JSON 对象。")
    if require_ready:
        if cfg.get("ready") is not True or cfg.get("reviewed") is not True or cfg.get("checked_duplicates") is not True or cfg.get("images_authorized") is not True:
            raise BundleError("须由作者本人完成审核、确认查重和图片使用权，并在发布标记里明确 ready=true。")
        if not isinstance(cfg.get("ai"),bool) or not isinstance(cfg.get("original"),bool) or not isinstance(cfg.get("first_release"),bool):
            raise BundleError("必须如实声明 ai、original、first_release。")
        if cfg["ai"] and (cfg["original"] or cfg["first_release"]):
            raise BundleError("AI创作内容不能声明原创或头条首发，必须如实标识。")
        if cfg["first_release"] and (not cfg["original"] or cfg.get("exclusive_72h") is not True):
            raise BundleError("头条首发需本人原创且确认72小时独家发布。")
        if cfg.get("original") and cfg.get("human_written") is not True:
            raise BundleError("原创声明须确认本人创作。")
    cover_ref=cfg.get("cover")
    if not cover_ref:
        covers=[p for p in (folder/"asset").glob("cover.*") if p.suffix.lower() in IMAGE_EXT and p.is_file()]
        if len(covers)!=1:
            raise BundleError("请提供唯一的 asset/cover.jpg、png 或 webp（或在发布标记写明 cover）。")
        cover_ref="asset/"+covers[0].name
    cover=asset_path(folder,cover_ref)
    paths={cover_ref:cover}
    for b in blocks:
        if b.kind=="image": paths[b.asset]=asset_path(folder,b.asset)
    asset_hashes={name:sha(p.read_bytes()) for name,p in sorted(paths.items())}
    digest=sha(canonical({"md_sha256":sha(raw),"assets":asset_hashes,"ready":cfg}))
    return {"folder":folder,"folder_name":folder_name,"title":title,"blocks":blocks,"body":md,"cover":cover,
            "digest":digest,"title_hash":sha(norm(title).encode()),"body_hash":sha(canonical(expected_sequence(blocks))),
            "assets":asset_hashes,"ready":cfg,"manifest":{"ai":cfg.get("ai",False),"first_release":cfg.get("first_release",False),"original":cfg.get("original",False)}}

def owner_upload_bundle(root, folder_name):
    """Main-branch owner uploads are the release instruction; no per-article marker."""
    b=human_ready_bundle(root,folder_name,require_ready=False)
    legacy=b["ready"]
    if legacy.get("ai") is True or legacy.get("human_written") is False:
        raise BundleError("该稿件含有已声明的AI创作成分，不能使用人工原创发布入口。")
    # The owner requested this inbox exclusively for their independently written,
    # first-release articles with authorized non-generated images. No flag file.
    b["ready"]={"ai":False,"original":True,"first_release":True,"exclusive_72h":True}
    b["manifest"]={"ai":False,"original":True,"first_release":True}
    return b
