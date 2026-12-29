"""Portable Windows launcher for LightLink."""
import argparse
import ctypes
import os

import http.client
import ipaddress
import json
import ssl
import sys
import threading
from contextlib import closing
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from bridge import Bridge, SecureHost
from sync_probe import find_codex


def check(project):
    # Real HTTPS requests, scoped to loopback. No prompts or account data in the output.
    with closing(Bridge(project)) as bridge, SecureHost(ipaddress.ip_address("127.0.0.1"), 0, bridge) as host:
        pem = host.cert.public_bytes(serialization.Encoding.PEM).decode()
        context = ssl.create_default_context(cadata=pem)
        if not host.qr:
            raise RuntimeError("二维码生成失败")
        threading.Thread(target=host.serve_forever, daemon=True).start()
        try:
            def post(route, key):
                with closing(http.client.HTTPSConnection("127.0.0.1", host.server_port,
                                                         context=context, timeout=45)) as conn:
                    conn.request("POST", route, "{}", {"Authorization": "Bearer " + key})
                    response = conn.getresponse()
                    body = json.loads(response.read())
                    if response.status != 200:
                        raise RuntimeError(body["error"])
                    return body
            token = post("/pair", host.code)["token"]
            threads = post("/list", token)["threads"]
            return f"自检通过    QR / HTTPS / Codex    {len(threads)} 条会话"
        finally:
            host.shutdown()


def main():
    parser = argparse.ArgumentParser(description="轻连 Windows 版")
    parser.add_argument("--project", type=Path, action="append", help="指定 Codex 项目文件夹")
    parser.add_argument("--ip", type=ipaddress.IPv4Address, help="指定电脑的局域网 IPv4 地址")
    parser.add_argument("--check", action="store_true", help="仅本机自检，不发送聊天消息")
    args = parser.parse_args()
    if args.check:
        find_codex()
        text="\n".join(check(project) for project in args.project or [Path.cwd()])
        if sys.stdout:
            print(text)
        else:
            ctypes.windll.user32.MessageBoxW(None,text,"轻连 · 自检",64)
        return
    from desktop import launch
    launch(args.project or [], args.ip)


if __name__ == "__main__":
    if sys.stderr is None:
        sys.stderr = open(os.devnull,"w")
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        text="启动失败，请检查项目目录、网络及 Codex 登录状态。\n"+(str(exc) or type(exc).__name__)
        if sys.stdout:
            print(text)
        else:
            ctypes.windll.user32.MessageBoxW(None,text,"轻连",16)
        sys.exit(1)
