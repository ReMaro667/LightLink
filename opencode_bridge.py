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
from approvals import Gate, in_project
from activity import TurnActivity
from attachments import Images, prepare
from phone_questions import OpenCodeQuestion

log = logging.getLogger("lightlink")
SESSION = re.compile(r"ses_[A-Za-z0-9_-]{1,128}")
READ_ONLY = {"*": "deny", "read": {"*": "allow", "*.env": "deny", "*.env.*": "deny"},
             "glob": "allow", "grep": "allow", "list": "allow", "external_directory": "deny",
             "question": "allow"}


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
                agents = config.setdefault("agent", {})
                agents.setdefault("plan", {})["permission"] = READ_ONLY
                agents.setdefault("build", {})["permission"] = dict(READ_ONLY, edit="ask", bash="ask")
            except (ValueError, TypeError, AttributeError):
                raise Problem(503, "请检查电脑的 OPENCODE_CONFIG_CONTENT 配置")
            env.update(OPENCODE_SERVER_USERNAME="opencode", OPENCODE_SERVER_PASSWORD=password,
                       OPENCODE_CONFIG_CONTENT=json.dumps(config), OPENCODE_DISABLE_AUTOUPDATE="true",
                       OPENCODE_ENABLE_QUESTION_TOOL="true")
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
            if response.status == 204:
                return True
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


def transcript(messages, root="", images=None):
    """Group visible text and completed tool counts by the parent user message."""
    rows = []
    activity, last = {}, {}
    for message in messages:
        info = message["info"]
        role = info.get("role")
        if role not in ("user","assistant") or info.get("summary") is True:
            continue
        turn = info.get("id") if role == "user" else info.get("parentID")
        if role == "assistant" and turn:
            for part in message["parts"]:
                if part.get("type") == "tool" and not part.get("ignored"):
                    if turn not in activity:
                        activity[turn] = TurnActivity()
                    activity[turn].opencode(part, root)
        texts = [p["text"] for p in message["parts"] if p.get("type")=="text" and
                 not p.get("synthetic") and not p.get("ignored") and p.get("text","").strip()]
        photos = images.describe(message["parts"]) if images else []
        if texts or photos:
            row = {"role":"me" if role=="user" else "opencode", "text":"\n\n".join(texts) or "图片"}
            if photos:
                row["attachments"] = photos
            if turn:
                row["turnId"] = turn
            if role == "assistant":
                if info.get("finish") == "stop":
                    row["phase"] = "final_answer"
                elif info.get("finish") == "tool-calls":
                    row["phase"] = "commentary"
            rows.append(row)
            last[turn] = len(rows)-1
    for turn, counts in activity.items():
        if turn in last:
            counts.attach(rows, last[turn])
    return rows[-100:]


