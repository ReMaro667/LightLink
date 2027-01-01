"""Exercise native async questions with the installed App Server and a loopback model."""
import json
import os
import tempfile
import threading
import time
from contextlib import closing
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from codex_approval import Fixture
from bridge import Bridge, Problem


def wait(until):
    end=time.monotonic()+20
    while time.monotonic()<end:
        if until():
            return
        time.sleep(.04)
    raise AssertionError("Timeout waiting for App Server")


def run(tmp, model):
    root=tmp/"work"
    root.mkdir()
    home=tmp/"profile"
    home.mkdir()
    (home/"config.toml").write_text(f"""
model = "gpt-6.3-astra"
model_provider = "fixture"
[model_providers.fixture]
name = "Local fixture"
base_url = "http://127.0.0.1:{model.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
""","utf8")
    model.question=True
    with patch.dict(os.environ,{"CODEX_HOME":str(home)}),closing(Bridge(root)) as b:
        for key in ("OPENAI_API_KEY","CODEX_API_KEY","OPENAI_BASE_URL"):
            os.environ.pop(key,None)
        from image_fixture import check_picture
        model.issue=model.question=False
        check_picture(b,model)
        model.question=True
        for live in (True,False):
            model.issue=True
            model.inputs=[]
            model.release=threading.Event()
            if not live:
                model.release.set()
            tid=b.start(None,"Ask for a color.")["id"]
            wait(lambda:bool(b.questions) if live else not b.busy)
            current=b.read(tid)
            card=current.get("question")
            assert card and card["questions"][0]["options"]==["Blue","Orange"],(b.errors,b.busy)
            assert not any("Choose color" in row["text"] for row in current["messages"])
            data=dict(id=tid,questionId=card["id"],answers=[1,"Large"])
            assert b.answer(data)["ok"]
            model.release.set()
            wait(lambda:not b.busy)
            assert not b.errors and "question" not in b.read(tid)
            assert "Orange" in json.dumps(model.inputs) and "Large" in json.dumps(model.inputs)
            assert len(b.history(tid)["turns"])==(1 if live else 2)
            try:
                b.answer(data)
                raise AssertionError("duplicate accepted")
            except Problem as exc:
                assert exc.status==409
            print("PASS Codex", "in-turn answer" if live else "released writer and same-thread continuation")


if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir=".tools") as tmp,ThreadingHTTPServer(("127.0.0.1",0),Fixture) as model:
        threading.Thread(target=model.serve_forever,daemon=True).start()
        try:
            run(Path(tmp).resolve(),model)
        finally:
            model.shutdown()
