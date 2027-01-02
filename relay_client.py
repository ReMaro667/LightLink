"""Optional outbound connection to a pinned IP relay or a legacy HTTPS relay."""
import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import ssl
import threading
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag
from websockets.sync.client import connect
from websockets.exceptions import InvalidStatus
from bridge import Problem

log = logging.getLogger("lightlink")
MAX_REPLY = 8 * 1024 * 1024
DIRECT_KEY = re.compile(r"LL1_([0-9a-f]{64})_([A-Za-z0-9_-]{43})")


def validate_setup(origin, secret):
    if not isinstance(origin, str) or not isinstance(secret, str):
        raise ValueError("中转配置格式有误")
    origin = origin.strip().rstrip("/").lower()
    if re.fullmatch(r"(?:https://)?[0-9.]+",origin):
        try:
            address = ipaddress.IPv4Address(origin.removeprefix("https://"))
            if not address.is_global or address.is_multicast:
                raise ValueError()
        except ValueError:
            raise ValueError("请填写有效的公网 IPv4 地址") from None
        if not DIRECT_KEY.fullmatch(secret):
            raise ValueError("请粘贴自建中转的完整主机密钥，包含 LL1_ 前缀")
        return {"origin":"https://"+str(address), "secret":secret}
    if len(origin)>261 or not re.fullmatch(r"https://(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,63}", origin):
        raise ValueError("请输入公网 IPv4 地址或 HTTPS 域名，不含路径或端口")
    if DIRECT_KEY.fullmatch(secret):
        raise ValueError("自建中转密钥必须与对应的公网 IP 一起使用")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", secret):
        raise ValueError("请填写部署时设置的主机密钥，长度 32 至 128 位")
    return {"origin":origin, "secret":secret}


def configuration(origin, secret):
    origin = validate_setup(origin, secret)["origin"]
    phone = {"origin": origin, "ticket": secrets.token_urlsafe(32),
             "request": secrets.token_hex(32), "reply": secrets.token_hex(32)}
    match = DIRECT_KEY.fullmatch(secret)
    if match:
        phone["pin"] = match[1]
    return {"secret":secret,"phone":phone}


def pinned_context(origin, pin):
    # Fetch only the public certificate before authentication. The real WSS handshake
    # trusts only this exact, independently provisioned certificate and checks its IP SAN.
    pem = ssl.get_server_certificate((origin[8:],443),timeout=8)
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
    if not hmac.compare_digest(digest,pin):
        raise ssl.SSLCertVerificationError("relay certificate mismatch")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_verify_locations(cadata=pem)
    return ctx


def describe_failure(exc):
    if isinstance(exc,ssl.SSLCertVerificationError):
        return "服务器证书不匹配或已到期，请核对 IP、密钥与系统时间"
    if isinstance(exc,InvalidStatus):
        status=exc.response.status_code
        return {403:"主机密钥被拒绝，请核对连接信息",429:"中转繁忙，请稍后重试"}.get(status,f"握手失败（HTTP {status}）")
    if isinstance(exc,TimeoutError):
        return "连接超时，请检查网络和服务器 443 端口"
    if isinstance(exc,ConnectionRefusedError):
        return "服务器拒绝连接，请检查中转是否运行"
    return type(exc).__name__


class Invitation:
    """Five-minute bootstrap keys, independent of the normal encrypted channel."""
    def __init__(self, phone, token=None, fingerprint=""):
        seed = secrets.token_hex(16)
        fields = ["LLP2" if token else "LLP1",phone["origin"][8:],seed]
        if "pin" in phone:
            fields.append(phone["pin"])
        if token:
            # A paired computer can only sync to the phone that still holds its token.
            fields.extend([phone["ticket"],fingerprint[:16]])
        self.code = ":".join(fields)
        self.expires = time.monotonic()+300
        self.sync = bool(token)
        def derive(label):
            return hmac.digest((token or seed).encode(),(label+":"+self.code).encode(),"sha256")
        if not token:
            phone["ticket"] = base64.urlsafe_b64encode(derive("ticket")).decode().rstrip("=")
        self.keys = {k:derive(k).hex() for k in ("request","reply")}


