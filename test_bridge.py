import http.client
import unittest
from bridge import Bridge, SecureHost, Problem, Projects, codex_name
from dashboard import Dashboard
from pathlib import Path
import tempfile
from unittest.mock import patch
from sync_probe import Server
from contextlib import ExitStack
import hashlib
import ipaddress
import json
import os
import ssl
import threading
import time
import uuid
from types import SimpleNamespace
from cryptography.hazmat.primitives import serialization, hashes


class Local(unittest.TestCase):
    def setUp(self):
        self.bridge = Bridge(os.getcwd())
        self.addCleanup(self.bridge.close)
        self.host = h = SecureHost(ipaddress.ip_address("127.0.0.1"), 0, self.bridge)
        self.addCleanup(h.server_close)
        threading.Thread(target=h.serve_forever, daemon=True).start()
        self.addCleanup(h.shutdown)
        self.ctx = ssl.create_default_context(cadata=h.cert.public_bytes(serialization.Encoding.PEM).decode())
        self.code = h.code
        self.token = self.code

    def post(self, path, status=200, **data):
        if path=="send":
            data.setdefault("requestId",str(uuid.uuid4()))
        conn = http.client.HTTPSConnection("127.0.0.1",self.host.server_port,context=self.ctx,timeout=55)
        conn.connect()
        self.assertEqual(hashlib.sha256(conn.sock.getpeercert(True)).hexdigest(),self.host.payload.split("|")[3])
        try:
            conn.request("POST", "/"+path, json.dumps(data),{"Authorization":"Bearer "+self.token})
            response = conn.getresponse()
            obj = json.loads(response.read())
            self.assertEqual(response.status,status,obj.get("error"))
            return obj
        finally:
            conn.close()

    def test_auth(self):
        self.assertTrue(self.host.qr)
        self.post("list",401)
        self.token = "wrong"
        self.post("pair",401)
        self.token = self.code
        token = self.post("pair")["token"]
        self.post("pair",401)
        self.token = token
        self.post("read",400,id="bad")
        self.post("send",400,text="  ")
        self.post("other",404)

    def test_expiry(self):
        self.host.expiry = 0
        self.post("pair",401)

    def test_phone_questions(self):
        from phone_questions import Question
        from unittest.mock import Mock
        tid=str(uuid.uuid4())
        self.token=self.post("pair")["token"]
        key=self.post("status")["projects"][0]["id"]
        target=dict(projectId=key,id=tid)
        b=self.bridge
        b.busy=tid
        b.preview=Mock()
        b.preview.items.return_value=[]
        b.writer=Mock()
        q=Question(tid,"turn",b.gate,"item",[
            dict(id="one",question="Pick",options=[dict(label="Red"),dict(label="Blue")]),
            dict(id="two",question="Notes?",options=None),
            dict(id="three",question="Skip?",options=None)],rpc=45)
        b.questions[q.key]=q
        card=self.post("read",**target)["question"]
        self.assertEqual(card["questions"][0]["options"],["Red","Blue"])
        self.assertFalse(b.gate.writable)
        req=dict(**target,questionId=card["id"],answers=[1," Notes ",None])
        self.post("answer",409,**dict(req,id="other"))
        self.post("answer",409,**dict(req,questionId="stale"))
        for invalid in ([True,None,None],[2,None,None],[-1,None,None],["no",None,None],[1],[]):
            self.post("answer",400,**dict(req,answers=invalid))
        b.writer.send.assert_not_called()
        self.assertTrue(self.post("answer",**req)["ok"])
        b.writer.send.assert_called_once_with(dict(id=45,result={"answers":{
            "one":{"answers":["Blue"]},"two":{"answers":["Notes"]},"three":{"answers":[]}}}))
        self.post("answer",409,**req)
        self.assertNotIn("question",self.post("read",**target))

    def test_revoke_and_ignore_desktop_history(self):
        from phone_questions import Question
        tid=str(uuid.uuid4())
        self.token=self.post("pair")["token"]
        key=self.post("status")["projects"][0]["id"]
        target=dict(projectId=key,id=tid)
        b=self.bridge
        questions=[dict(title="Color",options=["red","blue"])]
        turn=dict(id="a",status="interrupted",items=[
            dict(type="agentMessage",id="b",text="Pick",delivery="async",questions=questions)])
        b.history=lambda _:dict(turns=[turn])
        self.assertNotIn("question",self.post("read",**target))
        q=Question(tid,"a",b.gate,"b",questions)
        b.questions[q.key]=q
        req=dict(**target,questionId=q.key,answers=[0])
        self.host.projects.set_visible(key,False)
        self.post("answer",403,**req)
        self.host.projects.set_visible(key,True)
        self.post("answer",409,**req)
        self.assertNotIn("question",self.post("read",**target))

    def test_projects(self):
        self.post("status",401)
        self.token=self.post("pair")["token"]
        first=self.post("status")["projects"][0]["id"]
        self.assertEqual(first,self.host.projects.add(self.bridge.root))
        with tempfile.TemporaryDirectory() as d:
            second=self.host.projects.add(d)
            self.assertEqual(len(self.post("status")["projects"]),2)
            for key in (first,second):
                with self.host.projects.access(key) as item:
                    item.query=lambda method, **kw: {"data":[
                        {"id":"visible","cwd":kw["cwd"],"updatedAt":10},
                        {"id":"hidden","cwd":str(Path(d).parent),"updatedAt":10}]}
                    result=self.post("list",projectId=key)
                    self.assertEqual(result["project"],codex_name(item.root))
                    self.assertEqual([t["id"] for t in result["threads"]],["visible"])
            self.bridge.query=lambda *a, **kw: {"thread":{"cwd":d}}
            self.post("read",403,projectId=first,id=str(uuid.uuid4()))
            self.post("send",403,projectId=first,id=str(uuid.uuid4()),text="probe")
            self.post("send",403,projectId=d,text="probe")
            with self.host.projects.access(second) as item:
                with self.assertRaises(Problem):
                    self.host.projects.remove(second)
                with patch.object(item,"start",return_value={"id":"ok"}) as start:
                    self.post("send",projectId=second,text="test")
                    start.assert_called_once_with(None,"test")
            self.host.projects.remove(second)
            self.post("list",403,projectId=second)
            self.assertEqual(self.post("status")["projects"][0]["id"],first)
        self.host.renew()
        self.post("status",401)

    def test_hidden_blocks_old_id_and_default(self):
        self.token=self.post("pair")["token"]
        key=self.post("status")["projects"][0]["id"]
        self.host.projects.set_visible(key, False)
        self.assertEqual(self.post("status")["projects"], [])
        self.assertFalse(self.host.dashboard_state()["projects"][0]["visible"])
        for route in ("list","read","send"):
            self.post(route,403,projectId=key)
            self.post(route,403)
        self.host.projects.set_visible(key, True)
        self.assertEqual(self.post("status")["projects"][0]["id"],key)

    def test_dashboard(self):
        with tempfile.TemporaryDirectory() as d:
            history=Path(d)/"history.json"
            panel=Dashboard(self.host,history=history)
            panel.add(d)
            self.assertEqual(len(panel.state()["projects"]),2)
            self.token=self.post("pair")["token"]
            self.assertEqual(panel.state()["presence"],"online")
            status=self.post("status",background=True)
            self.assertTrue(all("path" not in p for p in status["projects"]))
            self.assertEqual(panel.state()["presence"],"background")
            self.host.last_seen-=20
            self.assertEqual(panel.state()["presence"],"background")
            self.post("status")
            self.assertEqual(panel.state()["presence"],"online")
            self.host.last_seen-=20
            self.assertEqual(panel.state()["presence"],"offline")
            self.post("remove",404,id=status["projects"][1]["id"])
            panel.renew()
            self.assertEqual(panel.state()["presence"],"waiting")
            panel.remove(status["projects"][1]["id"])
            self.assertIn(d,Dashboard(self.host,history=history).state()["recent"])
            panel.add(d)
            self.assertEqual(len(panel.state()["projects"]),2)

    def test_phone_exit_and_reopen(self):
        self.post("status",401,offline=True)
        self.token=self.post("pair")["token"]
        self.post("status",presenceSeq=1,background=True)
        self.assertEqual(self.host.dashboard_state()["presence"],"background")
        self.post("status",presenceSeq=3,offline=True)
        seen=self.host.last_seen
        self.post("status",presenceSeq=2)
        self.post("status",presenceSeq=1,background=True)
        self.post("read",400,id="bad")
        self.assertEqual(self.host.last_seen,seen)
        self.assertEqual(self.host.dashboard_state()["presence"],"offline")
        self.assertTrue(self.host.dashboard_state()["paired"])
        self.post("status",presenceSeq=4)
        self.post("status",presenceSeq=3,offline=True)
        self.assertEqual(self.host.dashboard_state()["presence"],"online")
        self.host.last_seen-=61
        self.post("status",presenceSeq=1)
        self.assertEqual(self.host.dashboard_state()["presence"],"online")

    def test_project_label(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{"CODEX_HOME":d}):
            config=Path(d)/".codex-global-state.json"
            config.write_text(json.dumps({"local-projects":{"abc":{"rootPaths":[d],"name":"Desktop project"}}}))
            self.assertEqual(codex_name(Path(d)),"Desktop project")
            config.write_text("invalid")
            self.assertEqual(codex_name(Path(d)),Path(d).name)

    def test_scope(self):
        self.bridge.query = lambda *a, **kw: {"thread":{"cwd":str(self.bridge.root.parent)}}
        with self.assertRaises(Problem) as error:
            self.bridge.history(str(uuid.uuid4()))
        self.assertEqual(error.exception.status,403)

    def wait_turn(self, tid, project):
        deadline = time.monotonic()+100
        while time.monotonic()<deadline:
            history=self.post("read",id=tid,projectId=project)
            if not history["busy"]:
                self.assertFalse(history["error"],history["error"])
                return history["messages"][-1]["text"].strip()
            time.sleep(1)
        self.fail("Turn timeout")

    @unittest.skipUnless(os.getenv("LIVE_CODEX")=="yes","Needs signed-in Codex")
    def test_live(self):
        other_project=self.host.projects.add(Path.cwd()/"android")
        self.token = self.post("pair")["token"]
        primary=self.post("status")["projects"][0]["id"]
        self.assertIn("threads",self.post("list",projectId=primary))
        marker = "LAN-"+uuid.uuid4().hex[:8]
        tid = self.post("send",projectId=primary,text="Do not use tools. Reply only with "+marker)["id"]
        print("Test ID",tid,flush=True)
        self.assertEqual(self.wait_turn(tid,primary),marker)
        self.assertIn(tid,[t["id"] for t in self.post("list",projectId=primary)["threads"]])
        self.assertNotIn(tid,[t["id"] for t in self.post("list",projectId=other_project)["threads"]])
        self.post("read",403,projectId=other_project,id=tid)
        with ExitStack() as stack:
            other = Server(stack)
            other.call("thread/resume",threadId=tid,sandbox="read-only",approvalPolicy="never")
            self.assertIn("占用", self.post("send",409,projectId=primary,id=tid,text="Do not use tools. Reply only OK.")["error"])
        self.assertEqual(self.post("send",projectId=primary,id=tid,text="Repeat your previous answer followed by /2. Do not use tools.")["id"],tid)
        self.assertEqual(self.wait_turn(tid,primary),marker+"/2")


