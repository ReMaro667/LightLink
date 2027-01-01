"""A tiny PNG supplied to each engine, with a loopback model capturing its request."""
import base64
import json
import time

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")


def check_picture(agent,model):
    model.image_requests=[]
    tid=agent.start(None,"Inspect test picture.",files=[dict(gate=agent.gate,name="small.png",image=True,raw=PNG)])["id"]
    end=time.monotonic()+35
    while agent.busy and time.monotonic()<end:
        time.sleep(.1)
    assert not agent.busy and not agent.errors,agent.errors
    assert any("data:image/" in json.dumps(data) for data in model.image_requests), "No image at model"
    rows=agent.read(tid)["messages"]
    assert "data:image/" not in json.dumps(rows)
    ref=rows[0]["attachments"][0]
    result=agent.images.download(dict(ref,offset=0))
    assert base64.b64decode(result["bytes"]).startswith(PNG[:8])
    print("PASS native picture at model and history preview",flush=True)
    from approvals import Gate
    from attachments import linked_files
    old=agent.gate
    agent.gate=Gate(True)
    try:
        model.image_requests=[]
        tid=agent.start(None,"Check test file.",files=[dict(gate=agent.gate,name="资料.txt",image=False,raw=b"sample")])["id"]
        end=time.monotonic()+35
        while agent.busy and time.monotonic()<end:
            time.sleep(.1)
        assert not agent.busy and not agent.errors,agent.errors
        text=agent.read(tid)["messages"][0]["text"]
        relative=next(linked_files(agent.root,text))["path"]
        assert (agent.root/relative).read_bytes()==b"sample"
        assert relative in json.dumps(model.image_requests,ensure_ascii=False)
        print("PASS uploaded file and project-relative reference at model",flush=True)
    finally:
        agent.gate=old
        del model.image_requests
