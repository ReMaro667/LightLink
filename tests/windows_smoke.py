"""Isolated Windows GUI test. Only uses loopback, a fake project list and a disposable cache."""
import ctypes
import http.client
import ipaddress
import json
import ssl
from pathlib import Path
import tempfile
import time
import tkinter as tk
from unittest.mock import patch
from PIL import ImageGrab

import desktop
import windows_firewall as fw
import windows_tray as tray
from cryptography.hazmat.primitives import serialization


def check_tray(app, cache, auth):
    root = app.root
    host = app.panel.host
    assert app.tray and app.tray.available
    hwnd = app.tray.data.hWnd
    assert tray.find("Static", tray.owner_name(cache)) == hwnd
    assert not tray.restore_existing(cache.with_name("other.json"))

    def hide():
        assert tray.post(int(root.frame(), 16), 0x10, 0, 0)  # WM_CLOSE on the actual Tk window
        root.update()
        assert root.state() == "withdrawn" and not app.ending

    def activate(event):
        assert tray.post(hwnd, tray.WM_TRAY, 0, (1 << 16) | event)
        settle()
        assert root.winfo_viewable()

    def settle():
        root.update()
        time.sleep(.15)
        root.update()

    hide()
    pem = host.cert.public_bytes(serialization.Encoding.PEM).decode()
    conn = http.client.HTTPSConnection("127.0.0.1", host.server_port, timeout=4,
                                      context=ssl.create_default_context(cadata=pem))
    try:
        conn.request("POST", "/status", "{}", {"Authorization": auth})
        result = conn.getresponse()
        assert result.status == 200 and len(json.loads(result.read())["projects"]) == 3
    finally:
        conn.close()
    activate(tray.WM_LBUTTONUP)
    hide()
    assert tray.restore_existing(cache)
    settle()
    assert root.winfo_viewable() and app.panel.host is host
    hide()
    tray.notify(tray.NIM_DELETE, app.tray.data)
    assert tray.post(hwnd, tray.taskbar_created, 0, 0)
    settle()
    assert app.tray.available and root.state() == "withdrawn"
    with patch.object(tray, "popup", return_value=tray.OPEN):
        activate(tray.WM_CONTEXTMENU)
    state = app.panel.state()
    state["projects"][0]["busy"] = True
    with patch.object(app.panel, "state", return_value=state), \
         patch.object(desktop.messagebox, "askyesno", return_value=False) as confirm, \
         patch.object(tray, "popup", return_value=tray.EXIT):
        hide()
        confirm.assert_not_called()
        activate(tray.WM_CONTEXTMENU)
        confirm.assert_called_once()
        assert not app.ending
    root.state("zoomed")
    settle()
    for event in (tray.NIN_SELECT, tray.NIN_KEYSELECT, tray.WM_LBUTTONUP):
        hide()
        activate(event)
        assert root.state() == "zoomed"
    root.state("normal")
    settle()
    print("PASS tray: close, HTTPS while hidden, restore, relaunch, Explorer restart and cancel busy exit")


