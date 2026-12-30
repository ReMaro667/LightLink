// Private deployment for a single desktop. No message storage, no request logging.
import { DurableObject } from "cloudflare:workers";

const response = (status, body = null) => new Response(body, {
  status, headers: {"Cache-Control": "no-store", "Content-Type": "application/octet-stream"}
});
function matches(actual, expected) {
  if (!actual || !expected) return false;
  const a = new TextEncoder().encode(actual);
  const b = new TextEncoder().encode("Bearer " + expected);
  return a.length === b.length && crypto.subtle.timingSafeEqual(a, b);
}
export default {
  fetch(req, env) {
    const path = new URL(req.url).pathname;
    if (path === "/host") {
      if (req.method !== "GET" || req.headers.get("Upgrade")?.toLowerCase() !== "websocket")
        return response(400);
      if (!/^[a-zA-Z0-9_-]{32,128}$/.test(env.HOST_SECRET || "") ||
          !matches(req.headers.get("Authorization"), env.HOST_SECRET)) return response(403);
    } else if (!(path === "/session" && req.method === "GET") &&
               !(path === "/exchange" && req.method === "POST")) return response(404);
    if (!req.headers.has("Authorization")) return response(403);
    return env.LINK.get(env.LINK.idFromName("private")).fetch(req);
  }
};

const key = bytes => Array.from(bytes.subarray(0, 12)).join(".");
export class LinkRoom extends DurableObject {
  pending = new Map();

  failAll() {
    for (const done of this.pending.values()) done(response(503));
  }

  async fetch(req) {
    const path = new URL(req.url).pathname;
    const current = this.ctx.getWebSockets("pc").find(s => s.readyState === 1);
    if (path === "/host") {
      const ticket = req.headers.get("X-Ticket"), epoch = req.headers.get("X-Epoch");
      if (!/^[a-zA-Z0-9_-]{43}$/.test(ticket || "") || !/^[0-9a-f]{32}$/.test(epoch || ""))
        return response(400);
      this.failAll();
      if (current) current.close(1000, "replaced");
      const [client, server] = Object.values(new WebSocketPair());
      this.ctx.acceptWebSocket(server, ["pc"]);
      server.serializeAttachment({ticket, epoch});
      return new Response(null, {status: 101, webSocket: client});
    }
    if (!current) return response(503);
    const {ticket, epoch} = current.deserializeAttachment();
    if (!matches(req.headers.get("Authorization"), ticket)) return response(403);
    if (path === "/session") return response(200, epoch);
    if (req.headers.get("X-Epoch") !== epoch) return response(409);
    const size = Number(req.headers.get("Content-Length"));
    if (size <= 28 || size > 67584) return response(413);
    const data = new Uint8Array(await req.arrayBuffer());
    if (data.length !== size || current.readyState !== 1) return response(400);
    const id = key(data);
    if (this.pending.size >= 8 || this.pending.has(id)) return response(429);
    return new Promise(resolve => {
      const done = result => {
        clearTimeout(timer);
        this.pending.delete(id);
        resolve(result);
      };
      const timer = setTimeout(() => done(response(504)), 45000);
      this.pending.set(id, done);
      try { current.send(data); } catch { done(response(503)); }
    });
  }

  webSocketMessage(socket, raw) {
    if (typeof raw === "string" || raw.byteLength < 40 || raw.byteLength > 8388608) return;
    const frame = new Uint8Array(raw);
    this.pending.get(key(frame))?.(response(200, frame.subarray(12)));
  }

  webSocketClose(socket, code, reason) {
    if (!this.ctx.getWebSockets("pc").some(s => s !== socket && s.readyState === 1)) this.failAll();
    socket.close(1000);
  }
  webSocketError(socket) { this.webSocketClose(socket); }
}
