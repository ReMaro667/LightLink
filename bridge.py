"""One paired phone, multiple explicitly shared projects. Optional outbound relay."""
import datetime as dt
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import queue
import secrets
import socket
import sqlite3
import ssl
import subprocess
import tempfile
import threading
import time
import uuid
from contextlib import ExitStack, contextmanager, closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from reportlab.graphics.barcode.qr import QrCodeWidget
from sync_probe import Server
from link_error import Problem
from approvals import Gate, codex_decision
from activity import TurnActivity
from attachments import Images, Uploads, linked_files, prepare, project_files
from phone_questions import Question, replies

log = logging.getLogger("lightlink")


class Reader:
    """One lazy, serial stdio connection for read-only calls across all projects."""
    def __init__(self):
        self.lock = threading.Lock()
        self.stack = ExitStack()
        self.server = None
        self.closed = False

    def close(self):
        with self.lock:
            self.closed = True
            self.stack.close()

    def query(self, method, **params):
        with self.lock:
            if self.closed:
                raise RuntimeError("读取服务已关闭")
            if self.server is None or self.server.p.poll() is not None:
                self.stack.close()
                with ExitStack() as stack:
                    self.server = Server(stack)
                    self.stack = stack.pop_all()
            try:
                return self.server.call(method, **params)
            except (OSError, queue.Empty):
                self.server = None
                self.stack.close()
                raise


def public_message(role, text, turn_id, phase=None):
    row = {"role": role, "text": text}
    if isinstance(turn_id, str) and turn_id:
        row["turnId"] = turn_id
    if role == "codex" and phase in ("commentary", "partial_answer", "final_answer"):
        row["phase"] = phase
    return row


def public_history(thread, card=None, images=None):
    """Only send chat text, grouping metadata and counts, never raw App Server events."""
    rows = []
    for turn in reversed(thread["turns"]):
        last = len(rows)
        activity = TurnActivity()
        for item in reversed(turn["items"]):
            kind = item["type"]
            if kind not in ("userMessage", "agentMessage"):
                activity.record(item)
                continue
            if len(rows) == 100:
                continue
            if card and turn.get("id")==card.turn and item.get("id")==card.item and kind=="agentMessage":
                continue
            text = item.get("text") or "".join(c.get("text", "") for c in item.get("content", [])
                                                if isinstance(c, dict))
            answers = replies(item)
            if answers:
                text = "\n".join(f"{title}\n{answer}" for title,answer in answers)
            photos = images.describe(item.get("content", [])) if images and kind=="userMessage" else []
            if not text.strip() and not photos:
                continue
            role = "me" if kind == "userMessage" else "codex"
            row = public_message(role, text or "图片", turn.get("id"), item.get("phase"))
            if photos:
                row["attachments"] = photos
            rows.append(row)
        if len(rows) > last:
            activity.attach(rows, last)
        if len(rows) == 100:
            break
    return rows[::-1]


class TurnPreview:
    """Ephemeral text for a phone-initiated turn. The final transcript stays authoritative."""
    def __init__(self, tid, turn_id, history, prompt):
        self.tid, self.turn_id = tid, turn_id
        answers = replies(dict(type="userMessage",content=[dict(text=prompt)]))
        if answers:
            prompt = "\n".join(f"{title}\n{answer}" for title,answer in answers)
        self.base = history[-99:] + [public_message("me", prompt, turn_id)]
        self.parts = {}
        self.phases = {}
        self.responses = set()
        self.activity = TurnActivity()

    def receive(self, event):
        params = event.get("params") or {}
        if params.get("threadId") != self.tid or params.get("turnId") != self.turn_id:
            return
        method = event.get("method")
        if method == "item/agentMessage/delta":
            key, delta = params.get("itemId"), params.get("delta")
            if isinstance(key,str) and isinstance(delta,str):
                self.parts.setdefault(key,[]).append(delta)
        elif method == "item/started":
            item = params.get("item") or {}
            if item.get("type") == "agentMessage" and isinstance(item.get("id"), str):
                self.phases[item["id"]] = item.get("phase")
        elif method == "item/completed":
            item = params.get("item") or {}
            self.activity.record(item)
            answered = replies(item)
            if answered and isinstance(item.get("id"),str):
                self.parts[item["id"]] = ["\n".join(f"{title}\n{answer}" for title,answer in answered)]
                self.responses.add(item["id"])
            if (item.get("type") == "agentMessage" and isinstance(item.get("id"),str)
                    and isinstance(item.get("text"),str)):
                self.parts[item["id"]] = [item["text"]]
                if item.get("phase"):
                    self.phases[item["id"]] = item["phase"]

    def items(self, card=None):
        rows = [public_message("me" if key in self.responses else "codex", "".join(parts), self.turn_id, self.phases.get(key))
                for key, parts in self.parts.items() if not card or key!=card.item]
        visible = (self.base + [row for row in rows if row["text"].strip()])[-100:]
        self.activity.attach(visible, -1)
        return visible


