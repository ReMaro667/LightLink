"""OpenCode 1.x adapter. One private, authenticated loopback server per LightLink process."""
import base64
import http.client
import json
import logging
import os
import re
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

from link_error import Problem

log = logging.getLogger("lightlink")
SESSION = re.compile(r"ses_[A-Za-z0-9_-]{1,128}")
READ_ONLY = {"*": "deny", "read": {"*": "allow", "*.env": "deny", "*.env.*": "deny"},
             "glob": "allow", "grep": "allow", "list": "allow", "external_directory": "deny"}


def find_opencode():
    # Never resolve a command from the selected repository or pass prompts to cmd.exe.
    override = os.environ.get("LIGHTLINK_OPENCODE")
    if override:
        path = Path(override)
        if path.is_absolute() and path.suffix.lower() == ".exe" and path.is_file():
            return path
        raise Problem(503, "请检查 LIGHTLINK_OPENCODE 指定的 opencode.exe 路径")
    folders = [Path(p) for p in os.get_exec_path() if os.path.isabs(p)]
    folders.extend([Path.home()/".opencode"/"bin", Path.home()/".bun"/"bin",
                    Path.home()/"AppData"/"Roaming"/"npm", Path.home()/"scoop"/"apps"/"opencode"/"current"])
    for folder in folders:
        npm = folder/"node_modules"/"opencode-ai"
        for exe in (folder/"opencode.exe", npm/"bin"/"opencode.exe",
                    npm/"node_modules"/"opencode-windows-x64"/"bin"/"opencode.exe"):
            if exe.is_file():
                return exe.resolve()
    raise Problem(503, "找不到 OpenCode，请在电脑上安装后重启轻连")


