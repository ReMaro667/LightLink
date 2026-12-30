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
        cache=base/"data"/"projects.json"
        cache.parent.mkdir()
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
                assert app.panel and len(app.tabs)==3
                for path in fixtures:
                    app.add(path)
                root.update()
                host=app.panel.host
                from pairing import Pairing
                setup=Pairing(cache.with_name("relay-setup.bin"))
                preset={"origin":"https://test.example.org","secret":"k"*48}
                setup.save(preset)
                code=Pairing(cache.with_name("transfer-code.bin"))
                code.save({"password":"dummy-transfer-code"})
                def click(title):
                    def children(frame):
                        for widget in frame.winfo_children():
                            yield widget
                            yield from children(widget)
                    next(w for w in children(app.remote.frame)
                         if isinstance(w,tk.Button) and w.cget("text")==title).invoke()
                    root.update()
                app.remote_button.invoke()
                root.update()
                panel=app.remote
                assert panel.mode=="settings" and panel.frame.winfo_ismapped()
                assert panel.secret.get()!=preset["secret"]
                snap("remote062")
                with patch.object(panel.frame,"clipboard_clear"),patch.object(panel.frame,"clipboard_append") as copied:
                    click("复制密钥")
                    copied.assert_called_once_with(preset["secret"])
                    click("复制连接信息")
                    content=copied.call_args.args[0]
                    assert content==preset["origin"]+"\n"+preset["secret"]
                click("文件迁移")
                click("查看迁移口令")
                assert panel.mode=="code"
                click("返回文件迁移")
                with patch.object(panel.frame,"clipboard_clear"),patch.object(panel.frame,"clipboard_append") as copied:
                    click("导出配置")
                    assert panel.mode=="code" and len(list(base.glob("*.llrelay")))==1
                    click("复制换机码")
                    password=copied.call_args.args[0]
                setup.clear()
                code.clear()
                app.page(2)
                click("文件迁移")
                click("导入配置")
                assert panel.mode=="import"
                with patch.object(panel.frame,"clipboard_get",return_value=password):
                    click("粘贴")
                click("核对地址")
                click("取消")
                assert not setup.path.exists()
                click("导入配置")
                with patch.object(panel.frame,"clipboard_get",return_value=password):
                    click("粘贴")
                click("核对地址")
                click("确认导入")
                assert setup.load()==preset and not host.record and not host.relay
                setup.clear()
                app.page(2)
                with patch.object(panel.frame,"clipboard_get",return_value=content):
                    click("粘贴连接信息")
                assert panel.values()==preset and not setup.path.exists()
                click("保存预设")
                assert setup.load()==preset and not host.relay
                panel.url.delete(0,"end")
                panel.url.insert(0,"https://other.example.org")
                click("保存预设")
                assert setup.load()==preset and not host.relay
                setup.clear()
                app.page(2)
                panel.url.insert(0,preset["origin"])
                with patch.object(panel.frame,"clipboard_get",return_value=preset["secret"]):
                    click("粘贴密钥")
                click("保存预设")
                assert setup.load()==preset and not host.relay
                assert preset["secret"] not in app.history.get("1.0","end")
                direct=Pairing(cache.with_name("relay-direct.bin"))
                private={"origin":"https://1.2.3.4","secret":"LL1_"+"a"*64+"_"+"b"*43}
                direct.save(private)
                app.page(2)
                root.update()
                assert panel.values()==private and panel.current==private
                assert panel.status.cget("text").startswith("自建中转")
                with patch.object(panel.frame,"clipboard_clear"),patch.object(panel.frame,"clipboard_append") as copied:
                    click("复制连接信息")
                    combined=copied.call_args.args[0]
                assert combined==private["origin"]+"\n"+private["secret"]
                direct.clear()
                app.page(2)
                with patch.object(panel.frame,"clipboard_get",return_value=combined):
                    click("粘贴连接信息")
                assert panel.values()==private and private["secret"] not in panel.secret.get()
                assert setup.load()==preset
                print("PASS self-hosted preset priority, copy, paste and legacy preset preservation")
                app.page(2)
                root.geometry(f"{app.u(772)}x{app.u(505)}")
                snap("remoteNarrow062")
                assert panel.save_button.winfo_ismapped() and panel.message.winfo_ismapped()
                root.geometry(f"{app.u(980)}x{app.u(650)}")
                app.page(0)
                print("PASS copy key, combined paste, separate paste, address change, file migration and unpaired preset")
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
                app.remote_button.invoke()
                root.update()
                assert panel.url.get()==preset["origin"] and panel.secret.get()!=preset["secret"]
                with patch.object(host,"configure") as configured:
                    click("保存并连接")
                    assert configured.call_args[0][0]["secret"]==preset["secret"]
                app.page(0)
                root.update()
                print("PASS local encrypted relay preset and in-window settings")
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
