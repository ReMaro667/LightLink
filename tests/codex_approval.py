"""Exercise local Codex App Server requests without credentials or a paid model."""
import json
import os
import tempfile
import threading
import time
import zlib
from contextlib import closing, ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from bridge import Bridge
from approvals import Gate
from sync_probe import Server


class Fixture(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_POST(self):
        payload = self.rfile.read(int(self.headers.get("Content-Length","0")))
        if self.headers.get("Content-Encoding")=="gzip":
            payload=zlib.decompress(payload,31)
        body=json.loads(payload)
        if hasattr(self.server,"image_requests"):
            self.server.image_requests.append(body.get("input",[]))
        self.send_response(200)
        self.send_header("Content-Type","text/event-stream")
        self.end_headers()

        def event(kind,**kwargs):
            data=json.dumps(dict(type=kind,**kwargs))
            self.wfile.write(("event: "+kind+"\ndata: "+data+"\n\n").encode())
            self.wfile.flush()

        event("response.created",response={"id":"resp_1","status":"in_progress"})
        if hasattr(self.server,"paused"):
            self.server.paused.set()
            self.server.release.wait(15)
            return
        if self.server.issue:
            self.server.issue=False
            tools={tool.get("name") for tool in body.get("tools",[])}
            name="exec_command" if "exec_command" in tools else "shell_command"
            command="powershell.exe -NoProfile -Command \"Write-Output lightlink-check\""
            args={"cmd" if name=="exec_command" else "command":command}
            if getattr(self.server,"request_review",False):
                args.update(sandbox_permissions="require_escalated",justification="Print the fixture marker?")
            if getattr(self.server,"edit",False):
                args={"cmd" if name=="exec_command" else "command":
                      "apply_patch <<'PATCH'\n*** Begin Patch\n*** Add File: check.txt\n+hello\n*** End Patch\nPATCH"}
            if getattr(self.server,"question",False):
                name="request_user_input_async"
                args={"questions":[{"title":"Choose color","options":["Blue","Orange"]},
                                   {"title":"Other requests?"}]}
            item=dict(type="function_call",id="fc_test",call_id="call_test",name=name,arguments=json.dumps(args))
        else:
            if getattr(self.server,"question",False):
                self.server.inputs.append(body.get("input",[]))
                self.server.release.wait(8)
            output=[m.get("output") for m in body.get("input",[]) if m.get("type")=="function_call_output"]
            self.server.output=str(output[-1:])
            if hasattr(self.server,"resume_reply"):
                self.server.resume_reply.wait(8)
            item=dict(type="message",id="msg_test",role="assistant",
                      content=[dict(type="output_text",text="Fixture complete")])
        event("response.output_item.done",item=item,output_index=0)
        event("response.completed",response={"id":"resp_1","status":"completed","output":[item]})


def run(root,model):
    home=root/"profile"
    project=root/"project"
    project.mkdir()
    home.mkdir()
    (home/"config.toml").write_text(f"""
model = "gpt-5.4"
model_provider = "fixture"
approval_policy = "on-request"
approvals_reviewer = "user"
sandbox_mode = "read-only"
[windows]
sandbox = "unelevated"
[model_providers.fixture]
name = "Local fixture"
base_url = "http://127.0.0.1:{model.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
""","utf8")
    with patch.dict(os.environ,{"CODEX_HOME":str(home)}), closing(Bridge(project)) as agent:
        for key in ("OPENAI_API_KEY","CODEX_API_KEY","OPENAI_BASE_URL"):
            os.environ.pop(key,None)
        config=home/"config.toml"
        manual=config.read_text("utf8")
        config.write_text(manual.replace('approvals_reviewer = "user"','approvals_reviewer = "auto_review"')
                                .replace('sandbox_mode = "read-only"','sandbox_mode = "workspace-write"'),"utf8")
        sessions=[]
        call=Server.call
        def record(server,method,**params):
            result=call(server,method,**params)
            if method in ("thread/start","thread/resume"):
                sessions.append((method,result["approvalsReviewer"],result["sandbox"]["type"]))
            return result
        model.issue=False
        tid=None
        with patch.object(Server,"call",record):
            for method in ("thread/start","thread/resume"):
                tid=agent.start(tid,"Reply without tools.")["id"]
                end=time.monotonic()+30
                while agent.busy and time.monotonic()<end:
                    time.sleep(.05)
                assert not agent.busy and not agent.errors,agent.errors
                assert sessions[-1]==(method,"auto_review","workspaceWrite"),sessions
                print("PASS Codex host policy",sessions[-1],flush=True)
        config.write_text(manual,"utf8")
        agent.gate=Gate(follows_codex=True, timeout=15)
        model.request_review=True
        tid=None
        for edit,answer in ((False,"reject"),(False,"once"),(True,"reject"),(True,"once")):
            model.edit=edit
            model.resume_reply=threading.Event()
            model.issue=True
            model.output=""
            tid=agent.start(tid,"Run the local fixture command.")["id"]
            end=time.monotonic()+30
            while agent.busy and not agent.gate.view(tid) and time.monotonic()<end:
                time.sleep(.1)
            req=agent.gate.view(tid)
            assert req and ("check.txt" if edit else "lightlink-check") in req["detail"], (agent.errors,agent.busy,model.issue)
            assert req["kind"]==("修改文件" if edit else "执行命令")
            assert "activity" not in agent.read(tid)["messages"][-1]
            agent.gate.decide(tid,req["id"],answer)
            expected=None if answer=="reject" else dict(files=int(edit),commands=int(not edit))
            try:
                until=time.monotonic()+6
                while time.monotonic()<until:
                    if model.output and agent.read(tid)["messages"][-1].get("activity")==expected:
                        break
                    time.sleep(.05)
                else:
                    raise AssertionError("live count mismatch")
                assert agent.busy==tid
            finally:
                model.resume_reply.set()
            while agent.busy and time.monotonic()<end:
                time.sleep(.1)
            assert not agent.busy and not agent.errors,agent.errors
            assert agent.read(tid)["messages"][-1].get("activity")==expected
            if edit:
                assert (project/"check.txt").is_file()==(answer=="once")
            if answer=="reject":
                assert "rejected by user" in model.output.lower(), model.output[:300]
            elif not edit:
                assert "lightlink-check" in model.output and "code 0" in model.output, model.output[:300]
            print("PASS Codex App Server decision + live and history counts",req["kind"],answer,flush=True)

        # Hold a real turn open, exit LightLink, then acquire that same thread
        # from an independent App Server without sending another model request.
        model.paused=threading.Event()
        model.release=threading.Event()
        try:
            tid=agent.start(None,"Wait for a phone stop.")["id"]
            assert model.paused.wait(10)
            token=agent.read(tid)["stopId"]
            first=agent.writer
            agent.gate.stop(tid,token)
            assert agent.released.wait(10) and first.p.poll() is not None
            assert "stopId" not in agent.read(tid) and not agent.busy
            model.release.set()
            model.release=threading.Event()
            model.paused.clear()
            assert agent.start(tid,"Resume after the phone stop.")["id"]==tid
            assert model.paused.wait(10)
            assert agent.read(tid)["stopId"]!=token
            print("PASS phone stop releases Codex and a new turn resumes in the same thread",flush=True)
            writer=agent.writer
            with patch.object(writer,"terminate",wraps=writer.terminate) as force:
                agent.close()
                force.assert_not_called()
            assert writer.p.poll() is not None and not agent.busy
            with ExitStack() as stack:
                next_writer=Server(stack)
                session=next_writer.call("thread/resume",threadId=tid,cwd=str(project))
                assert session["thread"]["id"]==tid
                next_writer.call("thread/unsubscribe",threadId=tid)
            print("PASS interrupted turn releases the writer for another App Server",flush=True)
        finally:
            model.release.set()


if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir=".tools") as tmp, ThreadingHTTPServer(("127.0.0.1",0),Fixture) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            run(Path(tmp).resolve(),server)
        finally:
            server.shutdown()
