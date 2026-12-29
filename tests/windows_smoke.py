"""Isolated Windows GUI test. Only uses loopback, a fake project list and a disposable cache."""
import ctypes
import ipaddress
import json
from pathlib import Path
import tempfile
import time
import tkinter as tk
from unittest.mock import patch
from PIL import ImageGrab

import desktop


def check():
    with tempfile.TemporaryDirectory(dir=".tools") as tmp:
        base=Path(tmp).resolve()
        fixtures=[base/name for name in ("商城后台","轻连","个人博客")]
        for path in fixtures:
            path.mkdir()
        missing=base/"移动硬盘项目"
        cache=base/"projects.json"
        cache.write_text(json.dumps({"hidden":[str(missing)]}),"utf-8")
        ctypes.windll.user32.SetProcessDPIAware()
        root=tk.Tk()
        with patch("desktop.find_codex"), patch("bridge.codex_name",side_effect=lambda p:p.name), \
             patch("desktop.messagebox.showwarning",side_effect=AssertionError), \
             patch("desktop.messagebox.askyesno",return_value=True), \
             patch("dashboard.project_file",return_value=cache), \
             patch("desktop.PRIVATE",[ipaddress.ip_network("127.0.0.0/8")]):
            app=desktop.Window(root,[],ipaddress.ip_address("127.0.0.1"))
            def snap(name):
                root.update()
                time.sleep(.12)
                ImageGrab.grab(window=int(root.frame(),16)).save(".tools/"+name+".png")
            try:
                until=time.time()+6
                while app.panel is None and time.time()<until:
                    root.update()
                    time.sleep(.02)
                assert app.panel and len(app.tabs)==2
                for path in fixtures:
                    app.add(path)
                root.update()
                host=app.panel.host
                app.connection.invoke()
                root.update()
                assert app.expanded and app.code.winfo_ismapped()
                app.renew.invoke()
                root.update()
                assert app.expanded and app.photo
                app.page(1)
                assert not app.expanded
                app.page(0)
                app.connection.invoke()
                auth="Bearer "+host.dispatch('/pair','Bearer '+host.code,{})["token"]
                app.update_panel()
                root.update()
                assert not app.expanded
                switch=next(w for w in app.entries.winfo_children()[0].winfo_children()
                            if isinstance(w,tk.Label) and str(w.cget("takefocus"))=="1")
                switch.event_generate("<Button-1>")
                root.update()
                assert len(host.dispatch("/status",auth,{})["projects"])==2
                assert len(app.rows[0])==3
                snap("home05")
                app.search_button.invoke()
                app.query.set("博客")
                snap("find05")
                assert app.search.winfo_ismapped() and "1 / 3" in app.count.cget("text")
                assert len(host.dispatch("/status",auth,{})["projects"])==2
                app.query.set("not-a-match")
                root.update()
                assert "0 / 3" in app.count.cget("text")
                app.close_search()
                missing.mkdir()
                app.retry(str(missing))
                assert not app.panel.unavailable and len(app.rows[0])==4
                assert not app.rows[0][-1]["visible"]
                host.dispatch("/status",auth,{"background":True})
                app.update_panel()
                assert app.presence=="background"
                root.geometry(f"{app.u(772)}x{app.u(505)}")
                app.show_search()
                snap("narrow05")
                app.close_search()
                app.remove(app.rows[0][0]["id"])
                assert not app.rows[1]
                app.page(1)
                app.drain()
                root.update()
                assert host.code not in app.history.get("1.0","end")
                assert app.history.cget("bg")=="#000000"
                for i in range(360):
                    desktop.log.info("日志测试 %d",i)
                app.drain()
                root.update()
                assert len(app.history.get("1.0","end").strip().splitlines())==300
                app.clear()
                app.page(0)
                app.connection.invoke()
                root.update()
                assert not app.panel.state()["paired"] and not app.expanded
                app.connection.invoke()
                assert app.expanded
                host.expiry=0
                app.update_panel()
                assert not app.expanded and app.connection.cget("text")=="刷新配对码"
                app.connection.invoke()
                root.update()
                assert app.expanded and app.code.winfo_ismapped()
                print("PASS native: project filter, missing path retry, visibility, logs, connection and QR")
            finally:
                app.quit()


if __name__=="__main__":
    check()