class Session:
    """One random epoch per WSS connection. Never reuse an epoch after a restart."""
    def __init__(self, phone, epoch=None):
        self.epoch = epoch or secrets.token_hex(16)
        self.incoming = AESGCM(bytes.fromhex(phone["request"]))
        self.outgoing = AESGCM(bytes.fromhex(phone["reply"]))
        self.seen = {}
        self.lock = threading.Lock()

    def open(self, frame):
        if not isinstance(frame, bytes) or not 28 < len(frame) <= 67584:
            raise ValueError()
        nonce = frame[:12]
        raw = self.incoming.decrypt(nonce, frame[12:], self.epoch.encode())
        body = json.loads(raw)
        timestamp = int(body["time"])
        now = time.time()
        if abs(now - timestamp) > 120:
            raise ValueError()
        with self.lock:
            if len(self.seen) >= 512:
                self.seen = {n:t for n,t in self.seen.items() if t >= now}
            if nonce in self.seen or len(self.seen) >= 1024:
                raise ValueError()
            self.seen[nonce] = timestamp + 120
        return body

    def seal(self, request, status, result):
        raw = json.dumps([status, result], ensure_ascii=False, separators=(",", ":")).encode()
        if len(raw) > MAX_REPLY - 40:
            raw = b'[413,{"error":"Reply too large"}]'
        iv = secrets.token_bytes(12)
        return request + iv + self.outgoing.encrypt(iv, raw, request)


class Relay(threading.Thread):
    def __init__(self, host, config):
        super().__init__(daemon=True)
        self.host = host
        self.phone = config["phone"]
        self.secret = config["secret"]
        self.halt = threading.Event()
        self.slots = threading.BoundedSemaphore(8)
        self.status = "连接中"
        self.invitation = None

    def stop(self):
        self.halt.set()

    def handle(self, session, frame, ws):
        try:
            invitation = None
            try:
                try:
                    req = session.open(frame)
                except InvalidTag:
                    invitation = self.invitation
                    if not invitation or time.monotonic()>=invitation.expires:
                        return
                    # The host consumes the matching invitation atomically. It can
                    # never authorize a normal API request, even after pairing.
                    session = Session(invitation.keys, session.epoch)
                    req = session.open(frame)
            except Exception:
                # Malformed, unauthenticated, stale or duplicate frame.
                return
            try:
                route, data = req["route"], req["data"]
                if invitation:
                    if route!="/pair" or data!={}:
                        raise Problem(403,"配对密钥仅用于连接电脑")
                    result = self.host.claim(self,invitation)
                else:
                    if route not in ("/status","/inbox","/list","/read","/send","/stop","/approval","/answer",
                                     "/upload","/files","/download") or not isinstance(data,dict):
                        raise Problem(400,"请求无效")
                    if route == "/send" and "requestId" not in data:
                        raise Problem(400,"缺少消息编号")
                    result = self.host.dispatch(route, "Bearer "+req["token"], data, relay=self)
                code = 200
            except Problem as exc:
                code, result = exc.status, {"error":exc.text}
            except Exception:
                code, result = 502, {"error":"电脑端请求失败"}
            if not self.halt.is_set():
                ws.send(session.seal(frame[:12], code, result))
        except Exception:
            log.warning("远程回复中断，请在手机上检查结果")
        finally:
            self.slots.release()

    def run(self):
        delay = 2
        direct = DIRECT_KEY.fullmatch(self.secret)
        context = None
        while not self.halt.is_set():
            session = Session(self.phone)
            headers = {"Authorization":"Bearer "+(direct[2] if direct else self.secret),
                       "X-Ticket":self.phone["ticket"], "X-Epoch":session.epoch}
            try:
                if direct and context is None:
                    context = pinned_context(self.phone["origin"],direct[1])
                if self.halt.is_set():
                    break
                with connect("wss"+self.phone["origin"][5:]+"/host", additional_headers=headers,
                             ssl=context,
                             proxy=None, open_timeout=8, close_timeout=2, max_size=67584,
                             compression=None, ping_interval=20, ping_timeout=12) as ws:
                    self.status = "就绪"
                    log.info("远程中转连接成功")
                    delay = 2
                    while not self.halt.is_set():
                        try:
                            frame = ws.recv(timeout=1)
                        except TimeoutError:
                            continue
                        if self.slots.acquire(blocking=False):
                            threading.Thread(target=self.handle, args=(session,frame,ws),daemon=True).start()
            except Exception as exc:
                if not self.halt.is_set():
                    self.status = "重连中"
                    log.warning("远程中转不可用 · %s · %d 秒后重试",describe_failure(exc),delay)
                    self.halt.wait(delay)
                    delay = min(60,delay*2)
