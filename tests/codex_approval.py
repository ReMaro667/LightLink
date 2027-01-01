"""Exercise local Codex App Server requests without credentials or a paid model."""
import json
import os
import tempfile
import threading
import time
import zlib
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from bridge import Bridge
from approvals import Gate


class Fixture(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_POST(self):
        payload = self.rfile.read(int(self.headers.get("Content-Length","0")))
        if self.headers.get("Content-Encoding")=="gzip":
            payload=zlib.decompress(payload,31)
        body=json.loads(payload)
        self.send_response(200)
        self.send_header("Content-Type","text/event-stream")
        self.end_headers()

        def event(kind,**kwargs):
            data=json.dumps(dict(type=kind,**kwargs))
            self.wfile.write(("event: "+kind+"\ndata: "+data+"\n\n").encode())
            self.wfile.flush()

        event("response.created",response={"id":"resp_1","status":"in_progress"})
        if self.server.issue:
            self.server.issue=False
            tools={tool.get("name") for tool in body.get("tools",[])}
            name="exec_command" if "exec_command" in tools else "shell_command"
            command="powershell.exe -NoProfile -Command \"Write-Output lightlink-check\""
            args={"cmd" if name=="exec_command" else "command":command}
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
[model_providers.fixture]
name = "Local fixture"
base_url = "http://127.0.0.1:{model.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
""","utf8")
    with patch.dict(os.environ,{"CODEX_HOME":str(home)}), closing(Bridge(project)) as agent:
        for key in ("OPENAI_API_KEY","CODEX_API_KEY","OPENAI_BASE_URL"):
            os.environ.pop(key,None)
        agent.gate=Gate(True, timeout=15)
        tid=None
        for answer in ("reject","once"):
            model.issue=True
            model.output=""
            tid=agent.start(tid,"Run the local fixture command.")["id"]
            end=time.monotonic()+30
            while agent.busy and not agent.gate.view(tid) and time.monotonic()<end:
                time.sleep(.1)
            req=agent.gate.view(tid)
            assert req and "lightlink-check" in req["detail"], (agent.errors,agent.busy,model.issue)
            agent.gate.decide(tid,req["id"],answer)
            while agent.busy and time.monotonic()<end:
                time.sleep(.1)
            assert not agent.busy and not agent.errors,agent.errors
            if answer=="reject":
                assert "rejected by user" in model.output.lower(), model.output[:300]
            else:
                assert "lightlink-check" in model.output and "code 0" in model.output, model.output[:300]
            print("PASS Codex App Server decision",answer,flush=True)


if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir=".tools") as tmp, ThreadingHTTPServer(("127.0.0.1",0),Fixture) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            run(Path(tmp).resolve(),server)
        finally:
            server.shutdown()
