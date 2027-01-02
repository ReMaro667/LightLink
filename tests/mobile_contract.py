"""Exercise the actual Java Link client against synthetic projects on the PC's private IP."""
import subprocess
import sys
import tempfile
import threading
import uuid
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from bridge import Projects, SecureHost, PRIVATE, lan_ip


def run(java):
    address=lan_ip()
    if not address or not any(address in subnet for subnet in PRIVATE):
        raise RuntimeError("No private network available")
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        stack.enter_context(patch("bridge.codex_name", side_effect=lambda path:path.name))
        registry=Projects()
        stack.callback(registry.close)
        def query(method,**kw):
            assert method=="thread/list"
            cwd=kw["cwd"]
            return {"data":[dict(id=str(i),cwd=cwd,name=f"Task {i}",updatedAt=int(Path(cwd).name)*100+i,
                                 preview="Mobile test message. "*6) for i in range(50)]}
        keys=[]
        for i in range(5):
            folder=Path(tmp)/str(i)
            folder.mkdir()
            key=registry.add(folder)
            keys.append(key)
            bridge=registry.items[key]
            bridge.query=query
            bridge.start=Mock(return_value={"id":str(uuid.uuid4())})
            bridge.read=Mock(side_effect=[{"busy":i==0,"error":"","messages":[
                {"role":"me","text":"hello"},{"role":"codex","text":"ok" if i==0 else "ok updated"}]}
                for i in range(3)])
        host=stack.enter_context(SecureHost(address,0,registry))
        threading.Thread(target=host.serve_forever,daemon=True).start()
        stack.callback(host.shutdown)
        other=Projects()
        stack.callback(other.close)
        other.seed=registry.seed  # force a collision for the same project on two independent hosts
        second_key=other.add(Path(tmp)/"0")
        assert second_key==keys[0]
        other.items[second_key].start=Mock(return_value={"id":str(uuid.uuid4())})
        second=stack.enter_context(SecureHost(address,0,other))
        threading.Thread(target=second.serve_forever,daemon=True).start()
        stack.callback(second.shutdown)
        with subprocess.Popen([java,"-cp",r".tools\json-test.jar;.tools\wire","local.lightlink.MobileContract","live"],
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding="utf-8") as proc:
            def read(expected):
                line=proc.stdout.readline().strip()
                assert line.startswith("PASS "+expected),line
                print(line)
            def send(payload="ok"):
                proc.stdin.write(payload+"\n")
                proc.stdin.flush()
            try:
                read("drafts")
                read("computers")
                send(host.payload)
                read("offline")
                assert host.dashboard_state()["presence"]=="offline"
                send()
                read("sync")
                assert host.dashboard_state()["presence"]=="online"
                read("receipt")
                registry.items[keys[0]].start.assert_called_once_with(None,"offline-test")
                registry.set_visible(keys[0],False)
                send()
                read("project hidden")
                send(second.payload)
                read("switching")
                registry.items[keys[0]].start.assert_called_once_with(None,"offline-test")
                other.items[second_key].start.assert_called_once_with(None,"second-test")
                host.renew()
                send()
                read("disconnected")
                assert proc.wait(timeout=8)==0
            finally:
                proc.stdin.close()


if __name__=="__main__":
    run(sys.argv[1])
