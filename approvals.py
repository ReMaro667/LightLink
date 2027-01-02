"""A single-use mobile decision for one tool request, kept only in memory."""
import json
import logging
import secrets
import threading
import time
from pathlib import Path

from link_error import Problem

log = logging.getLogger("lightlink")


class Gate:
    def __init__(self, writable=False, timeout=120, *, follows_codex=False):
        # The legacy writable bit authorizes uploads. Only OpenCode also uses
        # it to select a chat policy. Codex may request review without uploads.
        self.upload_grant = object() if writable else None
        self.follows_codex = follows_codex
        self.timeout = timeout
        self.lock = threading.Lock()
        self.pending = None
        self.cancelled = False
        self.thread = self.stop_id = None
        self.stopping = False

    def begin_turn(self, tid):
        # This gate belongs to one pairing and project. A session can be reused
        # for many turns, so its ID alone must never authorize an interruption.
        with self.lock:
            self.thread = tid
            self.stop_id = secrets.token_urlsafe(18)
            self.stopping = False

    def control(self, tid):
        with self.lock:
            if self.cancelled or not self.stop_id or self.thread != tid:
                return {}
            return {"stopId":self.stop_id, "stopping":self.stopping}

    def stop(self, tid, stop_id):
        with self.lock:
            if (self.cancelled or not self.stop_id or self.thread != tid
                    or self.stop_id != stop_id or self.stopping):
                raise Problem(409, "本轮已结束或正在停止，请刷新会话")
            self.stopping = True
            self._dismiss()
        return {"ok":True}

    def end_turn(self):
        with self.lock:
            self._dismiss()
            self.thread = self.stop_id = None
            self.stopping = False

    @property
    def writable(self):
        return self.upload_grant is not None

    @property
    def can_review(self):
        return self.follows_codex or self.writable

    def replace(self, writable=False):
        self.cancel()
        return Gate(writable, follows_codex=self.follows_codex)

    def cancel(self):
        with self.lock:
            self.cancelled = True
            self._dismiss()

    def _dismiss(self):
        if self.pending:
            self.pending["event"].set()
            self.pending = None

    def view(self, tid=None):
        with self.lock:
            req = self.pending
            if not req or time.monotonic() >= req["end"]:
                return None
            info = req["info"]
            if tid is None:
                return info["threadId"]
            return dict(info) if info["threadId"] == tid else None

    def decide(self, tid, key, decision):
        if decision not in ("once", "reject"):
            raise Problem(400, "请选择仅允许这次或拒绝")
        with self.lock:
            req = self.pending
            if (not req or req["info"]["threadId"] != tid or req["info"]["id"] != key
                    or time.monotonic() >= req["end"]):
                raise Problem(409, "审批已失效，请刷新会话")
            req["approved"] = decision == "once"
            self.pending = None
            req["event"].set()
        return {"ok":True}

    def ask(self, tid, kind, detail, reason="", cwd=""):
        if not self.can_review or not tid or not isinstance(detail, str) or not detail.strip():
            return False
        # Do not seek approval for a command the reviewer cannot see in full.
        if len(detail)>24000 or any(c in detail for c in "\0\u202a\u202b\u202d\u202e\u2066\u2067\u2068"):
            log.warning("操作内容过长或含异常控制字符，已拒绝")
            return False
        with self.lock:
            if self.cancelled or self.stopping or self.pending:
                return False
            request = {"event":threading.Event(), "approved":False, "end":time.monotonic()+self.timeout,
                       "info":{"id":secrets.token_urlsafe(24), "threadId":tid, "kind":kind,
                               "detail":detail, "reason":str(reason or "")[:800], "cwd":str(cwd or ""),
                               "expires":int((time.time()+self.timeout)*1000)}}
            self.pending = request
        log.info("等待手机审批 · %s", kind)
        request["event"].wait(self.timeout)
        with self.lock:
            if self.pending is request:
                self.pending = None
            approved = request["approved"] and not self.cancelled and not self.stopping
        log.info("手机审批 · %s", "仅允许这次" if approved else "拒绝或已失效")
        return approved


def in_project(root, path):
    try:
        return bool(path) and (root / Path(path)).resolve().is_relative_to(root)
    except (OSError, ValueError, TypeError, RuntimeError):
        return False


def codex_decision(gate, root, tid, turn_id, event, changes):
    method = event["method"]
    p = event.get("params") or {}
    if method == "item/permissions/requestApproval":
        return {"permissions":{}, "scope":"turn"}
    if method not in ("item/commandExecution/requestApproval","item/fileChange/requestApproval"):
        return None
    allow = False
    if p.get("threadId")==tid and p.get("turnId")==turn_id and gate.can_review:
        if method == "item/commandExecution/requestApproval":
            cwd = p.get("cwd") or str(root)
            choices = p.get("availableDecisions")
            if (p.get("kind","command") == "command" and in_project(root,cwd)
                    and not p.get("additionalPermissions") and (choices is None or "accept" in choices)):
                allow = gate.ask(tid,"执行命令",p.get("command"),p.get("reason"),cwd)
        else:
            edits = changes.get(p.get("itemId"), [])
            if (edits and not p.get("grantRoot") and all(in_project(root,e.get("path")) and
                    not (e.get("kind") or {}).get("move_path") and not (e.get("kind") or {}).get("movePath") for e in edits)):
                allow = gate.ask(tid,"修改文件",json.dumps(edits,ensure_ascii=False,indent=2),
                                 p.get("reason"),root)
    return {"decision":"accept" if allow else "decline"}
