"""Run with PYTHONPATH=. after the PC and Android contract suite. No cloud account."""
from contextlib import ExitStack
from pathlib import Path
import ipaddress
import argparse
import hashlib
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
            assert url in ("wss://relay.example.org/host","wss://1.2.3.4/host")
            kwargs["ssl"]=ctx
            return connect("wss"+origin[5:]+"/host",**kwargs)
        stack.enter_context(patch("relay_client.connect",local_connect))
        def local_pinned(address,pin):
            assert address=="https://1.2.3.4" and pin==test_pin
            return ctx
        test_pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert(tls["cert"])).hexdigest()
        stack.enter_context(patch("relay_client.pinned_context",local_pinned))
    stack.enter_context(patch("bridge.codex_name",return_value="Test"))
    if setup_path is None:
        # No LAN listener and no pre-paired phone. The JVM gets only the invitation.
        for direct in (False,True):
            isolated=Pairing(tmp/("ip.bin" if direct else "remote-only.bin"))
            with bridge.SecureHost(ipaddress.ip_address("127.0.0.1"),0,bridge.Projects(),
                               store=isolated,defer_listen=True) as first:
                key=first.projects.add(tmp)
                first.projects.items[key].list_threads=Mock(return_value={"threads":[]})
                setup=(dict(origin="https://1.2.3.4",secret="LL1_"+test_pin+"_"+secret) if direct
                       else dict(origin=config["phone"]["origin"],secret=secret))
                for sync in (False,True):
                    invite=first.invite(setup)
                    assert invite.sync==sync and secret not in invite.code
                    until=time.monotonic()+20
                    while first.relay.status!="就绪" and time.monotonic()<until:
                        time.sleep(.1)
                    assert first.relay.status=="就绪"
                    fixture=dict(worker=origin,pem=str(pem),invitation=invite.code)
                    if sync:
                        # Existing phone has only its LAN token and certificate.
                        fixture["saved"]=first.payload.rsplit("|",1)[0].replace("127.0.0.1","192.168.1.10")+"|"+first.token
                    subprocess.run([jdk/"java.exe","-Dhttp.keepAlive=false","-cp",r".tools\json-test.jar;.tools\wire",
                                    "local.lightlink.RemoteContract"],input=json.dumps(fixture)+"\n",
                                   text=True,encoding="utf-8",timeout=30,check=True)
                    assert first.token and first.via_remote and first.relay.invitation is None
                    assert isolated.load()["remote"]["phone"]==first.relay.phone
                    assert invite.code not in json.dumps(isolated.load())
                first.projects.close()
                old=first.relay
            old.join(5)
            with bridge.SecureHost(ipaddress.ip_address("127.0.0.1"),0,bridge.Projects(),store=isolated,defer_listen=True) as restored:
                assert restored.token==first.token and restored.record["remote"]==first.record["remote"]
                restored.projects.close()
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
    host.projects.set_downloads(project,True)
    tid=str(uuid.uuid4())
    answered=[]
    def start(_,text,**kwargs):
        if text=="file fixture":
            from attachments import prepare
            prompt,images=prepare(item.root,item.gate,text,kwargs["files"])
            item.preview.items.return_value=[dict(role="codex",text="ok"),
                dict(role="me",text=prompt,attachments=item.images.describe(images))]
            return {"id":tid}
        threading.Thread(target=lambda:answered.append(item.gate.ask(tid,"执行命令","echo relay")),daemon=True).start()
        for _ in range(100):
            if item.gate.view(tid):
                return {"id":tid}
            time.sleep(.01)
        raise AssertionError("no approval")
    item.start=Mock(side_effect=start)
    from phone_questions import Question
    q=Question(tid,"fixture",item.gate,"q",[dict(id="pick",question="Color",
               options=[dict(label="red"),dict(label="blue")])],rpc=19)
    item.questions[q.key]=q
    item.writer=Mock()
    item.busy=tid
    item.gate.begin_turn(tid)
    item.preview=Mock()
    item.preview.items.return_value=[dict(role="codex",text="ok")]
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
        result=original_dispatch(route,auth,payload,relay=relay)
        if route=="/status":
            assert payload.get("directRelay") is True
            heartbeats.append((relay is not None,host.dashboard_state()["presence"]))
        return result
    stack.enter_context(patch.object(host, "dispatch", side_effect=observe))
    subprocess.run([jdk/"java.exe","-Dhttp.keepAlive=false","-cp",r".tools\json-test.jar;.tools\wire","local.lightlink.RemoteContract"],
                   input=json.dumps(data)+"\n",text=True,encoding="utf-8",timeout=45,check=True)
    assert heartbeats==[(False,"online"),(True,"online"),(True,"online"),(True,"background"),
                        (True,"offline"),(False,"online")],heartbeats
    print("PASS directRelay flag on LAN, fallback, remote heartbeat, background, exit and recovery")
    assert item.start.call_count==3 and len(list(tmp.glob("LightLink-*/报告.dat")))==2
    item.start.assert_called_with(None,"mobile relay test")
    assert answered==[True],answered
    item.writer.send.assert_called_once_with(dict(id=19,result=dict(answers={"pick":{"answers":["blue"]}})))
    assert item.gate.stopping
    item.gate.end_turn()
    item.busy=None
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
