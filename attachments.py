"""Bounded phone transfers. The relay carries the same small requests as LAN."""
import base64
import hashlib
import os
import re
import secrets
import stat
import threading
import time
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote

from link_error import Problem

MB = 1024 * 1024
UPLOAD = 16 * MB
IMAGE = 8 * MB
DOWNLOAD = 128 * MB
CHUNK = 45 * 1024
BLOCK = 384 * 1024
TYPES = {"image/png":"png", "image/jpeg":"jpg", "image/webp":"webp", "image/gif":"gif"}
BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]')
PRIVATE = (".env", ".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".llrelay", ".pass")


def valid_name(name):
    return (isinstance(name, str) and 0 < len(name) <= 255 and not BAD.search(name)
            and not name.startswith(".") and not name.endswith((" ", "."))
            and not PureWindowsPath(name).is_reserved()
            and not name.lower().endswith(PRIVATE) and ".env." not in name.lower()
            and name.lower() not in ("id_rsa","id_ed25519","credentials","desktop.ini"))


def image_type(raw):
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "image/webp"
    raise Problem(400, "请选择 PNG、JPEG、WebP 或 GIF 图片")


def block(raw, size, version):
    return dict(bytes=base64.b64encode(raw).decode("ascii"), size=size, version=version)


def offset(data):
    n = data.get("offset")
    if type(n) is not int or n < 0:
        raise Problem(400, "分块位置无效")
    return n


class Images:
    """Keep only bounded inline chat images. Never fetch remote URLs or open localImage paths."""
    def __init__(self):
        self.lock = threading.Lock()
        self.urls = {}
        self.request = threading.local()
        self.active = (None,None)

    def describe(self, parts):
        files = []
        for p in parts:
            if not isinstance(p, dict) or p.get("type") not in ("image","file") or p.get("ignored"):
                continue
            url = p.get("url")
            if not isinstance(url,str) or not url.startswith("data:image/") or len(url)>12*MB:
                continue
            mime = url[5:32].split(";",1)[0]
            if mime not in TYPES or not url.startswith("data:"+mime+";base64,"):
                continue
            key = hashlib.sha256(url.encode()).hexdigest()
            if key==getattr(self.request,"key",None):
                self.request.url = url
            with self.lock:
                self.urls[key] = url
                while sum(map(len,self.urls.values()))>48*MB or len(self.urls)>400:
                    self.urls.pop(next(iter(self.urls)))
            files.append(dict(image=key,name="图片-"+key[:8]+"."+TYPES[mime]))
            if len(files)==4:
                break
        return files

    def download(self, data, read=None):
        key = data["image"]
        if not isinstance(key,str) or not re.fullmatch("[0-9a-f]{64}",key):
            raise Problem(400,"无效图片")
        with self.lock:
            url = self.active[1] if self.active[0]==key else self.urls.get(key)
        # A long transcript can exceed the cache. Recover the requested picture from
        # that same project's history and pin it while its chunks are being read.
        if not url and read and data.get("id"):
            self.request.key = key
            try:
                read(data["id"])
                url = getattr(self.request,"url",None)
            finally:
                self.request.__dict__.clear()
        if not url:
            raise Problem(404, "图片缓存已过期，请重新打开会话")
        with self.lock:
            self.active = (key,url)
        start = url.index(",")+1
        size = (len(url)-start)//4*3 - (2 if url.endswith("==") else int(url.endswith("=")))
        at = offset(data)
        if at%BLOCK or at>=size or size>IMAGE:
            raise Problem(400,"图片大小或分块无效")
        pos = start + at//3*4
        return dict(bytes=url[pos:pos+BLOCK//3*4],size=size,version=key)


class Uploads:
    """Partial uploads belong to a single pairing and grant and never touch the project."""
    def __init__(self):
        self.pending = {}
        self.lock = threading.Lock()

    def append(self, project, data):
        at = offset(data)
        encoded = data.get("bytes")
        if not isinstance(encoded,str) or len(encoded)>CHUNK*4//3:
            raise Problem(400, "附件分块无效")
        try:
            raw = base64.b64decode(encoded,altchars=b"-_",validate=True)
        except ValueError:
            raise Problem(400, "附件编码无效")
        with self.lock:
            now = time.monotonic()
            self.pending = {k:v for k,v in self.pending.items()
                            if not v["gate"].cancelled and now-v["time"]<600}
            token = data.get("upload")
            if token is None and at==0:
                name, image = data.get("name"), data.get("image") is True
                if not image and not project.gate.writable:
                    raise Problem(403, "请先在电脑端开启项目文件上传" if project.gate.follows_codex
                                  else "请先在电脑端为此项目开启读写")
                if not valid_name(name) or len(name)>120:
                    raise Problem(400, "请更换附件名称，避免隐藏文件、密钥或过长的文件名")
                if len(self.pending)>=32:
                    raise Problem(429, "未完成的附件过多，请稍后重试")
                token = secrets.token_hex(16)
                self.pending[token] = dict(gate=project.gate, grant=project.gate.upload_grant, name=name, image=image,
                                           raw=bytearray(), time=now, done=False)
            item = self.pending.get(token) if isinstance(token,str) else None
            if (not item or item["gate"] is not project.gate or item["done"] or len(item["raw"])!=at
                    or (not item["image"] and item["grant"] is not project.gate.upload_grant)):
                raise Problem(409, "附件已失效或位置不符，请重新发送")
            if at+len(raw) > (IMAGE if item["image"] else UPLOAD):
                del self.pending[token]
                raise Problem(413, "单张图片最多 8 MB，附件合计最多 16 MB")
            if sum(len(v["raw"]) for v in self.pending.values())+len(raw)>UPLOAD*2:
                del self.pending[token]
                raise Problem(413, "暂存空间不足，请稍后再试")
            item["raw"].extend(raw)
            item["time"] = now
            item["done"] = data.get("done") is True
            if item["done"] and item["image"]:
                try:
                    image_type(item["raw"])
                except Problem:
                    del self.pending[token]
                    raise
            return dict(upload=token, offset=len(item["raw"]))

    def take(self, project, ids):
        if (not isinstance(ids,list) or not 1<=len(ids)<=4 or
                not all(isinstance(k,str) for k in ids) or len(set(ids))!=len(ids)):
            raise Problem(400,"每条消息可携带 1 至 4 个附件")
        with self.lock:
            files = [self.pending.get(k) for k in ids]
            if any(not f or f["gate"] is not project.gate or not f["done"]
                   or (not f["image"] and f["grant"] is not project.gate.upload_grant)
                   or time.monotonic()-f["time"]>=600 for f in files):
                raise Problem(409,"附件未完成或已过期，请重新发送")
            for k in ids:
                del self.pending[k]
            if sum(len(f["raw"]) for f in files)>UPLOAD:
                raise Problem(413,"附件合计最多 16 MB")
            return files


def prepare(root, gate, prompt, files):
    """Called after engine/session validation. Use a fresh directory and exclusive creation."""
    pictures = []
    folder = None
    for f in files:
        if f["gate"] is not gate or gate.cancelled:
            raise Problem(403,"项目授权已变更")
        if f["image"]:
            mime = image_type(f["raw"])
            url = "data:"+mime+";base64,"+base64.b64encode(f["raw"]).decode("ascii")
            pictures.append(dict(type="file", mime=mime, filename=f["name"], url=url))
            continue
        if not gate.writable:
            raise Problem(403,"此项目未开启文件上传")
        try:
            if folder is None:
                folder = root/("LightLink-"+secrets.token_hex(8))
                folder.mkdir()
            name = f["name"]
            if (folder/name).exists():
                name = secrets.token_hex(4)+"-"+name
            path = folder/name
            if folder.resolve(strict=True)!=folder or unsafe(folder.lstat()):
                raise Problem(409,"上传位置已变化")
            with path.open("xb") as out:
                verify_handle(out, path)
                out.write(f["raw"])
            prompt += "\n\n附件：\x60"+path.relative_to(root).as_posix()+"\x60"
        except OSError as exc:
            raise Problem(409,"无法写入附件，请检查文件名、项目权限和磁盘空间") from exc
    return prompt, pictures


def unsafe(info):
    return (stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0) &
            (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM)
            or (stat.S_ISREG(info.st_mode) and info.st_nlink!=1))


def verify_handle(stream, path):
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or unsafe(info) or not os.path.samestat(info,path.lstat()):
        raise Problem(403,"不支持链接或特殊文件")
    # On Windows check the actual opened handle as well, before transferring a byte.
    if os.name=="nt":
        import ctypes
        import msvcrt
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetFinalPathNameByHandleW(
            ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno())),buf,len(buf),0)
        actual = buf.value.replace("\\\\?\\UNC\\","\\\\").removeprefix("\\\\?\\")
        if not 0<n<len(buf) or Path(actual)!=path:
            raise Problem(403,"文件位置已更改")
    return info


