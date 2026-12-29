"""Test cooperative handoff on an idle SHARED-* probe thread, without model calls."""
import argparse
import re
import time
from contextlib import ExitStack

from sync_probe import Server, messages


class Observer(Server):
    def __init__(self, stack):
        self.closed = set()
        super().__init__(stack, startup_options=("-c", "thread_unload_delay_secs=0"))

    def recv(self, deadline):
        msg = super().recv(deadline)
        if msg.get("method") == "thread/closed":
            self.closed.add(msg["params"]["threadId"])
        return msg

    def release(self, tid):
        self.closed.discard(tid)
        result = self.call("thread/unsubscribe", threadId=tid)
        print("Owner unsubscribe:", result["status"])
        deadline = time.monotonic() + 45
        while tid not in self.closed:
            time.sleep(0.4)
            loaded = self.call("thread/loaded/list")["data"]
            if tid not in loaded and tid not in self.closed:
                print("Owner no longer lists the thread, no close event observed")
                return
            if time.monotonic() > deadline:
                raise TimeoutError("Still loaded after unsubscribe")
        print("Owner received thread/closed")


def check(tid, stack):
    a, b = Observer(stack), Observer(stack)
    history = messages(a.read(tid))
    if len(history) != 4 or not re.fullmatch(r"SHARED-[a-f0-9]{8}/B", history[-1][1]):
        raise ValueError("Expected a completed shared_probe.ps1 -Chat test thread")
    opts = dict(threadId=tid, sandbox="read-only", approvalPolicy="never")
    a.call("thread/resume", **opts)
    print("Non-owner unsubscribe:", b.call("thread/unsubscribe", threadId=tid)["status"])
    try:
        b.call("thread/resume", **opts)
    except RuntimeError as exc:
        if "active writer" not in str(exc):
            raise
        print("Confirmed second process is blocked")
    else:
        raise RuntimeError("Expected a writer conflict")
    for owner, incoming in [(a, b), (b, a)]:
        owner.release(tid)
        result = incoming.call("thread/resume", **opts)
        if (result["thread"]["id"] != tid or messages(incoming.read(tid)) != history
                or owner.p.poll() is not None):
            raise RuntimeError("Handoff verification failed")
        print("PASS", owner.p.pid, "->", incoming.p.pid, "history unchanged")
    a.release(tid)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("thread_id")
    args = parser.parse_args()
    with ExitStack() as stack:
        check(args.thread_id, stack)
