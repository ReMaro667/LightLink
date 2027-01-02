import base64
import ipaddress
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

from attachments import BLOCK, Images, linked_files, prepare
from bridge import Projects, SecureHost, Problem, public_history
from dashboard import Dashboard
from opencode_bridge import transcript


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=".tools")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.projects = Projects()
        self.addCleanup(self.projects.close)
        with patch("bridge.codex_name",return_value="fixture"):
            self.key = self.projects.add(self.root)
        self.project = self.projects.items[self.key]
        self.server = SecureHost(ipaddress.ip_address("127.0.0.1"),0,self.projects)
        self.addCleanup(self.server.server_close)
        self.auth = "Bearer "+self.server.dispatch("/pair","Bearer "+self.server.code,{})["token"]

    def post(self,route,**kwargs):
        return self.server.dispatch("/"+route,self.auth,dict(projectId=self.key,**kwargs))

    def upload(self,name,raw,**kwargs):
        return self.post("upload",name=name,bytes=base64.urlsafe_b64encode(raw).decode(),
                         offset=0,done=True,**kwargs)["upload"]

    def test_readonly_picture_history(self):
        raw=b"\x89PNG\r\n\x1a\n"+b"x"*1234
        token=self.upload("图.png",raw,image=True)
        self.project.start=Mock(return_value={"id":"fixture"})
        self.post("send",uploads=[token],requestId=str(uuid.uuid4()),text="")
        text,pictures=prepare(self.root,self.project.gate,"hi",self.project.start.call_args.kwargs["files"])
        url=pictures[0]["url"]
        codex=public_history(dict(turns=[dict(items=[dict(type="userMessage",content=[
            dict(type="image",url=url),dict(type="localImage",path="private"),dict(type="image",url="https://invalid")])])]),
            images=self.project.images)
        other=transcript([dict(info=dict(role="user"),parts=pictures)],images=Images())
        self.assertEqual(codex,other)
        self.assertNotIn("base64",str(codex))
        self.assertEqual(len(codex[0]["attachments"]),1)
        result=self.post("download",offset=0,**codex[0]["attachments"][0])
        self.assertEqual(base64.b64decode(result["bytes"]),raw)
        self.assertEqual(list(self.root.iterdir()),[])
        with self.assertRaises(Problem):
            self.upload("secret.txt",b"value")
        with self.assertRaises(Problem):
            self.upload("fake.png",b"plain",image=True)

    def test_codex_upload_revocation_does_not_reset_chat(self):
        gate=self.project.gate
        self.projects.set_writable(self.key,True)
        token=self.upload("sample.txt",b"sample")
        picture=self.upload("pic.png",b"\x89PNG\r\n\x1a\n"+b"x"*100,image=True)
        self.projects.set_writable(self.key,False)
        self.projects.set_writable(self.key,True)
        self.assertIs(self.project.gate,gate)
        self.assertFalse(gate.cancelled)
        self.assertTrue(gate.can_review)
        with self.assertRaises(Problem):
            self.server.receipts.uploads.take(self.project,[token])
        self.assertTrue(self.server.receipts.uploads.take(self.project,[picture])[0]["image"])

    def test_upload_binding_replay_and_links(self):
        self.projects.set_writable(self.key,True)
        for name in ["a/b",r"..\x","a:b","NUL.txt",".env","x.","a\0b","x.key"]:
            with self.assertRaises(Problem):
                self.upload(name,b"x")
        pending=self.post("upload",name="报告.txt",bytes="YQ==",offset=0)
        with self.assertRaises(Problem):
            self.post("upload",upload=pending["upload"],bytes="Yg==",offset=4,done=True)
        token=self.post("upload",upload=pending["upload"],bytes="Yg==",offset=1,done=True)["upload"]
        self.assertEqual(list(self.root.iterdir()),[])
        other=self.projects.add(self.root,engine="opencode",writable=True)
        with self.assertRaises(Problem):
            self.server.receipts.uploads.take(self.projects.items[other],[token])
        def start(tid,text,files):
            prompt,_=prepare(self.root,self.project.gate,text,files)
            self.assertEqual((self.root/list(linked_files(self.root,prompt))[0]["path"]).read_bytes(),b"ab")
            return dict(id="ok")
        self.project.start=Mock(side_effect=start)
        data=dict(text="附件",uploads=[token],requestId=str(uuid.uuid4()),writable=True)
        self.assertEqual(self.post("send",**data),self.post("send",**data))
        self.project.start.assert_called_once()
        with self.assertRaises(Problem):
            self.post("send",**dict(data,uploads=["other"]))
        file=next(self.root.glob("LightLink-*/*.txt"))
        self.project.read=Mock(return_value=dict(messages=[dict(role="codex",text=f"[下载]({file}) [远程](https://example.com)")]))
        self.assertNotIn("attachments",self.post("read")["messages"][0])
        self.projects.set_downloads(self.key,True)
        self.assertEqual(self.post("read")["messages"][0]["attachments"],[
            dict(name=file.name,path=file.relative_to(self.root).as_posix())])

    def test_download_permissions_and_changes(self):
        path=self.root/"test.txt"
        path.write_bytes(b"1"*(BLOCK+1))
        (self.root/".env").write_bytes(b"x")
        with self.assertRaises(Problem):
            self.post("files",offset=0)
        self.projects.set_downloads(self.key,True)
        self.assertEqual(len(self.post("files",offset=0)["files"]),1)
        for name in ["../test.txt",r"..\test.txt",str(path),".env","test.txt:foo","//server/share"]:
            with self.assertRaises(Problem):
                self.post("download",path=name,offset=0)
        first=self.post("download",path=path.name,offset=0)
        second=dict(path=path.name,offset=BLOCK,version=first["version"])
        self.assertEqual(self.post("download",**second)["bytes"],"MQ==")
        path.write_bytes(b"a"*(BLOCK+2))
        with self.assertRaises(Problem):
            self.post("download",**second)
        (self.root/"alias").hardlink_to(path)
        with self.assertRaises(Problem):
            self.post("download",path="alias",offset=0)
        self.projects.set_visible(self.key,False)
        self.projects.set_visible(self.key,True)
        with self.assertRaises(Problem):
            self.post("files",offset=0)

    def test_download_grant_bound_to_pairing(self):
        config=self.root/"projects.json"
        panel=Dashboard(self.server,history=config)
        panel.set_downloads(self.key,True)
        self.projects.set_downloads(self.key,False)
        Dashboard(self.server,history=config)
        self.assertTrue(self.project.downloads)
        self.server.renew()
        self.assertFalse(self.project.downloads)
        with self.assertRaises(Problem):
            self.post("files",offset=0)