class PortableCache(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent/".tools" if Path(".tools").is_dir() else None)
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.exe = self.base/"便携 App"/"LightLink.exe"
        self.file = self.exe.parent/"data"/"projects.json"
        self.legacy = self.base/"profile"/"LightLink"/"projects.json"
        self.legacy.parent.mkdir(parents=True)
        self.project = self.base/"项目 A"
        self.project.mkdir()
        for setting in [patch.dict(os.environ,{"LOCALAPPDATA":str(self.base/"profile")}),
                        patch("dashboard.sys.frozen",True,create=True),
                        patch("dashboard.sys.executable",str(self.exe))]:
            setting.start()
            self.addCleanup(setting.stop)

    def launch(self, **kwargs):
        return Dashboard(SimpleNamespace(projects=Projects()), **kwargs)

    def test_restart_and_removal(self):
        app=self.launch()
        app.add(self.project)
        app.add(self.project)
        self.assertEqual(app.history,self.file)
        self.assertFalse(self.legacy.exists())
        self.assertEqual(json.loads(self.file.read_text("utf-8"))["shared"],[str(self.project)])
        reopened=self.launch()
        restored=reopened.host.projects.describe(local=True)
        self.assertEqual([p["path"] for p in restored],[str(self.project)])
        reopened.remove(restored[0]["id"])
        self.assertFalse(self.launch().host.projects.describe())
        self.assertIn(str(self.project),self.launch().recent)

    def test_opencode_and_codex_can_share_one_folder(self):
        app=self.launch()
        app.add(self.project)
        app.add(self.project,engine="opencode")
        entries=app.host.projects.describe()
        self.assertEqual([p["engine"] for p in entries],["codex","opencode"])
        app.set_visible(entries[1]["id"],False)
        records=json.loads(self.file.read_text("utf8"))
        self.assertEqual(records["shared"],[str(self.project)])
        self.assertEqual(records["opencode"],[{"path":str(self.project),"visible":False}])
        reopened=self.launch()
        visible=reopened.host.projects.describe()
        self.assertEqual([p["engine"] for p in visible],["codex"])
        key=reopened.host.projects.describe(local=True)[1]["id"]
        reopened.remove(key,forget=True)
        self.assertEqual(len(self.launch().host.projects.describe(local=True)),1)

    def test_codex_upload_migration_and_pairing(self):
        app=self.launch()
        app.add(self.project)
        key=app.host.projects.describe()[0]["id"]
        seed=app.host.projects.seed
        def reload():
            projects=Projects()
            projects.seed=seed
            self.addCleanup(projects.close)
            return Dashboard(SimpleNamespace(projects=projects))
        saved=json.loads(self.file.read_text("utf8"))
        saved.pop("uploadEnabled",None)
        saved["writeEnabled"]=[key]
        self.file.write_text(json.dumps(saved),"utf8")
        restored=reload()
        row=restored.host.projects.describe()[0]
        self.assertTrue(row["followsCodex"] and row["uploads"])
        self.assertFalse(row["downloads"])
        restored.save()
        saved=json.loads(self.file.read_text("utf8"))
        self.assertEqual(saved["uploadEnabled"],[key])
        self.assertEqual(saved["writeEnabled"],[])
        self.assertFalse(self.launch().host.projects.describe()[0]["uploads"])
        restored.set_downloads(key,True)
        restored.set_writable(key,False)
        row=reload().host.projects.describe()[0]
        self.assertTrue(row["downloads"] and row["followsCodex"])
        self.assertFalse(row["uploads"])
        restored.set_visible(key,False)
        restored.set_visible(key,True)
        row=reload().host.projects.describe()[0]
        self.assertTrue(row["followsCodex"])
        self.assertFalse(row["uploads"] or row["downloads"])

    def test_write_enabled_only_for_same_pair_and_engine(self):
        app=self.launch()
        app.add(self.project)
        app.add(self.project,engine="opencode")
        registry=app.host.projects
        selected=registry.describe()[1]["id"]
        app.set_writable(selected,True)
        self.assertFalse(any(p["writable"] for p in self.launch().host.projects.describe()))
        paired=Projects()
        paired.seed=registry.seed
        restored=Dashboard(SimpleNamespace(projects=paired))
        self.assertEqual([p["writable"] for p in paired.describe()],[False,True])
        restored.set_visible(selected,False)
        restored.set_visible(selected,True)
        self.assertFalse(paired.describe()[1]["writable"])
        self.assertEqual(json.loads(self.file.read_text("utf8"))["writeEnabled"],[])

    def test_portable_visibility(self):
        app=self.launch()
        app.add(self.project)
        app.add(self.base)
        app.set_visible(app.host.projects.describe()[0]["id"],False)
        self.assertEqual(json.loads(self.file.read_text("utf8"))["shared"],[str(self.base)])
        reopened=self.launch()
        local=reopened.host.projects.describe(local=True)
        self.assertEqual([r["visible"] for r in local],[False,True])
        self.assertEqual(len(reopened.host.projects.describe()),1)
        reopened.remove(local[0]["id"],forget=True)
        self.assertNotIn(str(self.project),self.launch().recent)
        self.assertEqual(len(self.launch().host.projects.describe(local=True)),1)

    def test_legacy_is_read_only(self):
        old=json.dumps([str(self.project)])
        self.legacy.write_text(old,"utf-8")
        app=self.launch()
        self.assertTrue(self.file.is_file())
        self.assertEqual(app.recent,[str(self.project)])
        self.assertFalse(app.host.projects.describe())
        app.add(self.project)
        self.assertEqual(self.legacy.read_text("utf-8"),old)
        self.assertEqual(len(self.launch().host.projects.describe()),1)

    def test_unavailable_folder_and_explicit_selection(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text(json.dumps({"shared":[str(self.base/"missing"),str(self.project)]}),"utf-8")
        self.assertEqual(len(self.launch().host.projects.describe()),1)
        self.launch(initial=[self.base])
        self.assertEqual(self.launch().host.projects.describe(local=True)[0]["path"],str(self.base))

    def test_no_appdata_fallback(self):
        self.file.parent.parent.mkdir()
        self.file.parent.write_text("blocked",encoding="utf-8")
        app=self.launch()
        app.add(self.project)
        self.assertTrue(app.warning)
        self.assertFalse(self.legacy.exists())

    def test_unavailable_preserved_across_saves(self):
        missing = str(self.base/"Removable")
        hidden = str(self.base/"Offline")
        self.file.parent.mkdir(parents=True)
        self.file.write_text(json.dumps({"shared":[missing],"hidden":[hidden]}),"utf-8")
        app = self.launch()
        app.add(self.project)
        self.assertEqual(len(app.host.projects.describe()),1)
        reopened = self.launch()
        self.assertEqual(reopened.unavailable,{missing:True,hidden:False})
        with self.assertRaises(FileNotFoundError):
            reopened.retry(missing)
        Path(hidden).mkdir()
        reopened.retry(hidden)
        self.assertEqual(len(reopened.host.projects.describe()),1)
        self.assertEqual(len(reopened.host.projects.describe(local=True)),2)
        reopened.forget_unavailable(missing)
        self.assertNotIn(missing,self.launch().unavailable)
        self.assertNotIn(missing,json.loads(self.file.read_text("utf-8"))["shared"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
