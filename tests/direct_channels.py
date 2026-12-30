"""Live, disposable channels for an operator-owned LightLink relay. No Codex access."""
import http.client
import os
import secrets
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

from websockets.sync.client import connect
from websockets.exceptions import InvalidStatus
from pairing import Pairing
from relay_client import DIRECT_KEY, Relay, configuration, pinned_context


def run(path):
    setup=Pairing(path).load()
    pin,secret=DIRECT_KEY.fullmatch(setup["secret"]).groups()
    origin=setup["origin"]
    context=pinned_context(origin,pin)
    def register(ticket,epoch,credential=secret):
        headers={"Authorization":"Bearer "+credential,"X-Ticket":ticket,"X-Epoch":epoch}
        return connect("wss"+origin[5:]+"/host",ssl=context,additional_headers=headers,
                       proxy=None,compression=None,open_timeout=8,close_timeout=2)
    def phone(ticket,epoch=None,body=None):
        conn=http.client.HTTPSConnection(origin[8:],context=context,timeout=12)
        headers={"Authorization":"Bearer "+ticket}
        if epoch:
            headers["X-Epoch"]=epoch
        try:
            if body is None:
                conn.request("GET","/session",headers=headers)
            else:
                conn.request("POST","/exchange",body,headers)
            r=conn.getresponse()
            return r.status,r.read()
        finally:
            conn.close()

    t1,t2=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
    e1,e2=secrets.token_hex(16),secrets.token_hex(16)
    try:
        with register(t1,e1,secrets.token_urlsafe(32)):
            raise AssertionError("invalid test token accepted")
    except InvalidStatus as exc:
        assert exc.response.status_code==403
    with ExitStack() as stack:
        left=stack.enter_context(register(t1,e1))
        right=stack.enter_context(register(t2,e2))
        assert phone(t1)==(200,e1.encode())
        assert phone(t2)==(200,e2.encode())
        assert phone(t2,e1,os.urandom(64))[0]==409
        assert phone(t1,e1,b"short")[0]==413
        print("PASS private tickets, per-channel epochs and size limits")
        pool=stack.enter_context(ThreadPoolExecutor(max_workers=2))
        a,b=os.urandom(60),os.urandom(80)
        first=pool.submit(phone,t1,e1,a)
        second=pool.submit(phone,t2,e2,b)
        assert left.recv(timeout=5)==a
        assert right.recv(timeout=5)==b
        right.send(b)
        left.send(a)
        assert first.result()==(200,a[12:])
        assert second.result()==(200,b[12:])
        pending=pool.submit(phone,t1,e1,a)
        assert left.recv(timeout=5)==a
        newer=secrets.token_hex(16)
        stack.enter_context(register(t1,newer))
        assert pending.result()[0]==503
        assert phone(t1)==(200,newer.encode())
        assert phone(t2)==(200,e2.encode())
        print("PASS two live channels, independent responses, pending cancellation and reconnect")
    time.sleep(.3)
    assert phone(t1)[0]==403 and phone(t2)[0]==403
    print("PASS disconnected channels removed")

    client=Relay(None,configuration(**setup))
    ticket=client.phone["ticket"]
    def wait_for_connection(stale):
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            status,value=phone(ticket)
            if status==200 and value not in stale:
                return value
            time.sleep(.4)
        raise AssertionError("desktop reconnection timed out")
    client.start()
    try:
        first_epoch=wait_for_connection([])
        takeover=secrets.token_hex(16)
        with register(ticket,takeover):
            assert phone(ticket)==(200,takeover.encode())
        assert wait_for_connection([first_epoch,takeover.encode()])
        print("PASS desktop restores the WSS connection with a fresh epoch")
    finally:
        client.stop()
        client.join(5)


if __name__=="__main__":
    run(sys.argv[1])
