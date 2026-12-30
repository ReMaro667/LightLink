"""Private LightLink relay. TLS terminates here, chat encryption terminates on the devices."""
import asyncio
import hashlib
import hmac
import os
from pathlib import Path
import re
import ssl

from aiohttp import web, WSMsgType

MAX_FRAME = 8 * 1024 * 1024
MAX_REQUEST = 67584
MAX_HOSTS = 8
MAX_PENDING = 8
WAIT = 45
TICKET = re.compile(r"[A-Za-z0-9_-]{43}")
EPOCH = re.compile(r"[a-f0-9]{32}")


def response(status, data=b""):
    return web.Response(status=status, body=data, content_type="application/octet-stream",
                        headers={"Cache-Control":"no-store", "X-Content-Type-Options":"nosniff"})


def bearer(request):
    auth = request.headers.get("Authorization", "")
    return auth[7:] if auth.startswith("Bearer ") else ""


class Channel:
    def __init__(self, ws, epoch):
        self.ws = ws
        self.epoch = epoch
        self.pending = {}

    def cancel(self):
        for future in self.pending.values():
            if not future.done():
                future.set_result(None)

    async def exchange(self, packet):
        nonce = packet[:12]
        if len(self.pending) >= MAX_PENDING or nonce in self.pending:
            return response(429)
        future = self.pending[nonce] = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(WAIT):
                await self.ws.send_bytes(packet)
                answer = await future
                return response(200,answer) if answer else response(503)
        except TimeoutError:
            return response(504)
        except (ConnectionError, RuntimeError):
            return response(503)
        finally:
            self.pending.pop(nonce, None)


class Relay:
    def __init__(self, verifier):
        self.verifier = verifier
        self.channels = {}

    async def host(self, req):
        auth = bearer(req)
        if not TICKET.fullmatch(auth) or not hmac.compare_digest(
                hashlib.sha256(auth.encode()).digest(), self.verifier):
            return response(403)
        ticket, epoch = req.headers.get("X-Ticket",""), req.headers.get("X-Epoch","")
        if not TICKET.fullmatch(ticket) or not EPOCH.fullmatch(epoch):
            return response(400)
        ws = web.WebSocketResponse(compress=False, heartbeat=30, timeout=3,
                                   max_msg_size=MAX_FRAME)
        if not ws.can_prepare(req).ok:
            return response(400)
        if ticket not in self.channels and len(self.channels) >= MAX_HOSTS:
            return response(429)
        await ws.prepare(req)
        # Each pairing has its own ticket. A reconnect replaces only that channel.
        if ticket not in self.channels and len(self.channels) >= MAX_HOSTS:
            await ws.close(code=1013)
            return ws
        previous = self.channels.get(ticket)
        channel = self.channels[ticket] = Channel(ws,epoch)
        try:
            if previous:
                previous.cancel()
                await previous.ws.close(code=1000)
            async for message in ws:
                if message.type != WSMsgType.BINARY or len(message.data)<40:
                    await ws.close(code=1003)
                    break
                wait = channel.pending.get(message.data[:12])
                if wait and not wait.done():
                    wait.set_result(message.data[12:])
        finally:
            if self.channels.get(ticket) is channel:
                self.channels.pop(ticket)
            channel.cancel()
        return ws

    async def phone(self, req):
        ticket = bearer(req)
        channel = self.channels.get(ticket)
        if not channel or channel.ws.closed:
            return response(403)
        if req.method == "GET":
            return response(200,channel.epoch.encode())
        if req.headers.get("X-Epoch") != channel.epoch:
            return response(409)
        if req.headers.get("Content-Encoding") or not 28 < (req.content_length or 0) <= MAX_REQUEST:
            return response(413)
        body = await req.read()
        if len(body) != req.content_length or self.channels.get(ticket) is not channel:
            return response(409)
        return await channel.exchange(body)

    async def shutdown(self, app):
        for channel in list(self.channels.values()):
            channel.cancel()
            await channel.ws.close(code=1001)

    def application(self):
        app = web.Application(client_max_size=MAX_REQUEST+1,
                              handler_args={"auto_decompress":False})
        app.router.add_get("/host",self.host,allow_head=False)
        app.router.add_get("/session",self.phone,allow_head=False)
        app.router.add_post("/exchange",self.phone)
        app.on_shutdown.append(self.shutdown)
        return app


if __name__=="__main__":
    root = Path(os.environ["CREDENTIALS_DIRECTORY"])
    verifier = bytes.fromhex((root/"host.sha256").read_text("ascii").strip())
    if len(verifier)!=32:
        raise SystemExit("Invalid host verifier")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(root/"tls.crt",root/"tls.key")
    web.run_app(Relay(verifier).application(), host="0.0.0.0",port=443,ssl_context=ctx,
                access_log=None, print=None, keepalive_timeout=20, shutdown_timeout=5,
                handler_cancellation=True)