def check_firewall():
    """Check the real Tk controls with synthetic policy and no administrator prompts."""
    def wait_for(predicate):
        until = time.time()+7
        while time.time()<until:
            root.update()
            if predicate():
                root.update()
                return
            time.sleep(.02)
        raise AssertionError("firewall UI timed out")
    missing = fw.Check("missing","WLAN",17)
    public = fw.Check("public","WLAN",17)
    allowed = fw.Check("allowed","WLAN",17)
    results = [public,missing,fw.Check("cancelled","WLAN",17),allowed,missing,allowed,allowed]
    with tempfile.TemporaryDirectory(dir=".tools") as tmp, \
         patch("desktop.find_codex"),patch("desktop.PRIVATE",[ipaddress.ip_network("127.0.0.0/8")]), \
         patch("dashboard.project_file",return_value=Path(tmp).resolve()/"projects.json"), \
         patch("desktop.messagebox.showwarning",side_effect=AssertionError), \
         patch("windows_firewall.check",side_effect=results) as check:
        root=tk.Tk()
        original=desktop.Window.start
        def startup(app):
            app.check_on_start=True
            original(app)
        with patch.object(desktop.Window,"start",startup):
            app=desktop.Window(root,[],ipaddress.ip_address("127.0.0.1"))
        try:
            wait_for(lambda:app.firewall_result==public)
            assert app.notice.winfo_ismapped() and not app.listening and check.call_count==1
            assert app.network_settings.winfo_ismapped()
            with patch("os.startfile") as settings:
                app.network_settings.invoke()
                settings.assert_called_once_with("ms-settings:network-status")
            app.notice_action.invoke()
            wait_for(lambda:app.firewall_result==missing)
            assert not app.network_settings.winfo_ismapped() and check.call_args.args[-1] is None
            assert str(app.connection["state"])=="disabled"
            ImageGrab.grab(window=int(root.frame(),16)).save(".tools/firewall-notice.png")
            root.geometry(f"{app.u(772)}x{app.u(505)}")
            root.update()
            assert app.notice_text.winfo_width()>=app.u(240)
            app.notice_action.invoke()
            wait_for(lambda:not app.checking_firewall)
            assert check.call_args.args[-1]==missing and app.firewall_result.state=="cancelled"
            assert app.notice.winfo_ismapped() and not app.listening
            app.notice_action.invoke()
            wait_for(lambda:app.listening)
            assert not app.notice.winfo_ismapped() and str(app.connection["state"])=="normal"
            app.firewall_link.invoke()
            wait_for(lambda:app.firewall_result==missing)
            app.notice_skip.invoke()
            root.update()
            assert not app.notice.winfo_ismapped() and app.listening and check.call_count==5
            print("PASS firewall: public, missing, UAC cancellation, retry, verified, manual check, skip")
            app.ip = None
            host = app.panel.host
            old = host.code
            app.connection.invoke()
            assert app.expanded
            with patch("bridge.PRIVATE",desktop.PRIVATE):
                def move_to(ip):
                    with patch("desktop.lan_ip",return_value=ipaddress.ip_address(ip)):
                        with patch("desktop.address_assigned",return_value=False):
                            assert not app.check_address(force=True)
                        assert not app.listening and not app.expanded and app.matrix is None
                        wait_for(lambda:app.listening)
                    assert host.server_address[0]==ip and check.call_args.args[0]==ip
                move_to("127.0.0.2")
                assert app.expanded and host.code!=old and host.payload.split("|")[1]=="127.0.0.2"
                context=ssl.create_default_context(cadata=host.cert.public_bytes(serialization.Encoding.PEM).decode())
                def pair(code):
                    conn=http.client.HTTPSConnection(*host.server_address,context=context,timeout=3)
                    try:
                        conn.request("POST","/pair","{}",{"Authorization":"Bearer "+code})
                        response=conn.getresponse()
                        return response.status,json.loads(response.read())
                    finally:
                        conn.close()
                assert pair(old)[0]==401
                status,data=pair(host.code)
                assert status==200
                identity,receipts,port=host.identity,host.receipts,host.server_port
                move_to("127.0.0.1")
                assert host.token==data["token"] and host.identity is identity and host.receipts is receipts
                assert host.server_port==port and not app.expanded
                with patch.object(host,"relay") as relay:
                    relay.phone=None
                    response=host.dispatch("/status","Bearer "+data["token"],{},relay=host.relay)
                    assert response["lan"]=="127.0.0.1"
                print("PASS network change: QR replaced, stale code refused, HTTPS pairing and grant retained")
        finally:
            app.quit()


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
                with patch("relay_client.Relay.start"),patch.object(panel.frame,"clipboard_clear"), \
                     patch.object(panel.frame,"clipboard_append") as copied:
                    click("生成配对密钥")
                    assert panel.mode=="invite" and not host.token and host.relay
                    assert preset["secret"] not in panel.invitation.code
                    host.relay.status="就绪"
                    panel.refresh()
                    click("复制配对密钥")
                    assert copied.call_args.args[0].startswith("LLP1:test.example.org:")
                    assert panel.invitation.code not in app.history.get("1.0","end")
                    click("取消密钥")
                    assert host.relay is None and not host.token and panel.mode=="settings"
                    print("PASS disposable phone pairing key without LAN pairing")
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
                check_tray(app, cache, auth)
                with patch("opencode_bridge.find_opencode"), patch("desktop.filedialog.askdirectory",return_value=str(fixtures[0])):
                    app.tool_menu.invoke(1)
                    root.update()
                shared=host.dispatch("/status",auth,{})["projects"]
                assert len(shared)==4 and shared[-1]["engine"]=="opencode"
                assert shared[-1]["id"]!=shared[0]["id"] and "OpenCode" in shared[-1]["name"]
                project=app.panel.state()["projects"][-1]
                app.change_downloads(project)
                assert host.dispatch("/status",auth,{})["projects"][-1]["downloads"]
                assert json.loads(cache.read_text("utf8"))["downloadEnabled"]==[project["id"]]
                app.change_downloads(app.panel.state()["projects"][-1])
                assert not host.dispatch("/status",auth,{})["projects"][-1]["downloads"]
                app.change_access(project)
                assert host.dispatch("/status",auth,{})["projects"][-1]["writable"]
                assert json.loads(cache.read_text("utf8"))["writeEnabled"]==[project["id"]]
                app.change_access(app.panel.state()["projects"][-1])
                assert not host.dispatch("/status",auth,{})["projects"][-1]["writable"]
                app.remove(shared[-1]["id"])
                assert host.dispatch("/status",auth,{})["projects"]==shared[:-1]
                print("PASS native: add and remove OpenCode alongside Codex")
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
                host.dispatch("/status",auth,{"offline":True})
                app.update_panel()
                assert app.presence=="offline" and app.badge.cget("text")=="手机已离线"
                host.dispatch("/status",auth,{})
                app.update_panel()
                assert app.presence=="online" and app.badge.cget("text")=="手机在线"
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
                app.hide()
                with patch.object(tray, "popup", return_value=tray.EXIT):
                    app.tray.menu()
                assert app.ending and not tray.restore_existing(cache) and host.socket.fileno() == -1
                print("PASS tray: explicit exit releases icon and listening socket")
            finally:
                app.quit()


if __name__=="__main__":
    check()
    check_firewall()