class LocalServer:
    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.closed = False

    def _stop(self):
        p, self.process = self.process, None
        if p and p.poll() is None:
            p.terminate()
            p.wait(timeout=5)

    def close(self):
        with self.lock:
            self.closed = True
            self._stop()

    def _connect(self):
        with self.lock:
            if self.closed:
                raise Problem(503, "OpenCode 服务已关闭")
            if self.process and self.process.poll() is None:
                return self.endpoint
            binary = find_opencode()
            password = secrets.token_urlsafe(32)
            token = base64.b64encode(("opencode:"+password).encode()).decode()
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            env = os.environ.copy()
            try:
                config = json.loads(env.get("OPENCODE_CONFIG_CONTENT") or "{}")
                config["permission"] = READ_ONLY
                config.setdefault("agent", {}).setdefault("plan", {})["permission"] = READ_ONLY
            except (ValueError, TypeError, AttributeError):
                raise Problem(503, "请检查电脑的 OPENCODE_CONFIG_CONTENT 配置")
            env.update(OPENCODE_SERVER_USERNAME="opencode", OPENCODE_SERVER_PASSWORD=password,
                       OPENCODE_CONFIG_CONTENT=json.dumps(config), OPENCODE_DISABLE_AUTOUPDATE="true")
            self.process = subprocess.Popen(
                [str(binary), "serve", "--pure", "--hostname", "127.0.0.1", "--port", str(port)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env=env, cwd=binary.parent)
            deadline = time.monotonic()+16
            while self.process.poll() is None and time.monotonic()<deadline:
                try:
                    health = self._request((port, token), "/global/health", None, 1)
                    if health.get("healthy") and str(health.get("version", "")).startswith("1."):
                        self.endpoint = port, token
                        log.info("OpenCode %s 已就绪", health["version"])
                        return self.endpoint
                    break
                except (OSError, http.client.HTTPException, ValueError, Problem):
                    time.sleep(.12)
            self._stop()
            raise Problem(503, "OpenCode 启动失败，请在电脑端检查版本与配置（已测试 1.19.x）")

    @staticmethod
    def _request(endpoint, path, body, timeout):
        port, token = endpoint
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        try:
            conn.request("GET" if body is None else "POST", path,
                         None if body is None else json.dumps(body).encode(),
                         {"Authorization":"Basic "+token, "Content-Type":"application/json"})
            response = conn.getresponse()
            if response.status == 404:
                raise Problem(404, "OpenCode 会话不存在或已移除")
            if response.status == 409:
                raise Problem(409, "OpenCode 会话正在使用，请稍后再试")
            if response.status != 200:
                raise Problem(502, "OpenCode 请求失败，请检查电脑端版本、配置和模型")
            return json.load(response)
        finally:
            conn.close()

    def request(self, root, route, body=None, *, timeout=20, **query):
        path = route + "?" + urlencode({"directory":str(root), **query})
        try:
            return self._request(self._connect(), path, body, timeout)
        except (OSError, ValueError, http.client.HTTPException, subprocess.SubprocessError) as exc:
            log.warning("OpenCode 服务异常 · %s", type(exc).__name__)
            raise Problem(502, "无法连接本机 OpenCode，请检查安装与配置") from exc


def transcript(messages):
    """Only visible text belongs on the phone. Assistant steps share the user's message ID."""
    rows = []
    for message in messages:
        info = message["info"]
        role = info.get("role")
        if role not in ("user","assistant") or info.get("summary") is True:
            continue
        turn = info.get("id") if role == "user" else info.get("parentID")
        texts = [p["text"] for p in message["parts"] if p.get("type")=="text" and
                 not p.get("synthetic") and not p.get("ignored") and p.get("text","").strip()]
        if texts:
            row = {"role":"me" if role=="user" else "opencode", "text":"\n\n".join(texts)}
            if turn:
                row["turnId"] = turn
            if role == "assistant":
                if info.get("finish") == "stop":
                    row["phase"] = "final_answer"
                elif info.get("finish") == "tool-calls":
                    row["phase"] = "commentary"
            rows.append(row)
    return rows[-100:]


class OpenCode:
    engine = "opencode"

    def __init__(self, root, server):
        self.root, self.server = root, server
        self.lock = threading.Lock()
        self.busy = None
        self.errors = {}

    def close(self):
        # The project registry owns the shared process.
        pass

    def api(self, route, body=None, **kwargs):
        return self.server.request(self.root, route, body, **kwargs)

    def matches(self, item):
        return (bool(SESSION.fullmatch(item.get("id",""))) and not item.get("parentID")
                and not item.get("time",{}).get("archived") and bool(item.get("directory"))
                and Path(item["directory"]) == self.root)

    def check(self, tid):
        if not isinstance(tid,str) or not SESSION.fullmatch(tid):
            raise Problem(400, "无效的 OpenCode 会话")
        data = self.api("/session/"+tid)
        if not self.matches(data) or data["id"] != tid:
            raise Problem(403, "会话不属于当前 OpenCode 项目")
        return data

    def active(self, statuses, tid):
        return self.busy == tid or statuses.get(tid,{}).get("type","idle") != "idle"

    def list_threads(self):
        sessions = self.api("/session", roots="true")
        statuses = self.api("/session/status")
        rows = [{"id":s["id"], "title":(s.get("title") or "新对话")[:100],
                 "preview":"", "updated":int(s["time"]["updated"])//1000,
                 "busy":self.active(statuses,s["id"])} for s in sessions if self.matches(s)]
        rows.sort(key=lambda row:row["updated"], reverse=True)
        return {"threads":rows[:50]}

    def read(self, tid):
        self.check(tid)
        # Capture busy first. A reply can complete while the message snapshot is in flight.
        busy = self.active(self.api("/session/status"), tid)
        messages = self.api("/session/"+tid+"/message", limit=100)
        error = self.errors.get(tid, "")
        if not busy and messages and messages[-1]["info"].get("error"):
            error = "OpenCode 回复失败，请检查电脑端的模型和登录状态"
        return {"messages":transcript(messages), "busy":busy, "error":error}

    def verify_plan(self):
        agents = self.api("/agent")
        plan = next((a for a in agents if a.get("name")=="plan"), {})
        rules = plan.get("permission") or []
        # OpenCode applies later matching rules first. Require a catch-all deny and
        # reject any subsequent tool grants other than the read-only subset.
        restricted = False
        for rule in rules:
            name, action = rule.get("permission"), rule.get("action")
            if name=="*" and rule.get("pattern")=="*" and action=="deny":
                restricted = True
            elif action!="deny" and name not in ("read","glob","grep","list","external_directory"):
                restricted = False
        if not restricted:
            raise Problem(409, "无法确认 OpenCode 的只读权限，请检查电脑端配置")

    def start(self, tid, prompt):
        if not isinstance(prompt,str) or not 0<len(prompt.strip())<=8000:
            raise Problem(400, "请输入 1 到 8000 字")
        if not self.lock.acquire(blocking=False):
            raise Problem(409, "OpenCode 正在处理上一条请求")
        try:
            if self.busy:
                raise Problem(409, "OpenCode 正在回复，请稍后再试")
            payload = {"agent":"plan", "parts":[{"type":"text","text":prompt}]}
            if tid is not None:
                session = self.check(tid)
                if self.active(self.api("/session/status"), tid):
                    raise Problem(409, "OpenCode 会话正在回复，请稍后再试")
                if any(rule.get("action")!="deny" for rule in session.get("permission") or []):
                    raise Problem(409, "此会话有额外工具授权，请在 OpenCode 中继续")
                last = self.api("/session/"+tid+"/message", limit=1)
                if last:
                    info = last[-1]["info"]
                    if info["role"]=="assistant" and not info.get("time",{}).get("completed"):
                        raise Problem(409, "上次回复尚未结束，请先在电脑端确认")
                    model = info.get("model") if info["role"]=="user" else info
                    if model and model.get("modelID") and model.get("providerID"):
                        payload["model"] = {k:model[k] for k in ("modelID","providerID")}
            self.verify_plan()
            if tid is None:
                session = self.api("/session", {"title":prompt.strip().splitlines()[0][:64]})
                if not self.matches(session):
                    raise Problem(502, "OpenCode 创建的会话目录不符")
                tid = session["id"]
            self.errors.pop(tid, None)
            self.busy = tid
            try:
                threading.Thread(target=self._finish, args=(tid,payload), daemon=True).start()
            except RuntimeError:
                self.busy = None
                raise Problem(503, "无法启动 OpenCode 回复")
            return {"id":tid}
        finally:
            self.lock.release()

    def _finish(self, tid, payload):
        try:
            result = self.api("/session/"+tid+"/message", payload, timeout=1800)
            if result["info"].get("error"):
                self.errors[tid] = "OpenCode 回复失败，请检查电脑端的模型和登录状态"
        except Exception as exc:
            self.errors[tid] = "OpenCode 回复中断，请先核对会话再重试"
            log.warning("OpenCode 回复中断 · %s", type(exc).__name__)
        finally:
            self.busy = None