class OpenCode:
    engine = "opencode"

    def __init__(self, root, server):
        self.root, self.server = root, server
        self.lock = threading.Lock()
        self.busy = None
        self.errors = {}
        self.gate = Gate()
        self.question = None
        self.images = Images()

    def close(self):
        # The project registry owns the shared process.
        self.gate.cancel()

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
        busy = self.busy == tid or self.active(self.api("/session/status"), tid)
        messages = self.api("/session/"+tid+"/message", limit=100)
        error = self.errors.get(tid, "")
        if not busy and not error and messages and messages[-1]["info"].get("error"):
            error = "OpenCode 回复失败，请检查电脑端的模型和登录状态"
        result = {"messages":transcript(messages, self.root, self.images), "busy":busy, "error":error}
        with self.lock:
            if busy and self.busy == tid:
                result.update(self.gate.control(tid))
            card = self.question
            if card and card.tid == tid == self.busy and card.valid() and card.gate is self.gate and not self.gate.stopping:
                result["question"] = card.public()
        return result

    def verify_agent(self, writable):
        agents = self.api("/agent")
        agent = "build" if writable else "plan"
        plan = next((a for a in agents if a.get("name")==agent), {})
        rules = plan.get("permission") or []
        # OpenCode applies later matching rules first. Require a catch-all deny and
        # reject any subsequent tool grants other than the read-only subset.
        restricted = False
        asks = set()
        for rule in rules:
            name, action = rule.get("permission"), rule.get("action")
            if name=="*" and rule.get("pattern")=="*" and action=="deny":
                restricted = True
                asks.clear()
            elif writable and name in ("edit","bash") and action=="ask" and rule.get("pattern")=="*":
                asks.add(name)
            elif action!="deny" and name not in ("read","glob","grep","list","external_directory","question"):
                restricted = False
        if not restricted or (writable and asks!={"edit","bash"}):
            raise Problem(409, "无法确认 OpenCode 的工具权限，请检查电脑端配置")

    def start(self, tid, prompt, *, files=()):
        if not isinstance(prompt,str) or not 0<len(prompt.strip())<=8000:
            raise Problem(400, "请输入 1 到 8000 字")
        if not self.lock.acquire(blocking=False):
            raise Problem(409, "OpenCode 正在处理上一条请求")
        try:
            if self.busy:
                raise Problem(409, "OpenCode 正在回复，请稍后再试")
            gate = self.gate
            payload = {"agent":"build" if gate.writable else "plan", "parts":[{"type":"text","text":prompt}]}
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
            self.verify_agent(gate.writable)
            if gate.cancelled:
                raise Problem(409, "项目授权已失效")
            if tid is None:
                session = self.api("/session", {"title":prompt.strip().splitlines()[0][:64]})
                if not self.matches(session):
                    raise Problem(502, "OpenCode 创建的会话目录不符")
                tid = session["id"]
            if files:
                text, pictures = prepare(self.root,gate,prompt,files)
                payload["parts"] = [dict(type="text",text=text), *pictures]
            self.errors.pop(tid, None)
            self.busy = tid
            gate.begin_turn(tid)
            try:
                threading.Thread(target=self._finish, args=(tid,payload,gate), daemon=True).start()
            except RuntimeError:
                gate.end_turn()
                self.busy = None
                raise Problem(503, "无法启动 OpenCode 回复")
            return {"id":tid}
        finally:
            self.lock.release()

    def _questions(self, tid):
        return [q for q in self.api("/question",timeout=5) if q.get("sessionID")==tid]

    def _poll_question(self, tid, gate, stopped):
        # Only the private server handling this phone turn owns these requests.
        previous = self.question
        # Requests are resolved by this adapter. Recheck the original request on
        # submission or expiry instead of polling it twice a second while idle.
        if previous and previous.valid():
            return True
        pending = self._questions(tid)
        with self.lock:
            if stopped.is_set() or gate.stopping or self.busy!=tid or self.question is not previous:
                return True
            if previous and previous.request in pending:
                self.question = None
                self.api(previous.route+"/reject",{},timeout=5)
                return True
            self.question = None
            if pending:
                self.question = OpenCodeQuestion(pending[0],gate)
                return True
            return False

    def answer(self, data):
        with self.lock:
            card = self.question
            if (not card or card.key!=data.get("questionId") or card.tid!=data.get("id")
                    or self.busy!=card.tid or card.gate is not self.gate or self.gate.stopping or not card.valid()):
                raise Problem(409,"提问已失效或已回答，请刷新会话")
            values = card.decode(data.get("answers"))
            if card.request not in self._questions(card.tid) or not card.valid():
                self.question = None
                raise Problem(409,"OpenCode 提问已变化，请刷新会话")
            self.question = None
            if any(values):
                ok = self.api(card.route+"/reply",{"answers":values},timeout=5)
            else:
                ok = self.api(card.route+"/reject",{},timeout=5)
            if ok is not True:
                raise Problem(409,"未确认回答送达，请刷新会话")
        return {"ok":True}

    def _permission(self, tid, request, gate):
        kind = request.get("permission")
        metadata = request.get("metadata") or {}
        if kind=="bash":
            return gate.ask(tid, "执行命令", metadata.get("command"), metadata.get("description"), self.root)
        if kind=="edit":
            paths = request.get("patterns") or []
            if not paths or not all(in_project(self.root,p) for p in paths):
                return False
            diff = metadata.get("diff")
            if not isinstance(diff,str) or not diff.strip():
                return False
            return gate.ask(tid, "修改文件", "\n".join(paths)+"\n\n"+diff, cwd=self.root)
        return False

    def _watch(self, tid, gate, stopped):
        # Permission requests belong to the OpenCode server, not its entire session database.
        while not stopped.wait(.45):
            try:
                if gate.cancelled or gate.stopping:
                    self._abort(tid, stopped)
                    return
                if self._poll_question(tid,gate,stopped) or not gate.writable:
                    continue
                requests = self.api("/permission",timeout=5)
                for request in requests:
                    if stopped.is_set() or request.get("sessionID")!=tid:
                        continue
                    key = request.get("id","")
                    if not re.fullmatch(r"per_[A-Za-z0-9_-]{1,128}",key):
                        continue
                    approved = self._permission(tid,request,gate)
                    if stopped.is_set() or gate.stopping:
                        if gate.stopping:
                            self._abort(tid, stopped)
                        return
                    answer = "once" if approved and not gate.cancelled else "reject"
                    self.api("/permission/"+key+"/reply",{"reply":answer},timeout=5)
            except (Problem, TypeError, ValueError, KeyError, AttributeError):
                if not stopped.is_set():
                    self.errors[tid] = "OpenCode 提问或审批同步失败，已请求停止本轮"
                    try:
                        self._abort(tid, stopped)
                    except Problem:
                        # Do not let a stalled service hold the project for the
                        # full 30-minute message timeout. Never resend the prompt.
                        with self.lock:
                            if not stopped.is_set():
                                stopped.set()
                                self.question = None
                                gate.end_turn()
                                self.busy = None
                                self.errors[tid] = "OpenCode 未响应，停止未确认，请先核对会话再重试"
                return

    def _abort(self, tid, stopped):
        # OpenCode aborts by session, not turn. Keep the next turn from
        # starting between the ownership check and the abort response.
        with self.lock:
            if not stopped.is_set() and self.busy == tid:
                if self.api("/session/"+tid+"/abort",{},timeout=5) is not True:
                    raise Problem(502, "OpenCode 未确认停止")

    def _finish(self, tid, payload, gate):
        stopped = threading.Event()
        error = ""
        try:
            threading.Thread(target=self._watch,args=(tid,gate,stopped),daemon=True).start()
            result = self.api("/session/"+tid+"/message", payload, timeout=1800)
            if result["info"].get("error"):
                error = "OpenCode 回复失败，请检查电脑端的模型和登录状态"
        except Exception as exc:
            error = "OpenCode 回复中断，请先核对会话再重试"
            log.warning("OpenCode 回复中断 · %s", type(exc).__name__)
        finally:
            with self.lock:
                if not stopped.is_set():
                    stopped.set()
                    if gate.stopping:
                        error = "已停止本轮回复"
                    if error:
                        self.errors.setdefault(tid,error)
                    gate.end_turn()
                    self.question = None
                    self.busy = None
