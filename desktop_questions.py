"""Handle structured async questions owned by the official Windows Codex window."""
import base64
import ctypes
import hashlib
import json
import subprocess
import threading
import time
from pathlib import Path

from link_error import Problem


def replies(item):
    if item.get("type") != "userMessage":
        return []
    start, end = "<send_user_message_question_reply>", "</send_user_message_question_reply>"
    result = []
    for part in item.get("content") or []:
        text = part.get("text", "") if isinstance(part, dict) else ""
        if not isinstance(text, str) or not text.strip().startswith(start) or not text.strip().endswith(end):
            continue
        try:
            rows = json.loads(text.strip()[len(start):-len(end)])
            for row in rows:
                method, key, ix = json.loads(row["questionItemId"])
                if (method == "request_user_input_async" and isinstance(key, str) and type(ix) is int
                        and isinstance(row["answer"], str) and isinstance(row["question"], str)):
                    result.append((key, ix, row["question"], row["answer"]))
        except (ValueError, KeyError, TypeError):
            continue
    return result


def candidate(thread):
    """The independent reader can report an ongoing desktop turn as interrupted.

    History alone is never proof that the card is active. Verify the actual UI on submit.
    """
    turns = thread.get("turns")
    if not turns or turns[-1].get("status") in ("completed", "failed"):
        return None
    turn = turns[-1]
    if not turn.get("id"):
        return None
    last = None
    anchor = ""
    for item in turn.get("items", []):
        if item.get("type") == "userMessage":
            answers = replies(item)
            if answers:
                if last and any(row[0] == last.get("id") for row in answers):
                    last = None
            else:
                anchor = "\n".join(p["text"] for p in item.get("content", [])
                                   if isinstance(p, dict) and isinstance(p.get("text"), str)).strip()
                last = None
        elif item.get("type") == "agentMessage" and item.get("delivery") == "async" and item.get("questions"):
            last = item
    if not last or not last.get("id") or not anchor or len(anchor)>8000:
        return None
    questions = last["questions"]
    if not isinstance(questions,list) or not 1<=len(questions)<=10:
        return None
    clean = []
    for q in questions:
        if not isinstance(q,dict):
            return None
        title, options = q.get("title"), q.get("options")
        if (not isinstance(title,str) or not title.strip() or not isinstance(options,list)
                or not 1<=len(options)<=20 or not all(isinstance(v,str) and v.strip() for v in options)
                or len(set(options))!=len(options)):
            return None
        clean.append(dict(title=title,options=options))
    if len({q["title"] for q in clean})!=len(clean):
        return None
    identity = [turn["id"],last["id"],anchor,clean]
    raw = json.dumps(identity,ensure_ascii=False,separators=(",",":")).encode()
    if len(raw)>32000:
        return None
    return dict(id=hashlib.sha256(raw).hexdigest(),item=last["id"],turn=turn["id"],
                questions=clean,anchor=anchor)


def run_card(card, choices):
    # Run the packaged, fixed script as the current user. Text only crosses stdin as JSON.
    system = ctypes.create_unicode_buffer(32768)
    if not ctypes.windll.kernel32.GetSystemDirectoryW(system,len(system)):
        raise ctypes.WinError()
    ps = Path(system.value)/"WindowsPowerShell"/"v1.0"/"powershell.exe"
    source = Path(__file__).with_name("question_card.ps1").read_text("utf-8-sig")
    script = base64.b64encode(source.encode("utf-16le")).decode("ascii")
    payload = dict(anchor=card["anchor"],questions=card["questions"],choices=choices)
    proc = subprocess.run([str(ps),"-NoProfile","-NonInteractive","-EncodedCommand",script],
                          input=json.dumps(payload,ensure_ascii=True).encode("ascii"),
                          capture_output=True,timeout=16,cwd=ps.parent,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    return proc.stdout.strip().decode("ascii",errors="replace") if proc.returncode==0 else "unknown"


class DesktopQuestions:
    def __init__(self):
        self.lock = threading.Lock()
        self.sent = set()

    def view(self, thread, tid):
        card = candidate(thread)
        if card and card["id"] not in self.sent:
            return {"threadId":tid,"id":card["id"],"questions":card["questions"]}

    def submit(self, project, data, validate):
        if not self.lock.acquire(blocking=False):
            raise Problem(409,"已有回答正在提交，请稍后核对会话")
        try:
            tid = data.get("id")
            key = data.get("questionId")
            if not isinstance(key,str) or key in self.sent:
                raise Problem(409,"问题已处理，请刷新会话")
            card = candidate(project.history(tid))
            if not card or key!=card["id"] or project.busy==tid:
                raise Problem(409,"桌面问题已变化，请刷新会话")
            choices = data.get("choices")
            questions = card["questions"]
            if (not isinstance(choices,list) or len(choices)!=len(questions)
                    or not all(type(i) is int and 0<=i<len(q["options"]) for q,i in zip(questions,choices))):
                raise Problem(400,"请为每道题选择一个有效选项")
            validate()
            try:
                result = run_card(card,choices)
            except (OSError,subprocess.SubprocessError):
                result = "unknown"
            if result == "mismatch":
                raise Problem(409,"未匹配到桌面提问，请在电脑打开对应会话并保持问题可见")
            if result == "conflict":
                raise Problem(409,"电脑端已有不同选择或输入，已停止提交")
            # A lost confirmation must not cause a second desktop click.
            self.sent.add(key)
            if result=="sent":
                for _ in range(8):
                    time.sleep(.25)
                    history = project.history(tid)
                    answered = {(ix,title,answer) for turn in history["turns"] if turn.get("id")==card["turn"]
                                for item in turn["items"] for cid,ix,title,answer in replies(item)
                                if cid==card["item"]}
                    if all((ix,q["title"],q["options"][choices[ix]]) in answered
                           for ix,q in enumerate(questions)):
                        return {"ok":True}
            raise Problem(409,"尚未确认桌面收到答案，请核对原会话。不会自动重发")
        finally:
            self.lock.release()
