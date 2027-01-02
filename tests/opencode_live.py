"""Exercise an installed OpenCode CLI with a disposable home and local fake model."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from approvals import Gate
from opencode_bridge import LocalServer, OpenCode, find_opencode


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        # The isolated model has no optional packages to install.
        self.send_error(404)

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if hasattr(self.server,"image_requests"):
            self.server.image_requests.append(data["messages"])
        text = json.dumps(data["messages"], ensure_ascii=False)
        label = next((x for x in ("fifth","fourth","third","second","first") if "test-"+x in text), "fixture")
        reply = "OK-"+label
        chunk = {"id":"chatcmpl-test", "created":int(time.time()), "model":"fixture"}
        self.send_response(200)
        if data.get("stream"):
            if "fixture-permission" in text and any(m["role"]=="tool" for m in data["messages"]):
                self.server.release.wait(10)
            self.send_header("Content-Type","text/event-stream")
            self.end_headers()
            steps = [({"role":"assistant","content":reply},None), ({},"stop")]
            if "fixture-question" in text and not any(m["role"]=="tool" for m in data["messages"]):
                assert "question" in [t["function"]["name"] for t in data["tools"]]
                options=[dict(label="Red",description="Warm"),dict(label="Blue",description="Cool")]
                args=dict(questions=[dict(header="First",question="Color?",options=options),
                                     dict(header="Second",question="More?",options=options,multiple=True),
                                     dict(header="Third",question="Other?",options=options)])
                tool=dict(index=0,id="call_question",type="function",
                          function=dict(name="question",arguments=json.dumps(args)))
                steps=[({"role":"assistant","tool_calls":[tool]},None), ({},"tool_calls")]
            elif "fixture-permission" in text and not any(m["role"]=="tool" for m in data["messages"]):
                command="probe-command" in text
                args = ({"command":"echo lightlink-check", "description":"Print test marker"} if command else
                        {"filePath":str(self.server.project/"sample.txt"),"content":"approved"})
                tool=dict(index=0,id="call_fixture",type="function",
                          function=dict(name="bash" if command else "write",arguments=json.dumps(args)))
                steps=[({"role":"assistant","tool_calls":[tool]},None), ({},"tool_calls")]
            for delta, finish in steps:
                event = dict(chunk, object="chat.completion.chunk",choices=[
                    dict(index=0,delta=delta,finish_reason=finish)])
                self.wfile.write(("data: "+json.dumps(event)+"\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            self.send_header("Content-Type","application/json")
            self.end_headers()
            self.wfile.write(json.dumps(dict(chunk,object="chat.completion",choices=[
                dict(index=0,message=dict(role="assistant",content=reply),finish_reason="stop")])).encode())


def check(base, model):
    binary = find_opencode()
    print("Using",binary,flush=True)
    root = base/"项目 A"
    root.mkdir()
    model.project=root
    home = base/"home"
    home.mkdir()
    for name in ("HOME","USERPROFILE","OPENCODE_TEST_HOME"):
        os.environ[name]=str(home)
    for name in ("CONFIG","DATA","CACHE","STATE"):
        os.environ["XDG_"+name+"_HOME"]=str(home/name)
    for name in ("OPENCODE_CONFIG","OPENCODE_CONFIG_DIR","OPENCODE_DB","OPENCODE_AUTH_CONTENT",
                 "OPENCODE_SERVER_PASSWORD","OPENCODE_SERVER_USERNAME"):
        os.environ.pop(name,None)
    for flag in ("AUTOUPDATE","MODELS_FETCH","DEFAULT_PLUGINS","PROJECT_CONFIG"):
        os.environ["OPENCODE_DISABLE_"+flag]="true"
    for key in ("npm_config_registry","BUN_CONFIG_REGISTRY"):
        os.environ[key]=f"http://127.0.0.1:{model.server_port}/"
    config={"enabled_providers":["fixture"], "model":"fixture/test", "small_model":"fixture/test",
            "provider":{"fixture":{"npm":"@ai-sdk/openai-compatible","name":"Local fixture",
                "options":{"baseURL":f"http://127.0.0.1:{model.server_port}/v1","apiKey":"unused"},
                "models":{"test":{"name":"Test","attachment":True,"modalities":{"input":["text","image"],"output":["text"]},
                                  "limit":{"context":8000,"output":512}}}}}}
    os.environ["OPENCODE_CONFIG_CONTENT"]=json.dumps(config)
    os.environ["LIGHTLINK_OPENCODE"]=str(binary)

    def cli(*args):
        proc = subprocess.run([str(binary),*args],cwd=root,input=b'',capture_output=True,timeout=50)
        if proc.returncode:
            raise RuntimeError("OpenCode test CLI failed",proc.returncode,proc.stderr[-400:])
        return proc.stdout.decode("utf8","replace")

    def wait_for(tid, expected):
        end=time.monotonic()+35
        while time.monotonic()<end:
            result=adapter.read(tid)
            if not result["busy"]:
                assert not result["error"], result["error"]
                if expected is not None:
                    assert result["messages"][-1]["text"]==expected, result["messages"][-1]["text"][:70]
                return
            time.sleep(.15)
        raise TimeoutError("reply")

    print("OpenCode",cli("--version").strip(),flush=True)
    assert str(home).lower() in cli("debug","paths").lower()
    with closing(LocalServer()) as server:
        adapter=OpenCode(root,server)
        assert not adapter.list_threads()["threads"]
        plan=next(a for a in adapter.api("/agent") if a["name"]=="plan")
        assert [r["action"] for r in plan["permission"] if r["permission"] in ("*","bash","edit")][-1]=="deny"
        print("PASS private server and restricted plan",flush=True)
        result=cli("run","--pure","--format","json","test-first")
        assert "OK-first" in result, result[-450:]
        tid=adapter.list_threads()["threads"][0]["id"]
        wait_for(tid,"OK-first")
        assert adapter.start(tid,"test-second")["id"]==tid
        wait_for(tid,"OK-second")
        assert "OK-second" in cli("export",tid)
        print("PASS CLI -> LightLink -> CLI same session",flush=True)
        new=adapter.start(None,"test-third")["id"]
        wait_for(new,"OK-third")
        assert new!=tid and "OK-third" in cli("export",new)
        assert "OK-fourth" in cli("run","--pure","--session",new,"--format","json","test-fourth")
        rows=adapter.read(new)["messages"]
        assert [row["text"] for row in rows]==["test-third","OK-third","test-fourth","OK-fourth"]
        assert rows[0]["turnId"]==rows[1]["turnId"]!=rows[2]["turnId"]==rows[3]["turnId"]
        print("PASS LightLink -> CLI -> LightLink new session",flush=True)
        from image_fixture import check_picture
        check_picture(adapter,model)

        tid=adapter.start(None,"fixture-question")["id"]
        end=time.monotonic()+15
        while adapter.busy and not adapter.question and time.monotonic()<end:
            time.sleep(.1)
        current=adapter.read(tid)
        assert current.get("question") and current.get("stopId"),current
        adapter.gate.stop(tid,current["stopId"])
        end=time.monotonic()+10
        while adapter.busy and time.monotonic()<end:
            time.sleep(.1)
        result=adapter.read(tid)
        assert not result["busy"] and "question" not in result and "stopId" not in result,result
        assert adapter.start(tid,"test-fifth")["id"]==tid
        wait_for(tid,"OK-fifth")
        print("PASS phone stop interrupts OpenCode question and releases the session",flush=True)

        for writable,values in [(False,[1,[0,1],"Green"]),(True,[None,None,None])]:
            adapter.gate=Gate(writable, timeout=20)
            tid=adapter.start(None,"fixture-question")["id"]
            end=time.monotonic()+15
            card=None
            while adapter.busy and not card and time.monotonic()<end:
                time.sleep(.15)
                card=adapter.read(tid).get("question")
            assert card,(adapter.errors,adapter.busy)
            assert card["questions"][1]["multiple"] and card["questions"][0]["descriptions"]==["Warm","Cool"]
            assert adapter.answer(dict(id=tid,questionId=card["id"],answers=values))["ok"]
            wait_for(tid,None)
            parts=[p for msg in adapter.api("/session/"+tid+"/message") for p in msg["parts"] if p.get("tool")=="question"]
            if any(values):
                assert parts[0]["state"]["metadata"]["answers"]==[["Blue"],["Red","Blue"],["Green"]]
            else:
                assert parts[0]["state"]["status"]=="error"
            assert "question" not in adapter.read(tid)
            print("PASS OpenCode questions",writable,values,flush=True)
        for action,choice in (("probe-command","reject"),("probe-command","once"),("file","reject"),("file","once")):
            model.release=threading.Event()
            tid=adapter.start(None,"fixture-permission "+action)["id"]
            end=time.monotonic()+15
            while adapter.busy and not adapter.gate.view(tid) and time.monotonic()<end:
                time.sleep(.1)
            pending=adapter.gate.view(tid)
            assert pending, (action,adapter.errors,adapter.api("/permission"))
            assert ("lightlink-check" if action=="probe-command" else "sample.txt") in pending["detail"]
            assert not (root/"sample.txt").exists()
            assert not any("activity" in r for r in adapter.read(tid)["messages"])
            expected=[] if choice=="reject" else [dict(files=int(action=="file"),commands=int(action!="file"))]
            adapter.gate.decide(tid,pending["id"],choice)
            try:
                if expected:
                    end=time.monotonic()+8
                    while time.monotonic()<end:
                        live=adapter.read(tid)
                        if live["busy"] and [r["activity"] for r in live["messages"] if "activity" in r]==expected:
                            break
                        time.sleep(.15)
                    else:
                        raise AssertionError("missing live counts")
            finally:
                model.release.set()
            wait_for(tid,"OK-fixture" if choice=="once" else None)
            assert (root/"sample.txt").exists()==(action=="file" and choice=="once")
            counts=[r["activity"] for r in adapter.read(tid)["messages"] if "activity" in r]
            assert counts==expected,(counts,expected)
            print("PASS OpenCode permission and activity",action,choice,flush=True)
        assert (root/"sample.txt").read_text().strip()=="approved"


    if "--wire" in sys.argv:
        from bridge import Projects, SecureHost, lan_ip
        from contextlib import ExitStack
        with ExitStack() as stack:
            registry=stack.enter_context(closing(Projects()))
            registry.add(root,engine="opencode")
            host=stack.enter_context(SecureHost(lan_ip(),0,registry))
            threading.Thread(target=host.serve_forever,daemon=True).start()
            stack.callback(host.shutdown)
            jdk=next(Path(".tools").glob("jdk-17*/bin"))
            cp=os.pathsep.join([".tools/json-test.jar",".tools/wire"])
            subprocess.run([jdk/"javac.exe","-encoding","UTF-8","-cp",cp,"-d",".tools/wire",
                            "tests/OpenCodeContract.java"],check=True)
            subprocess.run([jdk/"java.exe","-cp",cp,"local.lightlink.OpenCodeContract"],
                           input=host.payload+"\n",text=True,timeout=90,check=True)


if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp, ThreadingHTTPServer(("127.0.0.1",0), Model) as model:
        threading.Thread(target=model.serve_forever,daemon=True).start()
        try:
            check(Path(tmp),model)
        finally:
            model.shutdown()
