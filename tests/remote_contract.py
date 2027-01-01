"""Run with PYTHONPATH=. after the PC and Android contract suite. No cloud account."""
from contextlib import ExitStack
from pathlib import Path
import ipaddress
import argparse
import json
import logging
import secrets
import ssl
import subprocess
import tempfile
import threading
import time
import uuid
from unittest.mock import Mock, patch

import bridge
from pairing import Pairing
from relay_client import configuration, connect


def run(tmp, stack, setup_path=None):
    logging.basicConfig(level=logging.INFO)
    jdk=next(Path(".tools").glob("jdk-17*/bin"))
    subprocess.run([jdk/"javac.exe","-encoding","UTF-8","-cp",r".tools\json-test.jar;.tools\wire",
                    "-d",r".tools\wire","tests/RemoteContract.java"],check=True)
    pc=bridge.lan_ip()
    assert pc and any(pc in net for net in bridge.PRIVATE)
    if setup_path is not None:
        config=configuration(**Pairing(setup_path).load())
        assert "pin" in config["phone"]
    else:
        _,_,tls=bridge.tls_context(ipaddress.ip_address("127.0.0.1"))
        pem=tmp/"local.pem"
        pem.write_text(tls["cert"],"ascii")
        ctx=ssl.create_default_context(cadata=tls["cert"])
        secret=secrets.token_urlsafe(32)
        node=stack.enter_context(subprocess.Popen(["node","tests/dev-relay.cjs"],stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE,text=True,encoding="utf-8"))
        stack.callback(node.stdin.close)
        node.stdin.write(json.dumps(dict(tls,secret=secret))+"\n")
        node.stdin.flush()
        origin=node.stdout.readline().strip()
        assert origin.startswith("https://127.0.0.1:"),origin
        config=configuration("https://relay.example.org",secret)
        def local_connect(url,**kwargs):
            assert url=="wss://relay.example.org/host"
            kwargs["ssl"]=ctx
            return connect("wss"+origin[5:]+"/host",**kwargs)
        stack.enter_context(patch("relay_client.connect",local_connect))
    stack.enter_context(patch("bridge.codex_name",return_value="Test"))
    store=Pairing(tmp/"test.bin")
    with bridge.SecureHost(pc,0,bridge.Projects(),store=store) as first:
        project=first.projects.add(tmp)
        token=first.dispatch("/pair","Bearer "+first.code,{})["token"]
        saved=first.payload.rsplit("|",1)[0]+"|"+token
        first.projects.close()
    host=stack.enter_context(bridge.SecureHost(pc,0,bridge.Projects(),store=store))
    assert host.projects.add(tmp)==project
    assert host.payload.rsplit("|",1)[0]==saved.rsplit("|",1)[0]
    item=host.projects.items[project]
    host.projects.set_writable(project,True)
    tid=str(uuid.uuid4())
    answered=[]
    def start(*_):
        threading.Thread(target=lambda:answered.append(item.gate.ask(tid,"执行命令","echo relay")),daemon=True).start()
        for _ in range(100):
            if item.gate.view(tid):
                return {"id":tid}
            time.sleep(.01)
        raise AssertionError("no approval")
    item.start=Mock(side_effect=start)
    turn=dict(id="fixture",status="inProgress",items=[
        dict(type="userMessage",content=[dict(text="pick one")]),
        dict(type="agentMessage",delivery="async",id="q",text="pick",questions=[dict(title="Color",options=["red","blue"])])])
    item.history=lambda _:dict(turns=[turn])
    actual_read=item.read
    item.read=lambda thread: ({"messages":[{"role":"codex","text":"ok"}]} if item.gate.view(tid) else actual_read(thread))
    def select(card,choices):
        assert choices==[1]
        answer=dict(questionItemId=json.dumps(["request_user_input_async","q",0]),question="Color",answer="blue")
        text="<send_user_message_question_reply>"+json.dumps([answer])+"</send_user_message_question_reply>"
        turn["items"].append(dict(type="userMessage",content=[dict(text=text)]))
        return "sent"
    selected=stack.enter_context(patch("desktop_questions.run_card",side_effect=select))
    stack.callback(host.projects.close)
    threading.Thread(target=host.serve_forever,daemon=True).start()
    stack.callback(host.shutdown)
    host.configure(config)
    until=time.monotonic()+20
    while host.relay.status!="就绪" and time.monotonic()<until:
        time.sleep(.1)
    assert host.relay.status=="就绪"
    data={"saved":saved}
    if setup_path is None:
        data.update(worker=origin,pem=str(pem))
    else:
        old_phone=host.dispatch("/status","Bearer "+token,{})
        assert old_phone["remote"] is None and old_phone["projects"]
        print("PASS legacy Android still uses LAN without unsupported IP settings")
    original_dispatch=host.dispatch
    heartbeats=[]
    def observe(route,auth,payload,*,relay=None):
        if route=="/status":
            heartbeats.append((relay is not None, payload.get("background") is True, payload.get("directRelay") is True))
        return original_dispatch(route,auth,payload,relay=relay)
    stack.enter_context(patch.object(host, "dispatch", side_effect=observe))
    subprocess.run([jdk/"java.exe","-Dhttp.keepAlive=false","-cp",r".tools\json-test.jar;.tools\wire","local.lightlink.RemoteContract"],
                   input=json.dumps(data)+"\n",text=True,encoding="utf-8",timeout=45,check=True)
    assert heartbeats==[(False,False,True),(True,False,True),(True,False,True),(True,True,True),(False,False,True)],heartbeats
    print("PASS directRelay flag on LAN, fallback, remote heartbeat, background and recovery")
    item.start.assert_called_once_with(None,"mobile relay test")
    assert answered==[True],answered
    selected.assert_called_once()
    print("PASS one-shot approval over relay")
    old=host.relay
    host.configure(None)
    try:
        host.dispatch("/status","Bearer "+token,{},relay=old)
        raise AssertionError("old relay still enabled")
    except bridge.Problem as exc:
        assert exc.status==401
    old.join(4)
    host.renew()
    assert not store.path.exists()
    print("PASS restart, stable project ID, remote shutdown and pairing revocation")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--direct",type=Path,help="Use a private relay DPAPI preset for a live synthetic test")
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(dir=".tools") as tmp, ExitStack() as stack:
        run(Path(tmp).resolve(),stack,args.direct)
