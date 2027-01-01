"""In-window relay settings. Only user-initiated actions access the clipboard."""
import os
import time
from pathlib import Path
import tkinter as tk
from tkinter import filedialog
from PIL import ImageTk

from bridge import Problem, pairing_matrix
from desktop import ACCENT, INK, LINE, MUTED, WASH, WHITE
from pairing import Pairing
from relay_client import configuration, validate_setup, DIRECT_KEY
from relay_transfer import import_preset, new_transfer

MASK = "•"*20
OK = "#087655"
ERROR = "#ad453a"


def parse_clipboard(value, origin):
    lines = value.strip().splitlines()
    if len(lines)==2:
        return validate_setup(lines[0].strip(),lines[1].strip())
    if len(lines)==1:
        if not origin or origin=="https://":
            raise ValueError("只粘贴密钥时，请先填写中转地址。")
        return validate_setup(origin,lines[0])
    raise ValueError("请粘贴主机密钥，或从原电脑复制的连接信息。")


class RemotePanel:
    def __init__(self, app, qr_image, project_file):
        self.app, self.qr_image, self.project_file = app, qr_image, project_file
        self.u, self.text, self.button = app.u, app.text, app.button
        self.frame = tk.Frame(app.body,bg=WHITE)
        self.clear()

    @property
    def host(self):
        return self.app.panel.host if self.app.panel else None

    @property
    def relay(self):
        return self.host.relay if self.host else None

    def clear(self):
        self.clear_ui(None)
        self.current = None

    def notice(self, text, color=OK):
        self.message.config(text=text,fg=color)

    def header(self,title,action,fn):
        u=self.u
        bar=tk.Frame(self.frame,bg=WHITE)
        bar.pack(fill="x",pady=(u(3),u(14)))
        self.text(bar,title,21,INK,True).pack(side="left")
        self.button(bar,action,fn).pack(side="right")
        self.message=self.text(self.frame,"",13,MUTED)
        self.message.pack(side="bottom",fill="x",pady=(u(8),0))
        self.message.bind("<Configure>",lambda e:self.message.configure(wraplength=max(100,e.width-4)))

    def field(self, title, action, callback, masked=False):
        u=self.u
        self.text(self.frame,title,13,INK,True).pack(anchor="w",pady=(u(12),u(5)))
        row=tk.Frame(self.frame,bg=WHITE,highlightbackground=LINE,highlightthickness=1)
        row.pack(fill="x")
        button=self.button(row,action,callback)
        button.config(bg=WHITE,padx=u(12))
        button.pack(side="right")
        tk.Frame(row,bg=LINE,width=1).pack(side="right",pady=u(9))
        entry=tk.Entry(row,font=self.app.font(14),bg=WHITE,fg=INK,insertbackground=ACCENT,
                       show="•" if masked else "",relief="flat",highlightthickness=0,exportselection=False)
        entry.pack(side="left",fill="x",expand=True,padx=u(12),ipady=u(8))
        entry.bind("<FocusIn>",lambda e:row.config(highlightbackground=ACCENT))
        entry.bind("<FocusOut>",lambda e:row.config(highlightbackground=LINE))
        return entry

    def show(self, feedback=""):
        self.clear()
        self.mode="settings"
        u=self.u
        history=self.app.panel.history if self.app.panel else self.project_file()
        self.directory=history.parent.parent
        direct=Pairing(history.with_name("relay-direct.bin"))
        self.store=Pairing(history.with_name("relay-user.bin" if direct.path.is_file() else "relay-setup.bin"))
        self.code_store=Pairing(history.with_name("transfer-code.bin"))
        self.direct=None
        try:
            if direct.path.is_file():
                preset=direct.load()
                self.direct=validate_setup(preset["origin"],preset["secret"])
            relay=self.relay
            saved={"origin":relay.phone["origin"],"secret":relay.secret} if relay else self.store.load() or self.direct
            if saved:
                self.current=validate_setup(saved["origin"],saved["secret"])
        except (OSError,ValueError,KeyError,TypeError):
            feedback="当前用户无法读取旧预设，请重新粘贴连接信息。"
        self.header("远程连接","文件迁移",self.files)
        surface=tk.Frame(self.frame,bg=WASH)
        surface.pack(fill="x")
        self.app.round_card(surface)
        card=tk.Frame(surface,bg=WASH)
        card.pack(fill="x",padx=u(17),pady=u(16))
        if self.current:
            self.button(card,"复制连接信息",self.copy_all,True).pack(side="right",padx=(u(6),0))
        self.button(card,"粘贴连接信息",self.paste,not self.current).pack(side="right")
        self.status=self.text(card,"",16,INK,True)
        self.status.pack(fill="x")
        self.text(card,"地址与密钥可一起复制" if self.current else "从原电脑复制地址和密钥",12,MUTED).pack(
            fill="x",pady=(u(4),0))
        self.url=self.field("中转服务地址  ·  支持公网 IPv4","复制地址",self.copy_url)
        self.secret=self.field("主机密钥","复制密钥" if self.current else "粘贴密钥",
                               self.copy_key if self.current else self.paste,True)
        self.pending=self.current
        if self.current:
            self.url.insert(0,self.current["origin"])
            self.secret.insert(0,MASK)
        self.secret.bind("<FocusIn>",self.select_mask,add="+")
        self.secret.bind("<ButtonRelease-1>",self.select_mask)
        self.secret.bind("<<Paste>>",self.paste)
        self.url.bind("<<Paste>>",self.paste_url)
        actions=tk.Frame(self.frame,bg=WHITE)
        actions.pack(fill="x",pady=(u(18),0))
        self.invite_button=self.button(actions,"生成配对密钥",self.invite,True)
        self.invite_button.pack(side="right",padx=(u(6),0))
        self.save_button=self.button(actions,"保存预设",self.save)
        self.save_button.pack(side="right")
        if self.relay:
            self.button(actions,"关闭远程",self.disable).pack(side="left")
        else:
            self.button(actions,"返回项目",lambda:self.app.page(0)).pack(side="left")
        if self.direct and self.current!=self.direct:
            self.button(actions,"填入自建配置",lambda:self.fill(self.direct)).pack(side="left",padx=u(8))
        self.refresh()
        self.notice(feedback or "填好中转地址和主机密钥，点「生成配对密钥」。手机可从外网直接连接。",
                    OK if feedback else MUTED)

    def invite(self):
        if not self.host:
            self.notice("请等待电脑端启动完成。",ERROR)
            return
        try:
            setup=self.values()
            self.store.save(setup)
            invitation=self.host.invite(setup)
        except (ValueError,OSError,Problem) as exc:
            self.notice(exc.text if isinstance(exc,Problem) else str(exc),ERROR)
            return
        self.clear_ui("invite")
        self.invitation=invitation
        self.header("手机密钥配对","取消密钥",self.cancel_invite)
        u=self.u
        self.progress=self.text(self.frame,"",16,ACCENT,True)
        self.progress.pack(anchor="w",pady=(u(8),u(12)))
        text=("在原手机「添加电脑」中输入密钥，更新这台电脑的远程设置。换手机请先解除配对。"
              if invitation.sync else "手机点「输入配对密钥」或「添加电脑」，粘贴下方密钥。无需扫码或连接同一网络。")
        note=self.text(self.frame,text,14,INK)
        note.config(wraplength=u(430),justify="left")
        note.pack(anchor="w",pady=(0,u(14)))
        self.reveal=False
        self.key_label=self.text(self.frame,"•"*28,15,INK,True)
        self.key_label.config(bg=WASH,padx=u(12),pady=u(14),wraplength=u(420),justify="left")
        self.key_label.pack(fill="x")
        row=tk.Frame(self.frame,bg=WHITE)
        row.pack(fill="x",pady=u(14))
        def toggle():
            self.reveal=not self.reveal
            self.key_label.config(text=invitation.code if self.reveal else "•"*28)
            reveal.config(text="隐藏密钥" if self.reveal else "显示密钥")
        reveal=self.button(row,"显示密钥",toggle)
        reveal.pack(side="left")
        self.copy_invite=self.button(row,"复制配对密钥",self.copy_invitation,True)
        self.copy_invite.pack(side="right")
        self.notice("仅限本人使用一次，5 分钟后失效。请通过可信渠道传递，勿公开分享。",MUTED)
        self.refresh()

    def copy_invitation(self):
        if self.relay and self.relay.invitation is self.invitation and time.monotonic()<self.invitation.expires:
            self.copy(self.invitation.code,"配对密钥")
        else:
            self.refresh()

    def cancel_invite(self):
        self.host.cancel_invite(self.invitation)
        self.show("配对密钥已取消。")

    def refresh(self):
        if self.mode=="invite":
            relay=self.relay
            left=int(self.invitation.expires-time.monotonic())
            if left<=0:
                self.host.cancel_invite(self.invitation)
                self.show("配对密钥已过期，请重新生成。")
            elif not relay or relay.invitation is not self.invitation:
                self.show("手机已连接，配对密钥已失效。" if self.host.record else "配对密钥已失效。")
            else:
                self.progress.config(text=f"中转{relay.status}  ·  剩余 {left//60:02d}:{left%60:02d}")
                self.copy_invite.config(state="normal" if relay.status=="就绪" else "disabled")
            return
        if self.mode!="settings":
            return
        self.invite_button.config(state="normal" if self.host else "disabled")
        paired=bool(self.host and self.host.record)
        kind="自建中转" if self.current and DIRECT_KEY.fullmatch(self.current["secret"]) else "中转"
        status=(kind+" · "+self.relay.status if self.relay else
                kind+" · 已配置" if self.current else "尚未配置")
        self.status.config(text=status,fg=OK if self.relay and self.relay.status=="就绪" else INK)
        self.save_button.config(text="保存并连接" if paired else "保存预设")

    def select_mask(self, event):
        if self.secret.get()==MASK:
            self.secret.selection_range(0,"end")

    def values(self):
        origin=self.url.get().strip().rstrip("/").lower()
        secret=self.secret.get().strip()
        if self.pending and secret in ("",MASK) and origin==self.pending["origin"]:
            return self.pending
        if secret==MASK:
            raise ValueError("地址已改变，请填写新地址对应的主机密钥。")
        return validate_setup(origin,secret)

    def copy(self, value, label):
        try:
            self.frame.clipboard_clear()
            self.frame.clipboard_append(value)
            self.notice(label+"已复制。仅粘贴到可信设备，留意剪贴板历史与同步。")
        except tk.TclError:
            self.notice("剪贴板正被占用，请稍后重试。",ERROR)

    def copy_key(self):
        try:
            self.copy(self.values()["secret"],"主机密钥")
        except ValueError as exc:
            self.notice(str(exc),ERROR)

    def copy_all(self):
        try:
            data=self.values()
            self.copy(data["origin"]+"\n"+data["secret"],"地址和密钥")
        except ValueError as exc:
            self.notice(str(exc),ERROR)

    def copy_url(self):
        origin=self.url.get().strip()
        if origin:
            self.copy(origin,"地址")

    def paste_url(self,event):
        try:
            raw=self.frame.clipboard_get().strip()
            if len(raw.splitlines())==1 and (raw.lower().startswith("https://") or
                    (raw.count(".")==3 and raw.replace(".","").isdigit())):
                self.url.delete(0,"end")
                self.url.insert(0,raw)
                return "break"
        except tk.TclError:
            pass
        return self.paste(event)

    def fill(self,data):
        self.url.delete(0,"end")
        self.url.insert(0,data["origin"])
        self.secret.delete(0,"end")
        self.pending=data
        self.secret.insert(0,MASK)
        self.notice("已填入，请核对地址后保存。")

    def paste(self,event=None):
        try:
            self.fill(parse_clipboard(self.frame.clipboard_get(),self.url.get().strip()))
        except ValueError as exc:
            self.notice(str(exc),ERROR)
        except tk.TclError:
            self.notice("没有可用的剪贴板文本。",ERROR)
        return "break"

    def save(self):
        try:
            record=self.values()
            if self.host and self.host.record:
                if not self.relay or self.current!=record:
                    self.host.configure(configuration(record["origin"],record["secret"]))
                    try:
                        self.store.save(record)
                    except OSError:
                        self.show("已更新连接，未能保存独立预设，请检查 data 目录权限。")
                        return
                self.show("可生成配对密钥，在原手机输入以同步远程设置。局域网内也可自动同步。")
            else:
                self.store.save(record)
                self.show("预设已保存。点「生成配对密钥」即可从外网连接。")
        except (ValueError,OSError,Problem) as exc:
            self.notice(exc.text if isinstance(exc,Problem) else str(exc),ERROR)

    def disable(self):
        try:
            self.host.configure(None)
            self.show("远程已关闭，仍可通过局域网连接。")
        except (OSError,Problem):
            self.notice("关闭失败，请检查 data 目录写入权限。",ERROR)

    def files(self):
        self.clear_ui("files")
        self.header("文件迁移","返回连接设置",self.show)
        u=self.u
        def row(title,hint,action,fn):
            block=tk.Frame(self.frame,bg=WHITE)
            block.pack(fill="x",pady=u(14))
            self.button(block,action,fn).pack(side="right",padx=(u(8),0))
            self.text(block,title,15,INK,True).pack(fill="x")
            self.text(block,hint,12,MUTED).pack(fill="x",pady=(u(5),0))
            tk.Frame(self.frame,bg=LINE,height=1).pack(fill="x")
        if not self.relay:
            row("导入加密文件","支持新版和旧版 .llrelay 文件。","导入配置",self.pick_file)
        if self.current:
            row("导出到其他电脑","自动生成换机码，文件保存在程序旁。","导出配置",self.export_file)
        if self.code_store.path.is_file():
            row("专属迁移包","仅适用于随包的 LightLink.llrelay。","查看迁移口令",self.original_code)
        self.notice("导入前请先关闭远程连接。" if self.relay else "只迁移中转地址和主机密钥，手机需要重新配对。",MUTED)

    def clear_ui(self,mode):
        if getattr(self,"mode",None)=="invite":
            self.host.cancel_invite(self.invitation)
            self.invitation=None
        self.pending=None
        for widget in self.frame.winfo_children():
            widget.destroy()
        self.mode=mode

    def original_code(self):
        try:
            password=self.code_store.load()["password"]
        except (ValueError,OSError,KeyError,TypeError):
            self.notice("当前用户无法读取专属包口令。",ERROR)
            return
        self.display_code("LightLink.llrelay",password,False)

    def export_file(self):
        try:
            path,password=new_transfer(self.directory,self.current)
        except (ValueError,OSError):
            self.notice("导出失败，请检查程序目录是否可写。",ERROR)
            return
        self.display_code(path.name,password,True)

    def display_code(self,name,password,new):
        self.clear_ui("code")
        self.header("配置已导出" if new else "专属包换机码","返回文件迁移",self.files)
        u=self.u
        self.text(self.frame,name,14,MUTED).pack(anchor="w")
        box=tk.Frame(self.frame,bg=WASH,padx=u(15),pady=u(16))
        box.pack(fill="x",pady=u(16))
        image=ImageTk.PhotoImage(self.qr_image(pairing_matrix(password),u(142)))
        qr=tk.Label(box,bg=WHITE,image=image,bd=0)
        qr.image=image
        qr.pack(side="right",padx=(u(6),0))
        self.text(box,"换机码",13,MUTED).pack(anchor="w")
        code=self.text(box,password,16,INK,True)
        code.config(font=("Consolas",-u(16),"bold"))
        code.pack(anchor="w",pady=(u(5),u(16)))
        self.button(box,"复制换机码",lambda:self.copy(password,"换机码"),True).pack(anchor="w")
        self.text(self.frame,"可以用手机系统相机扫码保存。请将换机码与文件分开保管。",13,MUTED).pack(anchor="w")
        if new:
            self.button(self.frame,"打开所在文件夹",lambda:os.startfile(self.directory)).pack(anchor="w",pady=u(12))
            self.notice("离开页面后不会保留本次换机码，请先保存。",ERROR)

    def pick_file(self, browse=False):
        paths=[] if browse else list(self.directory.glob("*.llrelay"))
        if len(paths)==1:
            path=paths[0]
        else:
            chosen=filedialog.askopenfilename(parent=self.frame,title="选择中转配置",
                initialdir=self.directory,filetypes=[("轻连中转","*.llrelay")])
            if not chosen:
                return
            path=Path(chosen)
        self.clear_ui("import")
        self.header("导入中转配置","返回文件迁移",self.files)
        u=self.u
        row=tk.Frame(self.frame,bg=WASH,padx=u(12),pady=u(12))
        row.pack(fill="x")
        self.button(row,"更换文件",lambda:self.pick_file(True)).pack(side="right")
        self.text(row,path.name,14,INK,True).pack(side="left",fill="x",expand=True)
        def paste_code():
            try:
                code.delete(0,"end")
                code.insert(0,self.frame.clipboard_get())
            except tk.TclError:
                self.notice("剪贴板里没有文本。",ERROR)
        code=self.field("换机码或旧版迁移口令","粘贴",paste_code,True)
        def verify():
            try:
                new=import_preset(path,code.get())
            except (OSError,ValueError):
                self.notice("无法导入，请核对文件和换机码。",ERROR)
                return
            self.confirm_import(new)
        self.button(self.frame,"核对地址",verify,True).pack(anchor="e",pady=u(14))
        code.bind("<Return>",lambda event:verify())
        code.focus_set()

    def confirm_import(self,record):
        self.clear_ui("confirm")
        self.header("核对中转地址","取消",self.files)
        u=self.u
        self.text(self.frame,"确认后将更新本机预设，远程连接保持关闭。",14,MUTED).pack(anchor="w")
        origin=self.text(self.frame,record["origin"],15,INK,True)
        origin.config(bg=WASH,padx=u(12),pady=u(16),wraplength=u(450),justify="left")
        origin.pack(fill="x",pady=u(20))
        def confirm():
            try:
                self.store.save(record)
                self.show("预设已导入，可直接生成手机配对密钥。")
            except OSError:
                self.notice("无法保存配置，请检查 data 目录写入权限。",ERROR)
        self.button(self.frame,"确认导入",confirm,True).pack(anchor="e")
