"""Offline protocol tests. No user projects, credentials or actual model calls."""
import ipaddress
import queue
import json
import tempfile
import threading
import time
from approvals import Gate, codex_decision
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch, Mock

from bridge import Projects, SecureHost, Problem, TurnPreview, chat_snapshot, public_history


class SyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.projects = Projects()
        self.addCleanup(self.projects.close)
        self.labels = patch("bridge.codex_name", side_effect=lambda path: path.name)
        self.labels.start()
        self.addCleanup(self.labels.stop)
        self.keys = []
        for i in range(3):
            path = self.root / str(i)
            path.mkdir()
            self.keys.append(self.projects.add(path))
        self.host = SecureHost(ipaddress.ip_address("127.0.0.1"), 0, self.projects)
        self.addCleanup(self.host.server_close)
        self.token = self.host.dispatch("/pair", "Bearer "+self.host.code, {})["token"]
        self.reader = patch("bridge.Server")
        self.server = self.reader.start()
        self.addCleanup(self.reader.stop)
        self.server.return_value.p.poll.return_value = None
        self.server.return_value.call.side_effect = self.fake_query

    def fake_query(self, method, **kw):
        self.assertEqual(method,"thread/list")
        return {"data":[{"id":"test", "cwd":kw["cwd"], "updatedAt":int(Path(kw["cwd"]).name),
                         "name":"title", "preview":"预览"*70},
                        {"id":"out of scope", "cwd":str(self.root), "updatedAt":7}]}

    def post(self, route, **data):
        return self.host.dispatch("/"+route,"Bearer "+self.token,data)

    def test_codex_uses_host_policy_for_start_resume_and_turn(self):
        key=self.keys[0]
        project=self.projects.items[key]
        tid=str(uuid.uuid4())
        project.history=Mock(return_value={"turns":[]})
        cwd=str(project.root)
        writer=self.server.return_value
        for resume,reviewer in ((False,"auto_review"),(True,"user")):
            self.projects.set_writable(key,resume)
            state=self.post("status")["projects"][0]
            self.assertTrue(state["followsCodex"])
            self.assertEqual(state["uploads"],resume)
            session=dict(cwd=cwd,thread={"id":tid},approvalsReviewer=reviewer,
                         approvalPolicy="on-request",sandbox=dict(type="workspaceWrite",
                         networkAccess=True,writableRoots=[cwd]))
            writer.call.reset_mock()
            writer.call.side_effect=[session, {"turn":{"id":"turn"}}, {}]
            writer.recv.return_value={"method":"turn/completed","params":{
                "threadId":tid,"turn":{"id":"turn","status":"completed"}}}
            result=self.post("send",projectId=key,id=tid if resume else None,
                             text="hello",requestId=str(uuid.uuid4()),writable=not resume,
                             sandbox="danger-full-access",approvalPolicy="never")
            self.assertEqual(result["id"],tid)
            for _ in range(100):
                if not project.busy:
                    break
                time.sleep(.01)
            self.assertFalse(project.busy)
            self.assertFalse(project.errors)
            start,turn,_=writer.call.call_args_list
            self.assertEqual(start.args,("thread/resume" if resume else "thread/start",))
            self.assertEqual(start.kwargs,dict(cwd=cwd,threadId=tid) if resume else dict(cwd=cwd))
            self.assertEqual(turn.kwargs,dict(threadId=tid,input=[dict(type="text",text="hello")]))

    def test_codex_checks_directory_and_revocation_before_sending(self):
        key=self.keys[0]
        self.projects.set_writable(key,True)
        project=self.projects.items[key]
        writer=self.server.return_value
        for cwd in (None,str(self.root),str(project.root)):
            if cwd==str(project.root):
                project.gate.cancel()
            writer.call.reset_mock()
            writer.call.side_effect=[dict(cwd=cwd,thread={"id":str(uuid.uuid4())})]
            with self.assertRaises(Problem) as failure:
                project.start(None,"hello")
            self.assertEqual(failure.exception.status,409)
            writer.call.assert_called_once_with("thread/start",cwd=str(project.root))
            self.assertFalse(project.busy)

    def test_phone_cannot_elevate_or_replay(self):
        key=self.keys[0]
        tid=str(uuid.uuid4())
        project=self.projects.items[key]
        project.start=Mock()
        with self.assertRaises(Problem):
            self.post("upload",projectId=key,name="a.txt",bytes="YQ==",offset=0,done=True,writable=True)
        self.assertFalse(project.gate.writable)
        with self.assertRaises(Problem):
            self.post("send",projectId=key,text="old client")
        project.start.assert_not_called()
        project.read=Mock(return_value={"busy":True,"messages":[]})
        gate=project.gate
        gate.timeout=2
        event=dict(id=9,method="item/commandExecution/requestApproval",
                   params=dict(threadId=tid,turnId="turn",command="echo test",cwd=str(project.root)))
        result=[]
        t=threading.Thread(target=lambda:result.append(codex_decision(gate,project.root,tid,"turn",event,{})))
        t.start()
        for _ in range(100):
            if gate.view(tid):
                break
            time.sleep(.01)
        req=self.post("read",projectId=key,id=tid)["approval"]
        self.assertEqual(req["detail"],"echo test")
        self.assertNotIn("echo test",str(self.post("status")))
        decision=dict(projectId=key,id=tid,approvalId=req["id"],decision="once")
        for bad in (dict(id="other"),dict(projectId=self.keys[1]),dict(approvalId="wrong"),dict(decision="always")):
            with self.assertRaises(Problem):
                self.post("approval",**dict(decision,**bad))
        self.assertTrue(self.post("approval",**decision)["ok"])
        t.join(1)
        self.assertEqual(result,[{"decision":"accept"}])
        with self.assertRaises(Problem):
            self.post("approval",**decision)

    def test_revoke_timeout_and_unsupported_requests(self):
        self.assertFalse(Gate(True,.01).ask("id","执行命令","echo check"))
        for action in ("hide","renew"):
            key=self.keys[0]
            self.projects.set_writable(key,True)
            gate=self.projects.items[key].gate
            self.assertFalse(gate.ask("id","执行命令","x"*24001))
            self.assertEqual(codex_decision(gate,self.root,"id","t",
                dict(method="item/commandExecution/requestApproval",
                     params=dict(threadId="id",turnId="other",command="echo test")),{}),{"decision":"decline"})
            self.assertEqual(codex_decision(gate,self.root,"id","t",
                dict(method="item/permissions/requestApproval"),{}),{"permissions":{},"scope":"turn"})
            result=[]
            worker=threading.Thread(target=lambda:result.append(gate.ask("id","执行命令","echo check")))
            worker.start()
            for _ in range(100):
                if gate.view("id"):
                    break
                time.sleep(.01)
            self.assertIsNotNone(gate.view("id"))
            if action=="renew":
                self.host.renew()
            else:
                self.projects.set_visible(key,False)
                self.projects.set_visible(key,True)
            worker.join(1)
            self.assertEqual(result,[False])
            self.assertFalse(self.projects.items[key].gate.writable)

    def test_opencode_isolation_and_visible_text(self):
        root = self.root/"0"
        key = self.projects.add(root,engine="opencode")
        self.assertNotEqual(key,self.keys[0])
        self.assertEqual(key,self.projects.add(root,engine="opencode"))
        self.assertEqual(self.post("status")["projects"][-1]["engine"],"opencode")
        bridge = self.projects.items[key]
        session = dict(id="ses_ok",title="Open",directory=str(root),time=dict(updated=4500))
        outside = dict(session,id="ses_bad",directory=str(self.root/"1"))
        def api(route, body=None, **query):
            if route=="/session":
                return [outside,session,dict(session,parentID="ses_first"),
                        dict(session,time=dict(updated=5000,archived=6000))]
            if route=="/session/status":return {}
            if route=="/session/ses_ok":return session
            if route=="/session/ses_bad":return outside
            if route=="/session/ses_ok/message" and body is None:
                return [
                    dict(info=dict(id="msg_1",role="user",summary={"title":"summary"}),
                         parts=[dict(type="text",text="hello"),dict(type="text",text="system",synthetic=True)]),
                    dict(info=dict(parentID="msg_1",role="assistant",finish="stop"),
                         parts=[dict(type="reasoning",text="hidden"),dict(type="tool",text="hidden"),
                                dict(type="text",text="OK")])]
            raise AssertionError(route)
        bridge.api=Mock(side_effect=api)
        mixed=self.post("inbox",projectIds=[self.keys[0],key])
        self.assertEqual([r["id"] for r in mixed["threads"]],["ses_ok","test"])
        self.assertEqual(mixed["threads"][0]["updated"],4)
        self.assertNotIn(str(root),str(mixed))
        rows=self.post("read",projectId=key,id="ses_ok")["messages"]
        self.assertEqual(rows,[dict(role="me",text="hello",turnId="msg_1"),
            dict(role="opencode",text="OK",turnId="msg_1",phase="final_answer")])
        for tid in ("ses_bad","ses_ok/../abort","invalid"):
            for route in ("read","send"):
                with self.assertRaises(Problem):
                    self.post(route,projectId=key,id=tid,text="no")
        self.projects.set_visible(key,False)
        with self.assertRaises(Problem):
            self.post("read",projectId=key,id="ses_ok")
        self.assertIn(self.keys[0],[p["id"] for p in self.post("status")["projects"]])

    def test_opencode_question_scope_and_replay(self):
        key=self.projects.add(self.root/"0",engine="opencode")
        project=self.projects.items[key]
        project.busy=tid="ses_test"
        option=dict(label="A",description="first")
        q=dict(question="Choose",options=[option,dict(label="B")],custom=False)
        pending=dict(id="que_1",sessionID=tid,questions=[q,dict(q,multiple=True,custom=True)])
        active=[dict(pending,sessionID="ses_other")]
        project.api=Mock(side_effect=lambda route,*a,**kw: active if route=="/question" else True)
        poll=lambda: project._poll_question(tid,project.gate,threading.Event())
        self.assertFalse(poll())
        active.append(pending)
        self.assertTrue(poll())
        card=project.question.public()
        self.assertTrue(poll())
        self.assertEqual(card,project.question.public())
        send=dict(projectId=key,id=tid,questionId=card["id"],answers=[1,[0,"other"]])
        for invalid in (dict(id="ses_other"),dict(questionId="invalid"),dict(answers=["text",0]),
                        dict(answers=[0,[0,0]]),dict(answers=[[0,1],0]),dict(answers=[True,1])):
            with self.assertRaises(Problem):
                self.post("answer",**dict(send,**invalid))
        self.assertTrue(self.post("answer",**send)["ok"])
        project.api.assert_called_with("/question/que_1/reply",dict(answers=[["B"],["A","other"]]),timeout=5)
        with self.assertRaises(Problem):
            self.post("answer",**send)
        poll()
        send["questionId"]=project.question.key
        active.pop()
        with self.assertRaises(Problem):
            self.post("answer",**send)
        active.append(pending)
        poll()
        project.question.end=0
        poll()
        project.api.assert_called_with("/question/que_1/reject",{},timeout=5)
        poll()
        send["questionId"]=project.question.key
        self.projects.set_visible(key,False)
        self.projects.set_visible(key,True)
        with self.assertRaises(Problem):
            self.post("answer",**send)

    def test_opencode_sync_failure_releases_project_without_replay(self):
        key=self.projects.add(self.root/"0",engine="opencode")
        project=self.projects.items[key]
        project.busy=tid="ses_test"
        stopped=threading.Event()
        project.api=Mock(side_effect=Problem(502,"timeout"))
        project._watch(tid,project.gate,stopped)
        self.assertTrue(stopped.is_set())
        self.assertIsNone(project.busy)
        self.assertIn("停止未确认",project.errors[tid])
        self.assertEqual([c.args[0] for c in project.api.call_args_list],["/question","/session/ses_test/abort"])

    def test_opencode_activity(self):
        from opencode_bridge import transcript
        def tool(key,name,**state):
            return dict(type="tool",tool=name,id=key,state={"status":"completed","output":"secret",**state})
        user=dict(info=dict(role="user",id="turn"),parts=[dict(type="text",text="hi")])
        run=tool("p1","bash",input=dict(command="secret"))
        step=dict(info=dict(role="assistant",parentID="turn"),parts=[
            run,run,tool("p2","edit",input=dict(filePath="a.txt")),tool("p3","write",input=dict(filePath="A.txt")),
            tool("p4","apply_patch",metadata=dict(files=[dict(filePath=r"C:\work\a.txt"),dict(relativePath="b.txt")])),
            tool("p5","powershell"),tool("p6","bash",status="error"),tool("p7","bash",status="running"),
            tool("p8","question"),tool("p9","write",status="error",input=dict(filePath="c.txt"))])
        final=dict(info=dict(role="assistant",parentID="turn"),parts=[dict(type="text",text="OK")])
        self.assertEqual(transcript([user,step],r"C:\work")[0]["activity"],dict(files=2,commands=2))
        rows=transcript([user,step,final,dict(user,info=dict(role="user",id="next"))],r"C:\work")
        self.assertEqual([r.get("activity") for r in rows],[None,dict(files=2,commands=2),None])
        self.assertNotIn("secret",str(rows))
        self.assertNotIn(".txt",str(rows))

    def test_opencode_read_race_and_preflight(self):
        key=self.projects.add(self.root/"1",engine="opencode")
        adapter=self.projects.items[key]
        session=dict(id="ses_id",directory=str(adapter.root))
        restricted=[dict(permission="*",pattern="*",action="deny")]
        rules=restricted+[dict(permission="edit",pattern="*",action="allow")]
        def api(route, body=None, **query):
            if route=="/agent":return [dict(name="plan",permission=rules)]
            if route=="/session/ses_id":return session
            if route=="/session/status":return {}
            if route=="/session/ses_id/message" and body is None:
                adapter.busy=None
                return [dict(info=dict(role="user",id="msg_1"),parts=[dict(type="text",text="hello")])]
            raise AssertionError(route)
        adapter.api=Mock(side_effect=api)
        adapter.busy="ses_id"
        self.assertTrue(self.post("read",projectId=key,id="ses_id")["busy"])
        with self.assertRaises(Problem):
            self.post("send",projectId=key,id="ses_id",text="no")
        rules.pop()
        session["permission"]=[dict(permission="bash",pattern="*",action="allow")]
        with self.assertRaises(Problem):
            self.post("send",projectId=key,id="ses_id",text="no")
        self.assertIsNone(adapter.busy)

    def test_shared_reader_and_version(self):
        self.assertEqual(self.post("status")["syncVersion"],1)
        result=self.post("inbox",projectIds=self.keys+self.keys)
        self.assertEqual(self.server.call_count,1)
        self.assertEqual(self.server.return_value.call.call_count,3)
        self.assertEqual([r["projectId"] for r in result["threads"]], self.keys[::-1])
        self.assertNotIn(str(self.root),str(result))
        v=result["version"]
        same=self.post("inbox",projectIds=self.keys,version=v)
        self.assertEqual(same,{"version":v,"unchanged":True})
        self.assertLess(len(json.dumps(same)),len(json.dumps(result))//5)
        self.projects.items[self.keys[0]].busy="test"
        self.assertTrue(self.post("inbox",projectIds=self.keys,version=v)["threads"][-1]["busy"])
        self.projects.remove(self.keys[1])
        self.assertEqual(len(self.post("list",projectId=self.keys[0])["threads"]),1)
        self.assertEqual(self.server.call_count,1)

    def test_reader_recovery(self):
        self.post("inbox",projectIds=self.keys)
        self.server.return_value.p.poll.side_effect=[1,None,None]
        self.assertEqual(len(self.post("inbox",projectIds=self.keys)["threads"]),3)
        self.assertEqual(self.server.call_count,2)

    def test_legacy_and_chat_changes(self):
        key=self.keys[0]
        b=self.projects.items[key]
        b.read=Mock(return_value={"busy":False,"error":"","messages":[{"role":"me","text":"同一条内容"}]})
        self.assertNotIn("version",self.post("read",projectId=key,id="t"))
        args=dict(projectId=key,id="t",version="")
        args["version"]=self.post("read",**args)["version"]
        self.assertTrue(self.post("read",**args)["unchanged"])
        b.read.return_value["error"]="回复中断"
        self.assertEqual(self.post("read",**args)["error"],"回复中断")

    def test_live_messages_only(self):
        p=TurnPreview("test","one",[],"你好")
        base=dict(threadId="test",turnId="one",itemId="agent")
        def event(method,**values):
            p.receive({"method":method,"params":dict(base,**values)})
        event("item/agentMessage/delta",threadId="other",delta="wrong")
        event("item/agentMessage/delta",turnId="other",delta="wrong")
        event("item/reasoning/textDelta",delta="private")
        event("item/completed",item={"id":"x","type":"commandExecution","text":"hidden"})
        prompt = dict(role="me", text="你好", turnId="one")
        self.assertEqual(p.items(),[prompt])
        event("item/started",item={"type":"agentMessage","id":"agent","phase":"partial_answer"})
        event("item/agentMessage/delta",delta="a")
        event("item/agentMessage/delta",delta="b")
        self.assertEqual(p.items()[-1],dict(role="codex", text="ab", turnId="one", phase="partial_answer"))
        event("item/completed",item={"type":"agentMessage","id":"agent","text":"final","phase":"final_answer"})
        self.assertEqual(p.items(),[prompt, dict(role="codex", text="final", turnId="one", phase="final_answer")])

    def test_activity_is_per_turn_private_and_incremental(self):
        preview=TurnPreview("test","T",[],"任务")
        def event(item,turn="T"):
            preview.receive(dict(method="item/completed",params=dict(threadId="test",turnId=turn,item=item)))
        reply=dict(type="agentMessage",id="reply",text="完成")
        command=dict(type="commandExecution",id="x",status="completed",command="hidden",aggregatedOutput="hidden")
        edit=dict(type="fileChange",id="e",status="completed",changes=[
            dict(path="hidden/A.java",diff="hidden"),dict(path="hidden/b.java")])
        event(command,"other")
        event(dict(edit,status="declined"))
        event(dict(command,status="failed",exitCode=None))
        self.assertNotIn("activity",preview.items()[0])
        event(command)
        self.assertEqual(preview.items()[0]["activity"],dict(files=0,commands=1))
        event(reply)
        first=chat_snapshot(dict(messages=preview.items()),dict(version="",prefix=""))
        event(command)
        event(edit)
        more=dict(edit,id="f",changes=[dict(path=r"hidden\.\a.java")])
        event(more)
        failed=dict(command,id="y",status="failed",exitCode=1)
        event(failed)
        rows=preview.items()
        self.assertNotIn("activity",rows[0])
        self.assertEqual(rows[-1]["activity"],dict(files=2,commands=2))
        self.assertNotIn("hidden",json.dumps(rows))
        delta=chat_snapshot(dict(messages=rows),first)
        self.assertEqual(delta["lastMessage"],rows[-1])
        history=public_history(dict(turns=[
            dict(id="T",items=[dict(type="userMessage",text="任务"),command,command,edit,more,failed,reply]),
            dict(id="U",items=[reply])]))
        self.assertEqual(history[:-1],rows)
        self.assertNotIn("activity",history[-1])

    def test_public_history_preserves_turns(self):
        key = self.keys[0]
        bridge = self.projects.items[key]
        bridge.history = Mock(return_value={"turns": [
            dict(id="a", items=[dict(type="userMessage", content=[dict(text="任务")]),
                dict(type="reasoning", text="private"), dict(type="commandExecution", text="hidden"),
                dict(type="agentMessage", phase="commentary", text="检查", extra="hidden"),
                dict(type="agentMessage", phase="final_answer", text="**完成**")]),
            dict(id="b", items=[dict(type="agentMessage", text="下一轮", phase="unknown")])]})
        rows = self.post("read", projectId=key, id=str(uuid.uuid4()))["messages"]
        self.assertEqual(rows, [
            dict(turnId="a", role="me", text="任务"),
            dict(turnId="a", role="codex", text="检查", phase="commentary"),
            dict(turnId="a", role="codex", text="**完成**", phase="final_answer"),
            dict(turnId="b", role="codex", text="下一轮")])

    def test_live_cycle(self):
        tid=str(uuid.uuid4())
        key=self.keys[0]
        writer=self.server.return_value
        def call(method,**kw):
            if method=="thread/start":return {"thread":{"id":tid},"cwd":kw["cwd"]}
            if method=="turn/start":return {"turn":{"id":"T"}}
            if method=="thread/unsubscribe":return {}
            raise AssertionError(method)
        writer.call.side_effect=call
        events=queue.Queue()
        arrived=threading.Event()
        def recv(_):
            if events.empty():arrived.set()
            return events.get(timeout=3)
        writer.recv.side_effect=recv
        events.put({"method":"item/agentMessage/delta","params":dict(threadId=tid,turnId="T",itemId="x",delta="partial")})
        b=self.projects.items[key]
        worker=threading.Thread
        threads=[]
        def capture(*args,**kwargs):
            threads.append(worker(*args,**kwargs))
            return threads[-1]
        with patch("bridge.threading.Thread",side_effect=capture):
            self.assertEqual(self.post("send",projectId=key,text="hello",requestId=str(uuid.uuid4()))["id"],tid)
            self.assertTrue(arrived.wait(2))
            live=self.post("read",projectId=key,id=tid)
            self.assertTrue(live["busy"])
            self.assertEqual(live["messages"][-1]["text"],"partial")
            self.post("status",background=True)
            self.host.last_seen=time.monotonic()-120
            self.assertEqual(self.host.dashboard_state()["presence"],"offline")
            self.post("status",offline=True)
            self.assertEqual(self.host.dashboard_state()["presence"],"offline")
            self.assertEqual(b.busy,tid)
            self.assertFalse(b.released.is_set())
            writer.send.assert_not_called()
            events.put({"method":"turn/completed","params":{"threadId":tid,"turn":{"id":"T","status":"completed"}}})
        # Wait for the worker to release the writer before checking the canonical transcript.
        threads[-1].join(2)
        self.assertFalse(threads[-1].is_alive())
        self.assertTrue(b.released.is_set())
        writer.call.assert_called_with("thread/unsubscribe",threadId=tid)
        writer.send.assert_not_called()
        self.assertIsNone(b.preview)
        b.history=Mock(return_value={"turns":[{"items":[{"type":"agentMessage","text":"canonical"}]}]})
        final=self.post("read",projectId=key,id=tid)
        self.assertFalse(final["busy"])
        self.assertEqual(final["messages"][-1]["text"],"canonical")

    def test_phone_stop_is_bound_to_one_turn_and_releases_after_cleanup(self):
        key=self.keys[0]
        b=self.projects.items[key]
        writer=self.server.return_value
        tid=str(uuid.uuid4())
        b.history=Mock(return_value={"turns":[]})
        waiting=threading.Event()
        cleaning=threading.Event()
        release=threading.Event()
        self.addCleanup(release.set)
        def cleanup():
            cleaning.set()
            release.wait(3)
        def connect(stack,**kwargs):
            stack.callback(cleanup)
            return writer
        self.server.side_effect=connect
        writer.call.side_effect=[dict(thread={"id":tid},cwd=str(b.root)),dict(turn={"id":"T"}),{}]
        def recv(deadline):
            if not writer.send.called:
                waiting.set()
                b.gate.ask(tid,"执行命令","echo test")
                raise queue.Empty
            return dict(method="turn/completed",params=dict(threadId=tid,turn=dict(id="T",status="interrupted")))
        writer.recv.side_effect=recv
        b.gate.timeout=3
        b.start(None,"test")
        self.assertTrue(waiting.wait(1))
        for _ in range(100):
            if b.gate.view(tid):
                break
            time.sleep(.01)
        chat=self.post("read",projectId=key,id=tid,version="")
        self.assertIn("approval",chat)
        stop=dict(projectId=key,id=tid,stopId=chat["stopId"])
        for bad in (dict(projectId=self.keys[1]),dict(id="other"),dict(stopId=None),dict(stopId="expired")):
            with self.assertRaises(Problem):
                self.post("stop",**dict(stop,**bad))
        self.assertTrue(self.post("stop",**stop)["ok"])
        self.assertTrue(cleaning.wait(1))
        pending=self.post("read",projectId=key,id=tid,version=chat["version"])
        self.assertTrue(pending["stopping"] and pending["busy"])
        self.assertNotIn("approval",pending)
        with self.assertRaises(Problem):
            self.post("stop",**stop)
        writer.send.assert_called_once_with(dict(id="shutdown",method="turn/interrupt",
                                                 params=dict(threadId=tid,turnId="T")))
        release.set()
        self.assertTrue(b.released.wait(2))
        self.assertFalse(b.gate.cancelled or b.closing.is_set())
        self.assertNotIn("stopId",self.post("read",projectId=key,id=tid))
        b.gate.begin_turn(tid)
        with self.assertRaises(Problem):
            self.post("stop",**stop)
        self.assertFalse(b.gate.stopping)
        b.gate.end_turn()

    def test_exit_interrupts_only_owned_turn_and_waits_for_release(self):
        b=self.projects.items[self.keys[0]]
        writer=self.server.return_value
        tid=str(uuid.uuid4())
        closed=threading.Event()
        def connect(stack,**kwargs):
            stack.callback(closed.set)
            return writer
        self.server.side_effect=connect
        writer.call.side_effect=[dict(thread={"id":tid},cwd=str(b.root)),dict(turn={"id":"T"}),{}]
        def recv(deadline):
            if not writer.send.called:
                b.closing.wait(2)
                raise queue.Empty
            return dict(method="turn/completed",params=dict(threadId=tid,turn=dict(id="T",status="interrupted")))
        writer.recv.side_effect=recv
        b.start(None,"test")
        self.host.server_close()
        self.projects.close()
        writer.send.assert_called_once_with(dict(id="shutdown",method="turn/interrupt",
                                                 params=dict(threadId=tid,turnId="T")))
        writer.call.assert_called_with("thread/unsubscribe",threadId=tid)
        writer.terminate.assert_not_called()
        self.assertTrue(closed.is_set() and b.released.is_set())
        self.assertIsNone(b.busy)
        self.assertIsNone(b.writer)
        with self.assertRaises(Problem):
            b.start(None,"late request")
        self.server.assert_called_once()

    def test_exit_while_acquiring_writer_prevents_turn_start(self):
        b=self.projects.items[self.keys[0]]
        writer=self.server.return_value
        def starting(method,**kwargs):
            self.assertTrue(self.projects.describe(local=True)[0]["busy"])
            b.request_close()
            return dict(thread={"id":str(uuid.uuid4())},cwd=str(b.root))
        writer.call.side_effect=starting
        with self.assertRaises(Problem):
            b.start(None,"test")
        writer.call.assert_called_once_with("thread/start",cwd=str(b.root))
        self.assertTrue(b.released.is_set())
        self.assertFalse(b.busy)

    def test_exit_reaps_unresponsive_writer_without_touching_reader(self):
        b=self.projects.items[self.keys[0]]
        writer=self.server.return_value
        tid=str(uuid.uuid4())
        writer.call.side_effect=[dict(thread={"id":tid},cwd=str(b.root)),dict(turn={"id":"T"})]
        blocked=threading.Event()
        stopped=threading.Event()
        def recv(deadline):
            blocked.set()
            stopped.wait(4)
            raise RuntimeError("server exited")
        writer.recv.side_effect=recv
        writer.terminate.side_effect=stopped.set
        b.start(None,"test")
        self.assertTrue(blocked.wait(2))
        wait=b.released.wait
        with patch.object(b.released,"wait",side_effect=lambda seconds:wait(0 if seconds==5 else seconds)):
            b.close()
        writer.terminate.assert_called_once_with()
        self.assertTrue(b.released.is_set())
        self.assertIsNone(b.busy)
        self.assertFalse(b.reader.closed)

    def test_last_message_delta(self):
        data={"version":"","prefix":""}
        payload={"messages":[{"text":"old"},{"text":"a"}],"busy":True}
        first=chat_snapshot(payload,data)
        data.update(version=first["version"],prefix=first["prefix"])
        self.assertTrue(chat_snapshot(payload,data)["unchanged"])
        payload["messages"][-1]["text"]="ab"
        delta=chat_snapshot(payload,data)
        self.assertNotIn("messages",delta)
        self.assertEqual(delta["lastMessage"]["text"],"ab")
        payload["messages"][0]["text"]="different"
        self.assertIn("messages",chat_snapshot(payload,data))

    def test_partial_results_and_hidden_project(self):
        first,second,third=self.keys
        self.projects.items[second].list_threads=Mock(side_effect=RuntimeError("offline"))
        self.projects.set_visible(third,False)
        result=self.post("inbox",projectIds=self.keys)
        self.assertEqual(result["failed"],2)
        self.assertEqual([row["projectId"] for row in result["threads"]],[first])
        with self.assertRaises(Problem) as exc:
            self.post("inbox",projectIds=[third])
        self.assertEqual(exc.exception.status,403)
        for bad in (None, [],"no", [1], [{}]):
            with self.assertRaises(Problem):
                self.post("inbox",projectIds=bad)

    def test_hide_during_inbox(self):
        def hide():
            self.projects.set_visible(self.keys[0],False)
            return {"threads":[]}
        self.projects.items[self.keys[2]].list_threads=hide
        result=self.post("inbox",projectIds=self.keys)
        self.assertEqual([r["projectId"] for r in result["threads"]],[self.keys[1]])

    def test_hide_during_chat(self):
        key=self.keys[0]
        def read(_):
            self.projects.set_visible(key,False)
            return {"messages":[{"text":"not shared"}]}
        self.projects.items[key].read=read
        with self.assertRaises(Problem) as exc:
            self.post("read",projectId=key,id="x")
        self.assertEqual(exc.exception.status,403)

    def test_renew_during_inbox(self):
        def renew():
            self.host.renew()
            return {"threads":[]}
        self.projects.items[self.keys[2]].list_threads=renew
        with self.assertRaises(Problem) as exc:
            self.post("inbox",projectIds=self.keys)
        self.assertEqual(exc.exception.status,401)

    def test_send_replay_and_pair_reset(self):
        key=self.keys[0]
        args=dict(projectId=key,requestId=str(uuid.uuid4()))
        b=self.projects.items[key]
        b.start=Mock(return_value={"id":"new"})
        for _ in range(2):
            self.assertEqual(self.post("send",text="个别消息示例",**args),{"id":"new"})
        self.assertEqual(self.post("status",**args)["receipt"],{"state":"sent","id":"new"})
        self.assertNotIn("个别消息示例",str(self.host.receipts.entries))
        with self.assertRaises(Problem):
            self.post("send",text="different",**args)
        b.start.assert_called_once_with(None,"个别消息示例")
        self.assertEqual(self.post("status",projectId=self.keys[1],requestId=args["requestId"])["receipt"]["state"],"unknown")
        self.projects.set_visible(key,False)
        self.assertNotIn("receipt",self.post("status",**args))
        self.projects.set_visible(key,True)
        self.host.renew()
        self.token=self.host.dispatch("/pair","Bearer "+self.host.code,{})["token"]
        self.assertEqual(self.post("status",**args)["receipt"]["state"],"unknown")

    def test_duplicate_while_sending(self):
        key=self.keys[0]
        args=dict(projectId=key,requestId=str(uuid.uuid4()))
        started=threading.Event()
        release=threading.Event()
        def start(*_):
            started.set()
            release.wait(4)
            return {"id":"first"}
        self.projects.items[key].start=Mock(side_effect=start)
        thread=threading.Thread(target=self.post,args=("send",),kwargs=dict(args,text="hello"))
        thread.start()
        try:
            self.assertTrue(started.wait(2))
            self.assertEqual(self.post("status",**args)["receipt"]["state"],"pending")
            with self.assertRaises(Problem):
                self.post("send",text="hello",**args)
        finally:
            release.set()
            thread.join(3)
        self.assertEqual(self.post("status",**args)["receipt"]["state"],"sent")
        self.assertEqual(self.projects.items[key].start.call_count,1)

    def test_ambiguous_failure_is_not_replayed(self):
        key=self.keys[0]
        args=dict(projectId=key,requestId=str(uuid.uuid4()))
        b=self.projects.items[key]
        b.start=Mock(side_effect=OSError())
        with self.assertRaises(OSError):
            self.post("send",text="hello",**args)
        self.assertEqual(self.post("status",**args)["receipt"]["state"],"unknown")
        with self.assertRaises(Problem):
            self.post("send",text="hello",**args)
        b.start.assert_called_once()
        b.start.side_effect=Problem(409,"busy")
        args["requestId"]=str(uuid.uuid4())
        with self.assertRaises(Problem):
            self.post("send",text="hello",**args)
        self.assertEqual(self.post("status",**args)["receipt"]["state"],"rejected")

    def test_receipt_validation_and_bound(self):
        key=self.keys[0]
        self.projects.items[key].start=Mock(return_value={"id":"sample"})
        for rid in (None,"",[],42,"bad"):
            with self.assertRaises(Problem):
                self.post("send",projectId=key,requestId=rid,text="sample")
        for _ in range(140):
            self.post("send",projectId=key,requestId=str(uuid.uuid4()),text="sample")
        self.assertEqual(len(self.host.receipts.entries),128)