class Bridge:
    def __init__(self, root, reader=None):
        self.root = Path(root).resolve()
        self.lock = threading.RLock()
        self.busy = None
        self.preview = None
        self.gate = Gate(follows_codex=True)
        self.questions = {}
        self.writer = None
        self.closing = threading.Event()
        self.released = threading.Event()
        self.released.set()
        self._write_server = None
        self.errors = {}
        self.owns_reader = reader is None
        self.reader = reader or Reader()
        self.images = Images()

    def request_close(self):
        # start() may be waiting for an RPC while holding self.lock.
        self.closing.set()
        self.gate.cancel()

    def close(self):
        self.request_close()
        if not self.released.wait(5):
            # Only the dedicated child for this turn, never the desktop client.
            server = self._write_server
            if server is not None:
                log.warning("Codex 未及时响应退出，正在关闭轻连的写入进程")
                server.terminate()
            if not self.released.wait(2):
                log.warning("轻连退出时未收到写入线程结束通知")
        if self.owns_reader:
            self.reader.close()

    def query(self, method, **params):
        return self.reader.query(method, **params)

    def history(self, tid):
        try:
            if str(uuid.UUID(tid)) != tid:
                raise ValueError()
        except (ValueError, AttributeError, TypeError):
            raise Problem(400, "无效会话")
        t = self.query("thread/read", threadId=tid, includeTurns=True)["thread"]
        if not t.get("cwd") or Path(t["cwd"]).resolve() != self.root:
            raise Problem(403, "会话不属于当前项目")
        return t

    def list_threads(self):
        rows = self.query("thread/list", cwd=str(self.root), limit=50)["data"]
        return {"project": self.root.name, "threads": [
            {"id": t["id"], "title": (t.get("name") or t.get("preview") or "新对话")[:100],
             "preview": (t.get("preview") or "")[:140],
             "updated": t["updatedAt"], "busy": self.busy == t["id"]}
            for t in rows if t.get("cwd") and Path(t["cwd"]).resolve() == self.root
        ]}

    def read(self, tid):
        if not isinstance(tid,str):
            raise Problem(400, "无效会话")
        with self.lock:
            pending = self.busy == tid
            control = self.gate.control(tid) if pending else {}
            error = self.errors.get(tid, "")
            card = next((q for q in self.questions.values() if q.tid==tid and q.valid() and not q.sent),None)
            if control.get("stopping"):
                card = None
            items = self.preview.items(card) if pending and self.preview else None
        result = {"busy": pending, "error": error, **control}
        if items is None:
            thread = self.history(tid)
            if card and (not thread["turns"] or thread["turns"][-1]["id"]!=card.turn):
                card = None
            items = public_history(thread,card,self.images)
        if card:
            result["question"] = card.public()
        return dict(result,messages=items)

    def answer(self,data):
        with self.lock:
            key = data.get("questionId")
            card = self.questions.get(key) if isinstance(key,str) else None
            if (not card or card.tid!=data.get("id") or card.sent or not card.valid()
                    or card.gate is not self.gate or self.gate.stopping):
                raise Problem(409,"提问已失效或已回答，请刷新会话")
            if card.gate.view(card.tid):
                raise Problem(409,"请先处理当前会话的操作审批，再回答问题")
            values = card.decode(data.get("answers"))
            if self.busy!=card.tid or not self.writer:
                if self.busy or card.rpc is not None:
                    raise Problem(409,"会话状态正在变化，请稍后重试")
                if all(v is None for v in values):
                    self.questions.pop(key)
                    return {"ok":True}
                # An async tool does not keep the turn open. Only an explicit phone
                # answer may start a continuation, and only in the same unchanged thread.
                self.start(card.tid,card.message(values),followup=card)
                return {"ok":True}
            card.sent = True
            try:
                card.send(self.writer,values)
            except (OSError,ValueError):
                card.resolve(False)
            if card.done.is_set():
                self.questions.pop(key,None)
        if not card.done.wait(12) or not card.accepted:
            raise Problem(409,"未确认回答送达，请核对会话。不会自动重发")
        return {"ok":True}

    def start(self, tid, prompt, *, followup=None, files=()):
        if self.closing.is_set():
            raise Problem(409, "轻连正在退出")
        if not isinstance(prompt, str) or not prompt.strip() or (followup is None and len(prompt)>8000):
            raise Problem(400, "请输入 1 到 8000 字")
        gate = self.gate
        thread = self.history(tid) if tid is not None else None
        if followup and (not thread["turns"] or thread["turns"][-1]["id"]!=followup.turn
                         or followup.gate is not gate or not followup.valid()):
            raise Problem(409,"原提问已失效，请刷新会话")
        history = public_history(thread,images=self.images) if thread else []
        with self.lock:
            if self.busy:
                raise Problem(409, "上一条请求仍在执行，请稍后再试")
            stack = ExitStack()
            self.released.clear()
            try:
                if self.closing.is_set():
                    raise Problem(409, "轻连正在退出")
                writer = Server(stack, startup_options=("-c", "thread_unload_delay_secs=0"))
                self._write_server = writer
                if self.closing.is_set():
                    raise Problem(409, "轻连正在退出")
                # Let App Server resolve the computer's Codex settings for this cwd.
                opts = dict(cwd=str(self.root))
                if tid:
                    try:
                        session = writer.call("thread/resume", threadId=tid, **opts)
                    except RuntimeError as exc:
                        if "active writer" in str(exc):
                            raise Problem(409, "会话仍被桌面或其他客户端占用。请先释放会话，再重试。")
                        raise
                else:
                    session = writer.call("thread/start", **opts)
                    tid = session["thread"]["id"]
                if not session.get("cwd") or Path(session["cwd"]).resolve()!=self.root:
                    raise Problem(409,"Codex 会话目录与共享项目不一致，本次未发送")
                if gate.cancelled or self.closing.is_set():
                    raise Problem(409,"项目授权已失效")
                prompt, pictures = prepare(self.root,gate,prompt,files)
                inputs = [dict(type="text", text=prompt)] + [dict(type="image",url=p["url"]) for p in pictures]
                if gate.cancelled or self.closing.is_set():
                    raise Problem(409,"项目授权已失效")
                turn = writer.call("turn/start", threadId=tid, input=inputs)["turn"]
                self.errors.pop(tid, None)
                self.busy = tid
                self.writer = writer
                gate.begin_turn(tid)
                self.questions = {k:q for k,q in self.questions.items() if q.tid!=tid and q.valid()}
                self.preview = TurnPreview(tid, turn["id"], history, prompt)
                if pictures:
                    self.preview.base[-1]["attachments"] = self.images.describe(pictures)
                changes = {}
                def handle(event):
                    if event["method"]=="item/tool/requestUserInput":
                        p = event.get("params") or {}
                        if p.get("threadId")==tid and p.get("turnId")==turn["id"] and not gate.cancelled and not gate.stopping:
                            try:
                                q = Question(tid,turn["id"],gate,p.get("itemId"),p.get("questions"),event["id"])
                            except ValueError:
                                return {"answers":{}}
                            with self.lock:
                                self.questions[q.key]=q
                            return Server.DEFER
                        return {"answers":{}}
                    return codex_decision(gate,self.root,tid,turn["id"],event,changes)
                writer.on_request = handle
                log.info("已发送消息，等待 Codex 回复")
                threading.Thread(target=self.finish, args=(stack, writer, tid, turn["id"], changes, gate),
                                 daemon=True).start()
                return {"id": tid}
            except Exception:
                self.release_writer(stack, gate)
                raise

    def release_writer(self, stack, gate):
        # Keep the project busy until the owner of the session lock has exited.
        try:
            stack.close()
        finally:
            with self.lock:
                gate.end_turn()
                self._write_server = self.writer = None
                self.busy = self.preview = None
                self.released.set()

    def finish(self, stack, writer, tid, turn_id, changes, gate):
        error = ""
        try:
            deadline = time.monotonic()+1800
            interrupting = False
            while True:
                if (self.closing.is_set() or gate.stopping) and not interrupting:
                    # Keep one reader for both the reply and turn/completed.
                    interrupting = True
                    writer.send(dict(id="shutdown", method="turn/interrupt",
                                     params=dict(threadId=tid, turnId=turn_id)))
                    deadline = time.monotonic()+3
                if time.monotonic() >= deadline:
                    raise queue.Empty
                try:
                    event = writer.recv(min(deadline,time.monotonic()+1))
                except queue.Empty:
                    if time.monotonic()>=deadline:
                        raise
                    with self.lock:
                        for key,q in list(self.questions.items()):
                            if not q.valid():
                                self.questions.pop(key)
                                if q.rpc is not None and q.turn==turn_id:
                                    writer.send(dict(id=q.rpc,result={"answers":{}}))
                                q.resolve(False)
                    continue
                params = event.get("params") or {}
                turn = params.get("turn") or {}
                with self.lock:
                    if "method" not in event and event.get("id") in self.questions:
                        q = self.questions.pop(event["id"])
                        q.resolve("error" not in event)
                    if event.get("method")=="serverRequest/resolved" and params.get("threadId")==tid:
                        for key,q in list(self.questions.items()):
                            if q.rpc is not None and q.rpc==params.get("requestId"):
                                self.questions.pop(key)
                                q.resolve(False)
                if params.get("threadId")==tid and params.get("turnId")==turn_id:
                    item = params.get("item") or {}
                    if event.get("method")=="item/started" and item.get("type")=="fileChange":
                        changes[item["id"]] = item.get("changes",[])
                    if event.get("method")=="item/fileChange/patchUpdated":
                        changes[params["itemId"]] = params.get("changes",[])
                if (event.get("method") == "turn/completed" and turn.get("id") == turn_id
                        and params.get("threadId",tid) == tid):
                    if gate.stopping and turn.get("status") == "interrupted":
                        error = "已停止本轮回复"
                    elif turn.get("status") != "completed":
                        error = "本轮未完成，请在电脑上查看详情"
                    break
                if event.get("method") in ("item/started","item/agentMessage/delta","item/completed"):
                    with self.lock:
                        if (event["method"]=="item/completed" and params.get("threadId")==tid
                                and params.get("turnId")==turn_id and item.get("type")=="agentMessage"
                                and item.get("delivery")=="async" and item.get("questions") and not gate.cancelled):
                            try:
                                q = Question(tid,turn_id,gate,item.get("id"),item["questions"])
                                self.questions[q.key] = q
                            except ValueError:
                                pass
                        self.preview.receive(event)
            with self.lock:
                self.writer = None
            writer.call("thread/unsubscribe", threadId=tid)
        except (queue.Empty, RuntimeError, OSError, ValueError):
            error = "等待结果超时或后台断开，请检查会话记录"
        finally:
            with self.lock:
                self.writer = None
                for key,q in list(self.questions.items()):
                    if q.turn==turn_id and (gate.stopping or error or q.rpc is not None or q.sent or not q.valid()):
                        self.questions.pop(key)
                        q.resolve(False)
                if error:
                    self.errors[tid] = error
            self.release_writer(stack, gate)
            if self.closing.is_set():
                log.info("轻连已关闭本轮 Codex 写入进程")
            elif error:
                log.warning(error)
            else:
                log.info("Codex 已完成回复，已释放会话")


