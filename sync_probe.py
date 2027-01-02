"""Windows Codex sync probe. Existing desktop thread is only ever read."""
import json, os, queue, subprocess, threading, time, uuid
import argparse
from contextlib import ExitStack
from pathlib import Path


def find_codex():
    # The desktop runtime is versioned and often absent from a normal user's PATH.
    local = os.environ.get("LOCALAPPDATA")
    if local:
        root = Path(local)/"OpenAI"/"Codex"/"bin"
        candidates = [p for p in root.glob("*/codex.exe") if p.is_file()]
        if candidates:
            return str(max(candidates, key=lambda p: p.stat().st_mtime_ns))
    for folder in os.get_exec_path():
        if os.path.isabs(folder):
            binary = Path(folder)/"codex.exe"
            if binary.is_file():
                return str(binary)
    raise RuntimeError("找不到 codex.exe。请先安装并打开 Codex Windows 客户端，登录后重试。")


class Server:
    DEFER = object()

    def __init__(self, stack, *, startup_options=()):
        self.send_lock = threading.Lock()
        self.q = queue.Queue()
        self.seq = 0
        self.on_request = None
        env = {k:v for k,v in os.environ.items() if not k.startswith("CODEX_") or k=="CODEX_HOME"}
        binary = find_codex()
        self.p = subprocess.Popen([binary, "app-server", "--stdio", *startup_options],env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        stack.callback(self.close)
        self.worker = threading.Thread(target=self.pump, daemon=True)
        self.worker.start()
        self.call("initialize", clientInfo=dict(name="sync_probe", version="0.1"))
        self.send(dict(method="initialized"))

    def pump(self):
        try:
            with self.p.stdout:
                for line in self.p.stdout:
                    self.q.put(json.loads(line))
        finally:
            self.q.put(None)

    def send(self, msg):
        with self.send_lock:
            self.p.stdin.write(json.dumps(msg).encode()+b"\n")
            self.p.stdin.flush()

    def recv(self, deadline):
        msg = self.q.get(timeout=max(0,deadline-time.monotonic()))
        if msg is None:
            raise RuntimeError("server exited")
        if "method" in msg and "id" in msg:
            result = self.on_request(msg) if self.on_request else None
            if result is self.DEFER:
                return msg
            if result is not None:
                self.send(dict(id=msg["id"],result=result))
            else:
                self.send(dict(id=msg["id"],error=dict(code=-32601,message="Unsupported request")))
        return msg

    def call(self, method, **params):
        self.seq += 1
        self.send(dict(id=self.seq, method=method, params=params))
        until = time.monotonic()+35
        while True:
            msg = self.recv(until)
            if "method" not in msg and msg.get("id")==self.seq:
                if "error" in msg:
                    raise RuntimeError(method, msg["error"]["message"][:350])
                return msg["result"]

    def terminate(self):
        if self.p.poll() is None:
            self.p.kill()
            self.p.wait()

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            # The child may already have disconnected. Still reap it below.
            pass
        if self.p.poll() is None:
            try:
                self.p.wait(timeout=6)
            except subprocess.TimeoutExpired:
                self.terminate()
        self.worker.join(timeout=1)

    def read(self, tid):
        return self.call("thread/read",threadId=tid,includeTurns=True)["thread"]

    def listed(self, tid):
        return any(t["id"]==tid for t in self.call("thread/list",cwd=os.getcwd(),limit=50)["data"])

    def turn(self, tid, prompt):
        turn = self.call("turn/start",threadId=tid,input=[dict(type="text",text=prompt)])["turn"]
        until = time.monotonic()+100
        while True:
            msg = self.recv(until)
            p = msg.get("params",{})
            if msg.get("method")=="turn/completed" and p["turn"]["id"]==turn["id"]:
                t = p["turn"]
                print("turn", t["status"])
                if t["status"]!="completed":
                    raise RuntimeError(str(t.get("error"))[:250])
                return


def messages(t):
    return [(i["type"],i.get("text") or "".join(c.get("text","") for c in i.get("content",[]) if isinstance(c,dict)))
        for turn in t["turns"] for i in turn["items"] if i["type"] in ("userMessage","agentMessage")]


def main(stack):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--desktop", default=os.getenv("CODEX_THREAD_ID"), help="Thread ID for read-only checks")
    parser.add_argument("--test",action="store_true",help="Create a test thread and send two model requests")
    parser.add_argument("--watch",type=int,default=0,help="Poll read-only thread for N seconds")
    args = parser.parse_args()
    if not args.desktop and not args.test:
        parser.error("Provide --desktop THREAD_ID or --test")
    a = Server(stack)
    desktop = args.desktop
    if desktop:
        t = a.read(desktop)
        print("Desktop listed",a.listed(desktop),"origin",t.get("originator"),"turns",len(t["turns"]),
              "user messages",sum(role=="userMessage" for role,_ in messages(t)))
        previous = messages(t)
        end = time.monotonic()+args.watch
        while time.monotonic()<end:
            time.sleep(1)
            current = messages(a.read(desktop))
            if current!=previous:
                print(time.strftime("%H:%M:%S"),"messages",len(current),"last role",current[-1][0] if current else None,flush=True)
                previous = current
    if not args.test:
        return
    opts = dict(approvalPolicy="never",sandbox="read-only",cwd=os.getcwd())
    tid = a.call("thread/start",**opts)["thread"]["id"]
    print("Test thread",tid)
    tag = "SYNC-"+uuid.uuid4().hex[:8]
    a.turn(tid, "Connectivity test. Do not use tools. Reply only with "+tag)
    b = Server(stack)
    print("Second client listed",b.listed(tid),"first round",messages(b.read(tid)))
    try:
        b.call("thread/resume",threadId=tid,**opts)
        print("Concurrent resume accepted")
    except RuntimeError as err:
        if "active writer" not in str(err):
            raise
        print("Concurrent resume rejected",err)
        a.close()
        b.call("thread/resume",threadId=tid,**opts)
        print("Resume after close accepted")
    b.turn(tid,"Do not use tools. Repeat the exact previous reply followed by /B.")
    b.close()
    a.close()
    c = Server(stack)
    history = messages(c.read(tid))
    print("Reopened",history)
    assert [role for role,_ in history]==["userMessage","agentMessage"]*2
    assert history[-1][1].strip()==tag+"/B"
    print("PASS persisted context")
    print("Desktop link: codex://threads/"+tid)


if __name__=="__main__":
    with ExitStack() as stack:
        main(stack)