def checked(root, relative):
    if not isinstance(relative,str) or len(relative)>2048:
        raise Problem(400,"文件路径无效")
    path = root
    for part in relative.split("/") if relative else ():
        if not valid_name(part):
            raise Problem(403,"仅允许访问项目中的普通文件")
        path = path/part
        if unsafe(path.lstat()):
            raise Problem(403,"无法访问链接、隐藏文件或系统文件")
    if path.resolve(strict=True)!=path:
        raise Problem(403,"文件路径已更改")
    return path


def project_files(root, data, listing):
    try:
        path = checked(root, data.get("path",""))
        if listing:
            rows = []
            with os.scandir(path) as entries:
                for e in entries:
                    if not valid_name(e.name):
                        continue
                    try:
                        # Windows DirEntry.stat() omits the hard-link count.
                        info = os.lstat(e.path)
                    except OSError:
                        continue
                    if unsafe(info) or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
                        continue
                    rows.append(dict(name=e.name,folder=stat.S_ISDIR(info.st_mode),size=info.st_size))
            rows.sort(key=lambda r:(not r["folder"],r["name"].casefold()))
            start = offset(data)
            return dict(files=rows[start:start+100],more=len(rows)>start+100)
        at = offset(data)
        with path.open("rb") as src:
            info = verify_handle(src,path)
            if info.st_size>DOWNLOAD:
                raise Problem(413,"下载文件最大 128 MB")
            version = f"{info.st_ino}-{info.st_mtime_ns}-{info.st_size}"
            if at>info.st_size or (at and data.get("version")!=version):
                raise Problem(409,"文件已变化，请重新下载")
            src.seek(at)
            raw = src.read(BLOCK)
            if os.fstat(src.fileno()).st_mtime_ns!=info.st_mtime_ns or len(raw)!=min(BLOCK,info.st_size-at):
                raise Problem(409,"文件已变化，请重新下载")
            return block(raw,info.st_size,version)
    except (OSError,ValueError,RuntimeError) as exc:
        raise Problem(404,"文件不可用或已移除") from exc


LINK = re.compile(r"\]\(([^()\r\n]{1,2048})\)|\x60(LightLink-[a-f0-9]{16}/[^\x60\r\n]+)\x60")


def linked_files(root, text):
    """Purely lexical. No IO on model-generated paths and no network URL resolution."""
    seen = set()
    for match in LINK.finditer(text):
        value = unquote(match[1].strip("<>")) if match[1] else match[2]
        value = value.replace("\\","/").removeprefix("./")
        if value.startswith("/") and len(value)>3 and value[2]==":":
            value = value[1:]
        path = Path(value)
        if path.is_absolute() and path.is_relative_to(root):
            path = path.relative_to(root)
        if path.parts and all(valid_name(p) for p in path.parts) and path not in seen:
            seen.add(path)
            yield dict(name=path.name,path=path.as_posix())
            if len(seen)>=8:
                break