def tls_context(ip, saved=None):
    if saved:
        key = serialization.load_pem_private_key(saved["key"].encode(), password=None)
        cert = x509.load_pem_x509_certificate(saved["cert"].encode())
    else:
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Local Codex")])
        now = dt.datetime.now(dt.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .serial_number(x509.random_serial_number()).public_key(key.public_key())
                .not_valid_before(now-dt.timedelta(minutes=5)).not_valid_after(now+dt.timedelta(days=5*365))
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip)]), critical=False)
                .sign(key, hashes.SHA256()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    pem = cert.public_bytes(serialization.Encoding.PEM)
    def private(encryption):
        return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, encryption)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d)/"local.pem"
        password = secrets.token_bytes(32).hex().encode()
        path.write_bytes(private(serialization.BestAvailableEncryption(password))+pem)
        ctx.load_cert_chain(path, password=password)
    return ctx, cert, {"key":private(serialization.NoEncryption()).decode(), "cert":pem.decode()}


def codex_name(root):
    """Use a desktop project label if available. Never open a writable settings DB."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex")
    db = home/".codex-global-state.sqlite"
    sources = []
    if db.is_file():
        try:
            with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro", uri=True, timeout=0.2)) as conn:
                sources = [json.loads(row[0]) for row in conn.execute(
                    "SELECT value FROM settings WHERE key=?", ("local-projects",))]
        except (sqlite3.Error, ValueError, TypeError, OSError):
            pass
    if not sources:
        try:
            sources.append(json.loads((home/".codex-global-state.json").read_text("utf-8")).get("local-projects"))
        except (OSError, ValueError, AttributeError):
            pass
    for entry in sources:
        if not isinstance(entry, dict):
            continue
        for record in entry.values():
            if not isinstance(record, dict):
                continue
            name, paths = record.get("name"), record.get("rootPaths")
            if isinstance(name, str) and name.strip() and isinstance(paths, list):
                if any(isinstance(p, str) and Path(p) == root for p in paths):
                    return name.strip()
    return root.name or root.drive


class Projects:
    def __init__(self):
        self.lock = threading.Lock()
        self.items = {}
        self.seed = secrets.token_bytes(32)
        self.names = {}
        self.active = {}
        self.hidden = set()
        self.reader = Reader()
        self.opencode = None

    def add(self, path, bridge=None, *, visible=True, engine="codex", writable=False):
        if engine not in ("codex", "opencode"):
            raise Problem(400, "不支持的编程工具")
        root = Path(path).resolve(strict=True)
        if not root.is_dir():
            raise Problem(400, "项目文件夹不存在")
        label = codex_name(root) if engine == "codex" else (root.name or root.drive) + " · OpenCode"
        with self.lock:
            for key, existing in self.items.items():
                if existing.root == root and getattr(existing, "engine", "codex") == engine:
                    return key
            identity = os.fsencode(os.path.normcase(root))
            if engine == "opencode":
                from opencode_bridge import OpenCode, LocalServer
                identity = b"opencode\0" + identity
                if self.opencode is None:
                    self.opencode = LocalServer()
                bridge = OpenCode(root, self.opencode)
            key = hmac.digest(self.seed, identity, "sha256").hex()[:20]
            self.items[key] = bridge or Bridge(root, self.reader)
            self.items[key].gate = Gate(writable, follows_codex=engine=="codex")
            self.items[key].downloads = False
            self.names[key] = label
            self.active[key] = 0
            if not visible:
                self.hidden.add(key)
            return key

    def describe(self, *, local=False):
        with self.lock:
            return [{"id": k, "name": self.names[k], "engine": getattr(b, "engine", "codex"),
                     "followsCodex":b.gate.follows_codex, "uploads":b.gate.writable,
                     "writable":b.gate.writable, "downloads":b.downloads, "approvalThread":b.gate.view(),
                     **({"path":str(b.root), "visible":k not in self.hidden} if local else {}),
                     "busy": bool(b.busy) or (isinstance(b, Bridge) and not b.released.is_set())}
                    for k, b in self.items.items() if local or k not in self.hidden]

    def set_downloads(self, key, enabled):
        with self.lock:
            if key not in self.items or key in self.hidden:
                raise Problem(403,"请先共享此项目")
            self.items[key].downloads = enabled

    def set_writable(self, key, enabled):
        with self.lock:
            project = self.items.get(key)
            if not project:
                raise Problem(404, "项目已移除")
            if enabled and key in self.hidden:
                raise Problem(409,"请先在手机端显示此项目")
            if project.gate.follows_codex:
                # Rotate only the upload grant. Chat questions and approvals
                # belong to the pairing and must survive this switch.
                if self.active[key]:
                    raise Problem(409, "请等待当前请求结束后再切换上传权限")
                if enabled != project.gate.writable:
                    project.gate.upload_grant = object() if enabled else None
                return
            if project.busy or self.active[key]:
                raise Problem(409, "请等待项目当前请求结束后再切换权限")
            project.gate = project.gate.replace(enabled)

    def revoke(self):
        with self.lock:
            for project in self.items.values():
                project.downloads = False
                project.gate = project.gate.replace()

    def set_visible(self, key, visible):
        with self.lock:
            if key not in self.items:
                raise Problem(404, "项目已移除")
            if visible:
                self.hidden.discard(key)
            else:
                self.hidden.add(key)
                self.items[key].downloads = False
                self.items[key].gate = self.items[key].gate.replace()

    def remove(self, key):
        with self.lock:
            if key not in self.items:
                raise Problem(404, "项目已移除")
            if self.items[key].busy or self.active[key]:
                raise Problem(409, "该项目正在处理请求，请稍后再移除")
            bridge = self.items.pop(key)
            del self.names[key]
            del self.active[key]
            self.hidden.discard(key)
        bridge.close()

    @contextmanager
    def access(self, key):
        with self.lock:
            if not isinstance(key, str) or key not in self.items or key in self.hidden:
                raise Problem(403, "请先选择已共享的项目")
            bridge = self.items[key]
            self.active[key] += 1
        try:
            if not bridge.root.is_dir() or bridge.root.resolve() != bridge.root:
                raise Problem(409, "项目目录已更改，请在电脑端重新选择")
            yield bridge
        finally:
            with self.lock:
                self.active[key] -= 1

    def close(self):
        with self.lock:
            projects = list(self.items.values())
        for bridge in projects:
            if isinstance(bridge, Bridge):
                bridge.request_close()
        for bridge in projects:
            bridge.close()
        if self.opencode:
            self.opencode.close()
        self.reader.close()

    def inbox(self, keys):
        if not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys):
            raise Problem(400, "请选择需要同步的项目")
        keys = list(dict.fromkeys(keys))
        rows = []
        failed = 0
        for key in keys:
            try:
                with self.access(key) as project:
                    entries = project.list_threads()["threads"]
                rows.extend(dict(row, projectId=key) for row in entries)
            except Problem:
                if len(keys) == 1:
                    raise
                failed += 1
            except (OSError, RuntimeError, queue.Empty, KeyError, ValueError, TypeError):
                failed += 1
        # A project may have been switched off while a slower one was loading.
        with self.lock:
            rows = [r for r in rows if r["projectId"] in self.items and r["projectId"] not in self.hidden]
        rows.sort(key=lambda row: row["updated"], reverse=True)
        return {"threads": rows, "failed": failed}


def snapshot(result, known):
    """A version identifies the full payload including reply status and transient errors."""
    raw = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
    version = hashlib.sha256(raw).hexdigest()
    if known == version:
        return {"unchanged": True, "version": version}
    return dict(result, version=version)


def chat_snapshot(result, data):
    if "version" not in data:
        return result
    response = snapshot(result, data["version"])
    rows = response.get("messages")
    if "prefix" in data and rows and len(rows)>1:
        # Reuse all but the last message only when their exact contents still match.
        raw = json.dumps(rows[:-1],ensure_ascii=False,separators=(",",":")).encode()
        prefix = hashlib.sha256(raw).hexdigest()
        response["prefix"] = prefix
        if data["prefix"] == prefix:
            response["lastMessage"] = response.pop("messages")[-1]
    return response


class Receipts:
    """Bounded, per-pairing send outcomes. Never keep prompt text here."""
    def __init__(self):
        self.lock = threading.Lock()
        self.entries = {}
        self.uploads = Uploads()

    @staticmethod
    def validate(request_id):
        try:
            valid = isinstance(request_id, str) and str(uuid.UUID(request_id)) == request_id
        except ValueError:
            valid = False
        if not valid:
            raise Problem(400, "无效的消息编号")

    def lookup(self, key, request_id):
        self.validate(request_id)
        with self.lock:
            saved = self.entries.get(request_id)
            if not saved or saved[0] != key:
                return {"state": "unknown"}
            return dict(saved[2])

    def send(self, key, project, data):
        request_id = data["requestId"]
        self.validate(request_id)
        tid, text = data.get("id"), data.get("text")
        signature = hashlib.sha256(json.dumps([tid, text, data.get("uploads")], ensure_ascii=False).encode()).digest()
        with self.lock:
            saved = self.entries.get(request_id)
            if saved:
                if saved[:2] != (key, signature):
                    raise Problem(409, "消息编号与原请求不匹配")
                if saved[2]["state"] == "sent":
                    return {"id": saved[2]["id"]}
                raise Problem(409, "此消息已提交，请先检查发送结果")
            if len(self.entries) >= 128:
                oldest = next((k for k,v in self.entries.items() if v[2]["state"] != "pending"), None)
                if oldest is None:
                    raise Problem(409, "正在处理其他请求，请稍候")
                del self.entries[oldest]
            self.entries[request_id] = (key, signature, {"state":"pending"})
        # Other API calls (including heartbeat) must not wait for Codex to start.
        receipt = {"state":"unknown"}
        try:
            if "uploads" in data:
                files = self.uploads.take(project,data["uploads"])
                if isinstance(text,str) and not text.strip():
                    text = "请查看附件"
                result = project.start(tid,text,files=files)
            else:
                result = project.start(tid, text)
            receipt = {"state":"sent", "id":result["id"]}
            return result
        except Problem:
            receipt = {"state":"rejected"}
            raise
        finally:
            with self.lock:
                self.entries[request_id] = (key, signature, receipt)


class SecureHost(ThreadingHTTPServer):
    def __init__(self, ip, port, bridge, *, store=None, defer_listen=False):
        self.store = store
        self.relay = None
        self.record = None
        try:
            saved = store.load() if store else None
            if saved and x509.load_pem_x509_certificate(saved["cert"].encode()).not_valid_after_utc <= dt.datetime.now(dt.timezone.utc):
                log.warning("设备证书已到期，请重新扫码")
                saved = None
        except (ValueError, KeyError, OSError):
            log.warning("当前用户无法读取配对记录，请确认 Windows 账号和 data 目录，或重新扫码")
            saved = None
        self.context, self.cert, self.identity = tls_context(ip, saved)
        self.projects = bridge if isinstance(bridge, Projects) else Projects()
        if saved:
            self.projects.seed = bytes.fromhex(saved["seed"])
        if isinstance(bridge, Bridge):
            self.projects.add(bridge.root, bridge)
        self.guard = threading.Lock()
        self.device = socket.gethostname()
        super().__init__((str(ip), saved["port"] if saved else port), Api, bind_and_activate=False)
        try:
            self.server_bind()
            if not defer_listen:
                self.server_activate()
        except Exception:
            self.server_close()
            raise
        self._reset()
        if saved:
            self.record = saved
            self.token = saved["token"]
            self.default = saved.get("default")
            if saved.get("address") != str(ip):
                log.warning("电脑地址已变化，未启用远程连接的手机需要解除配对后重新扫码")
            log.info("已恢复配对，等待手机连接")

    def server_bind(self):
        if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def rebind(self, ip):
        """Replace a stopped listener without closing projects, the relay or in-flight requests."""
        if not any(ip in subnet for subnet in PRIVATE):
            raise ValueError("需要局域网 IPv4 地址")
        with self.guard:
            sock = socket.socket(self.address_family, self.socket_type)
            try:
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                # Paired clients learn IP changes via the relay, but retain the original port.
                sock.bind((str(ip), self.server_port if self.token else 0))
                if not self.token:
                    context, cert, identity = tls_context(ip)
            except Exception:
                sock.close()
                raise
            self.socket.close()
            self.socket = sock
            self.server_address = sock.getsockname()
            self.server_name, self.server_port = self.server_address
            if not self.token:
                self.context, self.cert, self.identity = context, cert, identity
                self._reset()

    def _reset(self):
        self.code = secrets.token_urlsafe(24)
        self.expiry = time.monotonic()+300
        self.token = None
        self.record = None
        self.receipts = Receipts()
        self.last_seen = None
        self.background = self.offline = self.via_remote = False
        self.presence_seq = 0
        self.old_phone_warned = False
        self.default = None
        self.payload = "|".join(["LC1", self.server_address[0], str(self.server_port),
                        self.cert.fingerprint(hashes.SHA256()).hex(), self.code])
        self.qr = pairing_matrix(self.payload)

    def renew(self):
        with self.guard:
            if self.store and self.record:
                self.store.clear()
            self.stop_relay()
            self.projects.revoke()
            self._reset()

    def configure(self, config):
        with self.guard:
            if not self.record and config is None:
                self.stop_relay()
                return
            if not self.record or not self.store:
                raise Problem(409, "请先生成手机配对密钥")
            updated = dict(self.record, remote=config)
            self.store.save(updated)
            self.record = updated
            self.stop_relay()
            self.start_relay()

    def invite(self, setup):
        from relay_client import Invitation, Relay, configuration
        with self.guard:
            if not self.store:
                raise Problem(409,"当前服务无法保存配对")
            current = self.relay
            if not self.token:
                config = configuration(**setup)
                invitation = Invitation(config["phone"])
                self.stop_relay()
                self.relay = Relay(self,config)
                self.relay.invitation = invitation
                self.relay.start()
            else:
                if (not current or current.phone["origin"]!=setup["origin"] or current.secret!=setup["secret"]):
                    config = configuration(**setup)
                    updated = dict(self.record,remote=config)
                    self.store.save(updated)
                    self.record = updated
                    self.stop_relay()
                    self.start_relay()
                invitation = Invitation(self.relay.phone,self.token,self.cert.fingerprint(hashes.SHA256()).hex())
                self.relay.invitation = invitation
            timer = threading.Timer(300,self.cancel_invite,args=(invitation,))
            timer.daemon = True
            timer.start()
            return invitation

    def cancel_invite(self, invitation):
        with self.guard:
            if self.relay and self.relay.invitation is invitation:
                self.relay.invitation = None
                if not self.token:
                    self.stop_relay()

    def claim(self, relay, invitation):
        # Called only after authenticating a bootstrap frame, never by the LAN API.
        with self.guard:
            if (not relay or relay is not self.relay or relay.invitation is not invitation
                    or time.monotonic()>=invitation.expires or invitation.sync!=bool(self.token)):
                raise Problem(401,"配对密钥已失效，请在电脑端重新生成")
            result = dict(address=self.server_address[0],port=self.server_port,
                          pin=self.cert.fingerprint(hashes.SHA256()).hex(),remote=relay.phone)
            if not self.token:
                self._pair(dict(secret=relay.secret,phone=relay.phone))
                result["token"] = self.token
            relay.invitation = None
            self.via_remote = True
            self.background = self.offline = False
            self.presence_seq = 0
            self.last_seen = time.monotonic()
            log.info("手机已通过密钥连接远程中转")
            return result

    def _pair(self, remote=None):
        token = secrets.token_urlsafe(32)
        rows = self.projects.describe()
        default = rows[0]["id"] if len(rows)==1 else None
        if self.store:
            record = dict(self.identity,port=self.server_port,address=self.server_address[0],
                          token=token,default=default,seed=self.projects.seed.hex())
            if remote:
                record["remote"] = remote
            try:
                self.store.save(record)
            except OSError as exc:
                raise Problem(503, "配对未保存，请检查电脑端 data 目录写入权限") from exc
            self.record = record
        self.default,self.token = default,token
        self.last_seen = time.monotonic()

    def start_relay(self):
        if self.record and self.record.get("remote") and not self.relay:
            from relay_client import Relay
            self.relay = Relay(self, self.record["remote"])
            self.relay.start()

    def stop_relay(self):
        old, self.relay = self.relay, None
        if old:
            old.stop()

    def server_close(self):
        self.projects.revoke()
        self.stop_relay()
        super().server_close()

    def dashboard_state(self):
        with self.guard:
            now = time.monotonic()
            paired = self.token is not None
            age = None if self.last_seen is None else int(now-self.last_seen)
            remaining = max(0, int(self.expiry-now))
            presence = ("waiting" if not paired else "idle" if age is None
                        else "offline" if self.offline or age >= (60 if self.background else 14)
                        else "background" if self.background else "online")
            return {"device": self.device, "projects": self.projects.describe(local=True),
                    "remote": self.via_remote, "paired": paired, "age": age, "remaining": remaining, "presence":presence,
                    "qr": self.qr if remaining and not paired else None}

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(12)
        return self.context.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), addr

    def handle_error(self, request, client_address):
        log.warning("请求中断，等待手机重新连接")

    def validate_read(self, pairing, key=None):
        # Authorization can change during a slow Codex request.
        with self.guard:
            if pairing is not self.receipts:
                raise Problem(401, "请重新配对")
            if key is not None:
                with self.projects.lock:
                    if key in self.projects.hidden or key not in self.projects.items:
                        raise Problem(403, "该项目已停止共享")

    def dispatch(self, route, auth, data, *, relay=None):
        with self.guard:
            if relay is not None and (relay is not self.relay or route == "/pair"):
                raise Problem(401, "远程连接已关闭")
            if route == "/pair":
                if (self.token or time.monotonic() > self.expiry
                        or not hmac.compare_digest(auth, "Bearer "+self.code)):
                    raise Problem(401, "二维码已过期或已使用，请在电脑端刷新配对码")
                self._pair()
                self.stop_relay()
                return {"token": self.token}
            if not self.token or not hmac.compare_digest(auth, "Bearer "+self.token):
                raise Problem(401, "请重新配对")
            now = time.monotonic()
            if route == "/status":
                # Exit may overtake a heartbeat, or arrive after the app reopens.
                # Accept legacy clients and allow a clock correction after silence.
                seq = data.get("presenceSeq")
                if (type(seq) is not int or seq > self.presence_seq
                        or self.last_seen is None or now-self.last_seen >= 60):
                    self.presence_seq = seq if type(seq) is int else 0
                    self.last_seen = now
                    self.offline = data.get("offline") is True
                    self.background = not self.offline and data.get("background") is True
                    self.via_remote = relay is not None
                if data.get("offline") is True:
                    return {"ok": True}
                settings = self.relay.phone if self.relay else None
                if settings and "pin" in settings and data.get("directRelay") is not True:
                    settings = None
                    if not self.old_phone_warned:
                        log.warning("请更新 Android 轻连到 0.7 以上，当前手机仅能通过局域网访问")
                        self.old_phone_warned = True
            elif not self.offline:
                self.last_seen = now
            key = data.get("projectId", self.default)
            receipts = self.receipts
            if route in ("/approval", "/stop"):
                with self.projects.lock:
                    project = self.projects.items.get(key) if isinstance(key,str) else None
                    if not project or key in self.projects.hidden:
                        raise Problem(403, "该项目已停止共享")
                    if route == "/stop":
                        return project.gate.stop(data.get("id"),data.get("stopId"))
                    if not project.gate.can_review:
                        raise Problem(403, "此项目未开放审批")
                    if not project.root.is_dir() or project.root.resolve()!=project.root:
                        raise Problem(409, "项目位置已更改")
                    return project.gate.decide(data.get("id"),data.get("approvalId"),data.get("decision"))
        if route == "/status":
            projects = self.projects.describe()
            result = {"device": self.device, "projects": projects, "syncVersion": 1, "fileVersion":1}
            if relay is None:
                result["remote"] = settings
            else:
                result["lan"] = self.server_address[0]
            if "requestId" in data and any(row["id"] == key for row in projects):
                result["receipt"] = receipts.lookup(key, data["requestId"])
            return result
        if route == "/inbox":
            result = self.projects.inbox(data.get("projectIds"))
            self.validate_read(receipts)
            return snapshot(result, data.get("version"))
        if route not in ("/list","/read","/send","/answer","/upload","/files","/download"):
            raise Problem(404, "无效请求")
        with self.projects.access(key) as project:
            if route in ("/upload","/files","/download"):
                self.validate_read(receipts,key)
                if route=="/upload":
                    return receipts.uploads.append(project,data)
                if route=="/download" and "image" in data:
                    result = project.images.download(data,project.read)
                else:
                    if not project.downloads:
                        raise Problem(403,"请先在电脑端开启项目文件下载")
                    result = project_files(project.root,data,route=="/files")
                    if not project.downloads:
                        raise Problem(403,"项目文件下载已关闭")
                self.validate_read(receipts,key)
                return result
            if route == "/answer":
                self.validate_read(receipts,key)
                return project.answer(data)
            if route == "/list":
                result = project.list_threads()
                self.validate_read(receipts,key)
                result["project"] = self.projects.names[key]
                return result
            if route == "/read":
                result = project.read(data.get("id"))
                self.validate_read(receipts,key)
                if project.downloads:
                    rows = []
                    for row in result["messages"]:
                        links = list(linked_files(project.root,row["text"]))
                        rows.append(dict(row,attachments=row.get("attachments",[])+links) if links else row)
                    result = dict(result,messages=rows)
                pending = project.gate.view(data.get("id"))
                if pending:
                    result = dict(result, approval=pending)
                return chat_snapshot(result, data)
            if not project.gate.follows_codex and data.get("writable", False) is not project.gate.writable:
                raise Problem(409, "项目权限已变化，请刷新或更新手机端后再发送")
            if project.gate.can_review or "uploads" in data:
                if not data.get("requestId"):
                    raise Problem(400, "发送需要消息编号")
                self.validate_read(receipts, key)
            if "requestId" in data:
                return receipts.send(key, project, data)
            return project.start(data.get("id"), data.get("text"))


class Api(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 65536:
                raise Problem(400, "请求长度无效")
            data = json.loads(self.rfile.read(n))
            if not isinstance(data, dict):
                raise Problem(400, "请求无效")
            result = self.server.dispatch(self.path, self.headers.get("Authorization", ""), data)
            status = 200
        except Problem as exc:
            if exc.status == 409:
                log.warning(exc.text)
            status, result = exc.status, {"error": exc.text}
        except (TypeError, ValueError):
            status, result = 400, {"error": "请求无效"}
        except Exception as exc:
            log.error("Codex 请求失败 · %s", type(exc).__name__)
            status, result = 502, {"error": "Codex 连接异常，请检查电脑端和登录状态"}
        raw = json.dumps(result, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def pairing_matrix(payload):
    qr = QrCodeWidget(payload).qr
    qr.make()
    size = qr.getModuleCount()
    return tuple(bytes(0 if qr.isDark(x,y) else 255 for x in range(size)) for y in range(size))


PRIVATE = tuple(ipaddress.ip_network(net) for net in ("10.0.0.0/8","192.168.0.0/16","172.16.0.0/12"))


def lan_ip():
    # A VPN may own the default route. Prefer an active physical adapter with a gateway.
    command = """
    $active = (Get-NetAdapter -Physical | Where-Object Status -eq Up).ifIndex
    Get-NetIPConfiguration | Where-Object {
        $_.InterfaceIndex -in $active -and $_.IPv4DefaultGateway
    } | ForEach-Object { $_.IPv4Address.IPAddress }
    """
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                capture_output=True, timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
        for address in result.stdout.decode("ascii", errors="ignore").splitlines():
            candidate = ipaddress.IPv4Address(address.strip())
            if any(candidate in net for net in PRIVATE):
                return candidate
    except (ValueError, OSError, subprocess.TimeoutExpired):
        pass
    for address in socket.gethostbyname_ex(socket.gethostname())[2]:
        candidate = ipaddress.IPv4Address(address)
        if any(candidate in net for net in PRIVATE):
            return candidate
    return None
