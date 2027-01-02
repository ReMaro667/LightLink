"""LightLink desktop client. All Tk operations stay on the main thread."""
import ctypes
import errno
import ipaddress
import logging
import queue
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

from PIL import Image, ImageDraw, ImageTk
from bridge import Projects, SecureHost, Problem, PRIVATE, lan_ip
from dashboard import Dashboard
import dashboard
import windows_firewall as firewall
from pairing import Pairing
from sync_probe import find_codex

INK = "#22233e"
ACCENT = "#414bcb"
MUTED = "#67687a"
WASH = "#eeeffe"
BG = "#f6f5f0"
LINE = "#e9e7e3"
WHITE = "#fffefa"
log = logging.getLogger("lightlink")


def address_assigned(ip):
    """A local bind checks the address without listening or contacting another host."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((ip, 0))
    except OSError as exc:
        # Port exhaustion or a transient permission error does not prove a network change.
        return exc.errno not in (errno.EADDRNOTAVAIL, 10049)
    return True


def qr_image(matrix, width):
    n = len(matrix)
    raw = Image.frombytes("L", (n, n), b"".join(matrix))
    square = Image.new("L", (n+8, n+8), 255)
    square.paste(raw, (4, 4))
    side = max(1, width//(n+8))*(n+8)
    return square.resize((side, side), Image.Resampling.NEAREST)


def render_icon(kind, scale, color=ACCENT):
    """Rasterize the whole shape at 8x, with a single resampling step at the actual DPI."""
    w,h = {"on":(44,26), "off":(44,26), "folder":(40,40), "more":(22,20),
           "phone":(48,48), "corners":(32,32)}.get(kind,(20,20))
    size = (int(w*scale+.5),int(h*scale+.5))
    image = Image.new("RGBA", (size[0]*8,size[1]*8))
    pen = ImageDraw.Draw(image)
    sx,sy = image.width/w,image.height/h
    def point(x,y):
        return round(x*sx),round(y*sy)
    def bounds(x,y,x2,y2):
        right,bottom = point(x2,y2)
        return (*point(x,y),right-1,bottom-1)
    def line(*coords, stroke=1.8):
        pen.line([point(x,y) for x,y in coords], fill=color, width=round(stroke*sx), joint="curve")
    def box(x,y,x2,y2,r,fill=None,stroke=1.8):
        pen.rounded_rectangle(bounds(x,y,x2,y2),radius=round(r*sx),fill=fill,
                              outline=None if fill else color,width=round(stroke*sx))
    if kind in ("on","off"):
        box(1,1,43,25,12,ACCENT if kind=="on" else "#9596a8")
        x=31 if kind=="on" else 13
        pen.ellipse(bounds(x-9,4,x+9,22),fill="#ffffff")
    elif kind=="folder":
        box(0,0,40,40,12,WASH)
        box(9,15,31,29,3)
        line((10,18),(10,14),(11,12),(17,12),(20,15))
        line((10,19),(30,19),stroke=1.6)
    elif kind=="more":
        for x in (4,11,18):
            pen.ellipse(bounds(x-1.8,8.2,x+1.8,11.8),fill=color)
    elif kind=="phone":
        box(0,0,48,48,14,WHITE)
        box(14,8,34,40,4,stroke=2)
        line((21,12),(27,12),stroke=2)
        line((22,35),(26,35),stroke=2)
        pen.ellipse(bounds(31,30,47,46),fill=WHITE)
        pen.ellipse(bounds(33.5,32.5,44.5,43.5),fill=color)
    elif kind=="corners":
        box(0,0,32,32,15,WASH)
    elif kind=="projects":
        box(5,5,19,16,2,stroke=1.6)
        line((6,6),(6,3),(11,3),(13,5),stroke=1.6)
        line((2,7),(2,17),(3,18),(15,18),stroke=1.6)
    elif kind=="remote":
        box(1,3,19,15,2,stroke=1.6)
        line((10,15),(10,18),stroke=1.6)
        line((6,18),(14,18),stroke=1.6)
        line((5,9),(8,9),(10,6),(12,12),(14,9),(16,9),stroke=1.5)
    elif kind=="terminal":
        line((3,4),(9,10),(3,16))
        line((10,16),(18,16))
    elif kind=="search":
        pen.ellipse(bounds(1,1,16,16),outline=color,width=round(1.8*sx))
        line((13,13),(19,19))
    elif kind=="plus":
        line((3,10),(17,10));line((10,3),(10,17))
    else:
        raise ValueError(kind)
    return image.resize(size,Image.Resampling.LANCZOS)


class Events(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = queue.Queue(maxsize=500)
        self.setFormatter(logging.Formatter("%(asctime)s\t%(message)s", "%H:%M:%S"))

    def emit(self, record):
        try:
            self.lines.put_nowait((record.levelno, self.format(record)))
        except queue.Full:
            pass


class Window:
    def __init__(self, root, projects, ip):
        self.root = root
        self.initial = projects
        self.ip = ip
        self.ready = queue.SimpleQueue()
        self.panel = None
        self.listening = False
        self.next_address_check = 0
        self.network_lost = False
        self.finding_ip = False
        self.reopen_code = False
        self.firewall_result = None
        self.checking_firewall = False
        self.tick_timer = None
        self.check_on_start = sys.platform == "win32" and getattr(sys, "frozen", False)
        self.starting = False
        self.ending = False
        self.logs = Events()
        log.setLevel(logging.INFO)
        log.addHandler(self.logs)
        self.rows = self.matrix = self.presence = None
        self.last_error = ""
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96)
        self.icons = {}
        self.expanded = False
        u = self.u
        root.title("轻连   ·   LightLink")
        root.configure(bg=BG)
        root.geometry(f"{min(u(980),root.winfo_screenwidth()-40)}x{min(u(650),root.winfo_screenheight()-85)}")
        root.minsize(u(772),u(505))
        self.tray = None
        self.was_maximized = False
        root.protocol("WM_DELETE_WINDOW", self.hide)
        root.report_callback_exception = self.callback_error
        icon = (Path(sys._MEIPASS)/"LightLink.ico" if getattr(sys,"frozen",False)
                else Path(__file__).parent/".tools"/"windows"/"LightLink.ico")
        sidebar = tk.Frame(root,bg=BG,width=u(208))
        sidebar.pack(side="left",fill="y")
        sidebar.pack_propagate(False)
        tk.Frame(root,bg=LINE,width=1).pack(side="left",fill="y")
        bar = tk.Frame(sidebar,bg=BG)
        bar.pack(fill="x",padx=u(23),pady=(u(29),u(20)))
        if icon.exists():
            root.iconbitmap(str(icon))
            with Image.open(icon) as im:
                self.logo = ImageTk.PhotoImage(im.resize((u(31),u(31)),Image.Resampling.LANCZOS))
            tk.Label(bar,image=self.logo,bg=BG).pack(side="left",padx=(0,u(9)))
        self.text(bar,"轻连",20,bold=True).pack(side="left")
        self.text(sidebar,socket.gethostname(),14,INK,True).pack(fill="x",padx=u(23))
        self.text(sidebar,"Codex  ·  OpenCode",12,MUTED).pack(fill="x",padx=u(23),pady=(u(4),u(24)))
        self.tabs = []
        for i, title in enumerate(("共享项目", "运行日志", "远程连接")):
            tab = self.button(sidebar,title,lambda idx=i:self.page(idx))
            tab.config(anchor="w",font=self.font(15,True),pady=u(11),compound="left",text="  "+title)
            tab.pack(fill="x",padx=u(14),pady=u(4))
            self.tabs.append(tab)
        self.text(sidebar,"共享项目    ·    v0.21",12,MUTED).pack(side="bottom",anchor="w",padx=u(23),pady=u(21))
        self.body=tk.Frame(root,bg=WHITE)
        self.body.pack(fill="both",expand=True)
        footer = tk.Frame(self.body,bg=WHITE)
        footer.pack(side="bottom",fill="x",padx=u(27),pady=(0,u(20)))
        self.endpoint = self.text(footer,"正在查找局域网接口…",12,MUTED)
        self.endpoint.pack(side="left")
        self.firewall_link = self.button(footer,"检查防火墙",self.check_firewall)
        self.firewall_link.config(bg=WHITE,padx=u(6),font=self.font(12,True))
        self.remote_button = self.button(footer,"远程连接 · 未启用",self.remote_settings)
        self.remote_button.pack(side="right")
        self.home = tk.Frame(self.body,bg=WHITE)
        self.journal = tk.Frame(self.body,bg=WHITE)
        from remote_panel import RemotePanel
        self.remote = RemotePanel(self, qr_image, dashboard.project_file)
        self.make_home()
        self.make_log()
        self.page(0)
        root.bind("<MouseWheel>",self.wheel)
        root.bind("<Control-l>",lambda e:self.page(1))
        root.bind("<Control-o>",lambda e:self.add_menu() if self.panel else None)
        root.bind("<Control-f>",lambda e:self.show_search())
        if sys.platform == "win32":
            from windows_tray import Tray
            try:
                self.tray = Tray(root, dashboard.project_file(), icon, self.restore, self.quit)
            except OSError as exc:
                log.warning("系统托盘暂不可用 · %s", exc)
        self.start()
        self.tick()

    def u(self, n):
        return int(n*self.scale+0.5)

    def icon(self,kind,color=ACCENT):
        key = kind,color
        if key not in self.icons:
            self.icons[key]=ImageTk.PhotoImage(render_icon(kind,self.scale,color))
        return self.icons[key]

    def font(self,size,bold=False):
        return ("Microsoft YaHei UI",-self.u(size),"bold" if bold else "normal")

    def text(self,parent,text,size=14,color=INK,bold=False):
        return tk.Label(parent,text=text,font=self.font(size,bold),fg=color,bg=parent["bg"],
                        bd=0,highlightthickness=0,anchor="w",padx=0,pady=0)

    def button(self,parent,title,fn,primary=False):
        return tk.Button(parent,text=title,command=fn,relief="flat",bd=0,cursor="hand2",
                         font=self.font(13,True),bg=ACCENT if primary else WASH,fg=WHITE if primary else ACCENT,
                         activebackground="#353db8" if primary else "#dfe1ff",activeforeground=WHITE if primary else ACCENT,
                         padx=self.u(15),pady=self.u(8),highlightthickness=0)

    def page(self, index):
        if index!=0:
            self.expand_code(False)
        if index==2:
            self.remote_button.pack_forget()
            self.remote.show()
        else:
            self.remote.clear()
            self.remote_button.pack(side="right")
        for i, frame in enumerate((self.home,self.journal,self.remote.frame)):
            color=ACCENT if i==index else MUTED
            self.tabs[i].configure(bg="#e5e6fc" if i==index else BG,fg=color,
                                   image=self.icon(("projects","terminal","remote")[i],color))
            if i==index:
                frame.pack(fill="both",expand=True,padx=self.u(24),pady=self.u(18))
            else:
                frame.pack_forget()

    def round_card(self,frame):
        # Only the four corners need sprites. The center stretches without scaling any icon.
        corners=render_icon("corners",self.scale)
        half=corners.width//2
        for x in (0,1):
            for y in (0,1):
                left=x*(corners.width-half)
                top=y*(corners.height-half)
                tile=ImageTk.PhotoImage(corners.crop((left,top,left+half,top+half)))
                corner=tk.Label(frame,bg=WHITE,image=tile,bd=0,padx=0,pady=0)
                corner.image=tile
                corner.place(relx=x,rely=y,anchor=("s" if y else "n")+("e" if x else "w"))

    def make_home(self):
        u = self.u
        self.hero=tk.Frame(self.home,bg=WASH,height=u(96))
        self.hero.pack(fill="x",pady=(u(7),u(10)))
        self.hero.pack_propagate(False)
        self.round_card(self.hero)
        self.phone=tk.Label(self.hero,bg=WASH,bd=0,image=self.icon("phone",MUTED))
        self.phone.pack(side="left",padx=(u(21),u(16)))
        self.connection=self.button(self.hero,"正在启动",self.manage_connection)
        self.connection.config(state="disabled",bg=WHITE)
        self.connection.pack(side="right",padx=u(21))
        summary=tk.Frame(self.hero,bg=WASH)
        summary.pack(side="left",expand=True,fill="x")
        self.badge=self.text(summary,"正在启动",19,INK,True)
        self.badge.pack(fill="x")
        self.desc=self.text(summary,"正在检查本机网络",13,MUTED)
        self.desc.pack(fill="x",pady=(u(5),0))

        self.notice = tk.Frame(self.home,bg=BG)
        self.notice_skip = self.button(self.notice,"跳过",self.skip_firewall)
        self.notice_skip.config(bg=BG,fg=MUTED,padx=u(8))
        self.notice_skip.pack(side="right",padx=(0,u(6)))
        self.notice_action = self.button(self.notice,"允许连接",self.allow_firewall,True)
        self.notice_action.pack(side="right",padx=u(6))
        self.network_settings = self.button(self.notice,"网络设置",self.open_network_settings)
        self.network_settings.config(bg=BG,padx=u(6))
        self.notice_text = self.text(self.notice,"",13,INK)
        self.notice_text.config(justify="left")
        self.notice_text.pack(side="left",fill="x",expand=True,padx=u(12),pady=u(11))
        self.notice_text.bind("<Configure>",lambda ev:self.notice_text.config(wraplength=max(1,ev.width)))

        self.pair=tk.Frame(self.home,bg=WHITE)
        self.code=tk.Label(self.pair,bg="#ffffff",bd=0,padx=0,pady=0)
        self.code.pack(side="left",padx=(u(12),u(20)))
        instructions=tk.Frame(self.pair,bg=WHITE)
        instructions.pack(side="left",fill="x",expand=True)
        self.text(instructions,"用轻连扫码连接",16,bold=True).pack(anchor="w")
        self.text(instructions,"外网配对请到「远程连接」生成密钥。",13,MUTED).pack(anchor="w",pady=(u(7),u(3)))
        self.text(instructions,"配对码仅限使用一次，请勿分享。",13,MUTED).pack(anchor="w")
        self.renew=self.button(instructions,"刷新配对码",self.renew_code)
        self.renew.pack(anchor="w",pady=(u(12),0))
        left = self.home
        self.head = head = tk.Frame(left,bg=WHITE)
        head.pack(fill="x",padx=u(6),pady=u(14))
        self.count = self.text(head,"共享项目",18,bold=True)
        self.count.pack(side="left")
        self.add_button = self.button(head," 添加项目",self.add_menu,True)
        self.add_button.config(image=self.icon("plus",WHITE),compound="left")
        self.add_button.pack(side="right")
        self.add_button.config(state="disabled")
        self.tool_menu=tk.Menu(self.root,tearoff=False,font=self.font(14))
        self.tool_menu.add_command(label="Codex 项目…",command=self.add)
        self.tool_menu.add_command(label="OpenCode 项目…",command=lambda:self.add(engine="opencode"))
        self.search_button=self.button(head," 搜索",self.show_search)
        self.search_button.config(image=self.icon("search",MUTED),compound="left",bg=WHITE,fg=MUTED)
        self.search_button.pack(side="right",padx=(0,u(8)))
        self.search_box=tk.Frame(left,bg=BG)
        self.text(self.search_box,"项目名或路径",13,MUTED).pack(side="left",padx=u(12))
        self.query=tk.StringVar(master=self.root)
        self.search=tk.Entry(self.search_box,bg=BG,fg=INK,insertbackground=INK,relief="flat",
                             textvariable=self.query,font=self.font(14),highlightthickness=0)
        self.search.pack(side="left",fill="x",expand=True,pady=u(9))
        self.search.bind("<Escape>",lambda e:self.close_search())
        self.button(self.search_box,"关闭",self.close_search).pack(side="right")
        self.query.trace_add("write",lambda *_:self.filter_rows())
        tk.Frame(left,bg=LINE,height=1).pack(fill="x",padx=u(6))
        scroll = ttk.Scrollbar(left,orient="vertical")
        self.canvas = tk.Canvas(left,bg=WHITE,bd=0,highlightthickness=0,yscrollcommand=scroll.set,
                                yscrollincrement=u(20),width=10,height=10)
        scroll.config(command=self.canvas.yview)
        def layout(_=None):
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
            if self.entries.winfo_reqheight()>self.canvas.winfo_height():
                scroll.pack(side="right",fill="y",before=self.canvas)
            else:
                scroll.pack_forget()
        self.canvas.pack(fill="both",expand=True)
        self.entries = tk.Frame(self.canvas,bg=WHITE)
        window = self.canvas.create_window((0,0),window=self.entries,anchor="nw")
        self.canvas.bind("<Configure>",lambda e:(self.canvas.itemconfigure(window,width=e.width),layout()))
        self.entries.bind("<Configure>",layout)

    def show_search(self):
        self.page(0)
        self.search_box.pack(fill="x",after=self.head,padx=self.u(6),pady=(0,self.u(10)))
        self.search.focus_set()
        self.search.selection_range(0,"end")

    def close_search(self):
        self.search_box.pack_forget()
        self.query.set("")
        self.search_button.focus_set()

    def filter_rows(self):
        if self.rows is not None:
            self.draw_rows(*self.rows)
            self.canvas.yview_moveto(0)

    def manage_connection(self):
        if not self.panel:
            self.start()
            return
        state=self.panel.state()
        if not state["paired"] and not self.check_address(force=True):
            self.reopen_code = True
            return
        if state["paired"] or not state["qr"]:
            self.renew_code()
        else:
            self.expand_code(not self.expanded)

    def expand_code(self,show):
        show=bool(show and self.matrix)
        if show:
            if not self.expanded:
                self.pair.pack(fill="x",before=self.head)
            self.photo=ImageTk.PhotoImage(qr_image(self.matrix,self.u(200)))
            self.code.config(image=self.photo)
            self.connection.config(text="收起配对码")
        else:
            self.pair.pack_forget()
            self.code.config(image="")
            self.photo=None
            if self.matrix:
                self.connection.config(text="显示配对码")
        self.expanded=show

    def wheel(self,event):
        if self.home.winfo_ismapped() and self.entries.winfo_reqheight()>self.canvas.winfo_height():
            self.canvas.yview_scroll(-3 if event.delta>0 else 3,"units")

    def make_log(self):
        u = self.u
        header=tk.Frame(self.journal,bg=WHITE)
        header.pack(fill="x",padx=u(22),pady=u(18))
        self.text(header,"运行日志",18,bold=True).pack(side="left")
        self.text(header,"仅本次运行  ·  最近 300 条",12,MUTED).pack(side="left",padx=u(12))
        self.button(header,"清空",self.clear).pack(side="right")
        box=tk.Frame(self.journal,bg="#000000")
        box.pack(fill="both",expand=True,padx=u(4),pady=(0,u(8)))
        self.history=tk.Text(box,bg="#000000",fg="#ededed",relief="flat",bd=0,highlightthickness=0,
                             font=self.font(14),wrap="char",selectbackground="#315583",selectforeground="#ffffff",
                             state="disabled",padx=u(15),pady=u(12),spacing3=u(6),width=10,height=5)
        self.history.tag_configure("time",foreground="#94b7cc",font=("Consolas",-u(15)))
        self.history.tag_configure("warning",foreground="#ffcc66")
        self.history.tag_configure("error",foreground="#ff8177")
        scrollbar=ttk.Scrollbar(box,orient="vertical",command=self.history.yview)
        self.history.pack(fill="both",expand=True)
        def position(first,last):
            scrollbar.set(first,last)
            if float(first)>0 or float(last)<1:
                if not scrollbar.winfo_manager():
                    scrollbar.pack(side="right",fill="y",before=self.history)
            elif scrollbar.winfo_manager():
                scrollbar.pack_forget()
        self.history.configure(yscrollcommand=position)

    def clear(self):
        self.history.configure(state="normal")
        self.history.delete("1.0","end")
        self.history.configure(state="disabled")

    def drain(self):
        if self.logs.lines.empty():
            return
        follow=self.history.yview()[1]>=.99
        self.history.configure(state="normal")
        while not self.logs.lines.empty():
            level,line=self.logs.lines.get_nowait()
            tag="error" if level>=logging.ERROR else "warning" if level>=logging.WARNING else "info"
            timestamp,_,message=line.partition("\t")
            self.history.insert("end",timestamp+"  ","time")
            self.history.insert("end",message+"\n",tag)
        count=int(self.history.index("end-1c").split(".")[0])-1
        if count>300:
            self.history.delete("1.0",f"{count-299}.0")
        if follow:
            self.history.see("end")
        self.history.configure(state="disabled")

    def remote_settings(self):
        self.page(2)

    def start(self):
        if self.starting:
            return
        self.starting=True
        self.connection.config(text="正在启动",state="disabled")
        self.badge.config(text="正在启动",fg=MUTED)
        self.desc.config(text="正在查找局域网接口…")
        self.phone.config(image=self.icon("phone",MUTED))
        log.info("轻连启动，正在检查本机工具和局域网")
        def worker():
            try:
                try:
                    find_codex()
                except RuntimeError:
                    log.info("未找到 Codex，仍可使用 OpenCode 项目")
                try:
                    ip=self.ip or lan_ip()
                except OSError:
                    ip=None
                if not ip and not self.ip:
                    # Reserve the port without exposing a listener on a public interface.
                    ip=ipaddress.ip_address("127.0.0.1")
                    log.info("未检测到局域网地址，仍可使用远程密钥配对")
                elif not any(ip in network for network in PRIVATE):
                    raise ValueError("请指定有效的局域网地址")
                host=SecureHost(ip,0,Projects(),store=Pairing(dashboard.project_file().with_name("pairing.bin")),
                                defer_listen=self.check_on_start or (not self.ip and ip.is_loopback))
                try:
                    self.ready.put(Dashboard(host, initial=self.initial))
                except Exception:
                    host.server_close()
                    host.projects.close()
                    raise
            except Exception as exc:
                self.ready.put(exc)
        threading.Thread(target=worker,daemon=True).start()

    def check_address(self, force=False):
        if self.ip is not None or (not self.check_on_start and not self.network_lost):
            return True
        now = time.monotonic()
        if self.finding_ip or (not force and now < self.next_address_check):
            return not self.network_lost
        self.next_address_check = now + 3
        host = self.panel.host
        if not self.network_lost:
            if address_assigned(host.server_address[0]):
                return True
            self.network_lost = True
            log.warning("原局域网地址 %s 已失效，正在重新查找网卡",host.server_address[0])
            self.reopen_code = self.expanded
            self.expand_code(False)
            self.matrix = None
            self.notice.pack_forget()
            self.firewall_result = None
            self.firewall_link.config(text="重新连接中…",state="disabled")
            self.endpoint.config(text="等待可用的局域网地址")
            if self.listening:
                host.shutdown()
                self.listening = False
            host.socket.close()
        if not self.checking_firewall:
            self.finding_ip = True
            def worker():
                try:
                    ip = lan_ip()
                except OSError:
                    ip = None
                self.ready.put(("address",ip))
            threading.Thread(target=worker,daemon=True).start()
        return False

    def change_address(self, ip):
        self.finding_ip = False
        self.next_address_check = time.monotonic() + 3
        if not ip or not any(ip in subnet for subnet in PRIVATE):
            return
        host = self.panel.host
        original = host.server_address[0]
        try:
            host.rebind(ip)
        except OSError as exc:
            log.warning("无法绑定新地址，稍后重试 · %s",exc)
            return
        self.network_lost = False
        log.info("局域网地址已更新 · %s → %s",original,ip)
        if host.token and not host.relay and original != str(ip):
            log.warning("配对仍保留。如果手机仍使用原地址且未启用远程连接，可能需要重新扫码")
        if self.check_on_start:
            self.check_firewall()
        else:
            host.server_activate()
            self.listen()

    def listen(self):
        if self.listening or not self.check_address(force=True):
            return
        host = self.panel.host
        if self.check_on_start:
            try:
                host.server_activate()
            except OSError as exc:
                self.endpoint.config(text="局域网启动失败")
                log.error("无法启动局域网监听 · %s",exc)
                return
        threading.Thread(target=host.serve_forever,kwargs={"poll_interval":.2},daemon=True).start()
        self.listening = True
        endpoint = f"{host.server_address[0]}:{host.server_port}"
        self.endpoint.config(text="局域网服务运行中  ·  "+endpoint)
        self.connection.config(state="normal")
        log.info("局域网服务已启动 · %s",endpoint)

    def check_firewall(self, consent=None):
        if self.checking_firewall or not self.panel or self.ending or not self.check_address(force=True):
            return
        self.checking_firewall = True
        self.firewall_link.config(text="正在检查…",state="disabled")
        self.notice_action.config(state="disabled")
        self.notice_skip.config(state="disabled")
        if consent:
            self.notice_text.config(text="正在核对网络并申请 Windows 管理员授权…")
        elif not self.listening:
            self.desc.config(text="正在检查 Windows 防火墙…")
            self.endpoint.config(text="正在检查局域网权限…")
        ip,port = self.panel.host.server_address
        def worker():
            self.ready.put(firewall.check(ip,port,consent))
        threading.Thread(target=worker,daemon=True).start()

    def allow_firewall(self):
        result = self.firewall_result
        if result and result.state in ("missing","cancelled","failed"):
            self.check_firewall(firewall.Check("missing",result.interface,result.index))

    def open_network_settings(self):
        import os
        try:
            os.startfile("ms-settings:network-status")
        except OSError:
            self.alert("请打开 Windows 设置中的「网络和 Internet」查看当前网络属性。")

    def skip_firewall(self):
        self.notice.pack_forget()
        self.listen()
        self.firewall_link.config(text="检查防火墙")
        log.info("已关闭防火墙提示")

    def show_firewall(self, result):
        self.checking_firewall = False
        if not self.check_address(force=True):
            return
        self.firewall_result = result
        state = result.state
        messages = {
            "allowed":"当前网络已放行轻连",
            "disabled":"当前网络未启用 Windows 防火墙",
            "missing":"未找到当前程序的防火墙放行规则",
            "cancelled":"已取消管理员授权，未添加规则",
            "failed":"未能确认放行，请重试或联系管理员",
            "blocked":"存在阻止轻连的规则，请在 Windows 防火墙中核对",
            "custom":"存在自定义网络限制，请核对防火墙设置",
            "public":"当前为公用网络。仅在信任此网络时，将其设为专用后重新检查。",
            "policy":"当前网络由系统策略管理，请联系管理员",
            "unknown":"防火墙检查未完成，仍可尝试连接",
        }
        message = messages[state]
        ok = state in ("allowed","disabled")
        prompt = state in ("missing","cancelled","failed")
        (log.info if ok else log.warning)("防火墙 · %s · %s",result.interface,message)
        self.firewall_link.config(text="防火墙已放行" if state=="allowed" else "检查防火墙",state="normal")
        self.notice.pack_forget()
        self.network_settings.pack_forget()
        if state=="public":
            self.network_settings.pack(side="right",after=self.notice_action)
        elif not prompt:
            self.listen()
        if ok:
            return
        if prompt:
            message += "\n仅允许专用网络（"+result.interface+"）同一子网内的设备通过 TCP 连接此程序。"
        self.notice_text.config(text=message)
        self.notice_action.config(text="允许连接" if prompt else "重新检查",state="normal",
                                  command=self.allow_firewall if prompt else self.check_firewall)
        self.notice_skip.config(text="跳过" if prompt or not self.listening else "关闭",state="normal")
        self.notice.pack(fill="x",after=self.hero,pady=(0,self.u(6)))
        if not self.listening:
            self.endpoint.config(text="等待局域网授权")

    def tick(self):
        if self.ending:
            return
        try:
            if not self.ready.empty():
                item=self.ready.get_nowait()
                self.starting=False
                if isinstance(item,firewall.Check):
                    self.show_firewall(item)
                elif isinstance(item,tuple) and item[0]=="address":
                    self.change_address(item[1])
                elif isinstance(item,Exception):
                    log.error("服务启动失败 · %s",item)
                    self.badge.config(text="服务未启动",fg="#a23c26")
                    self.phone.config(image=self.icon("phone","#c6392e"))
                    self.desc.config(text="请在运行日志中查看原因")
                    self.endpoint.config(text="服务启动失败")
                    self.connection.config(text="重新启动",state="normal")
                else:
                    self.panel=item
                    host=item.host
                    host.start_relay()
                    self.add_button.config(state="normal")
                    if not self.ip and host.server_address[0]=="127.0.0.1":
                        self.network_lost=True
                        self.endpoint.config(text="局域网暂不可用  ·  可使用远程连接")
                    if self.check_on_start:
                        self.firewall_link.pack(side="left",padx=self.u(7))
                        self.check_firewall()
                    else:
                        self.listen()
            if self.panel:
                self.check_address()
                self.update_panel()
            self.drain()
        finally:
            if not self.ending:
                self.tick_timer = self.root.after(500,self.tick)

    def update_panel(self):
        if self.last_error!=self.panel.warning:
            self.last_error=self.panel.warning
            if self.last_error:
                messagebox.showwarning("项目记录未保存",self.last_error,parent=self.root)
        state=self.panel.state()
        rows=(state["projects"],state["recent"],state["unavailable"])
        if self.rows!=rows:
            self.rows=rows
            self.draw_rows(*rows)
        relay=self.panel.host.relay
        self.remote_button.config(text="远程连接 · "+(relay.status if relay else "未启用"))
        self.remote.refresh()
        if self.network_lost and not state["paired"]:
            self.badge.config(text="等待配对",fg=MUTED)
            self.desc.config(text="局域网暂不可用，可在「远程连接」中生成配对密钥")
            self.connection.config(text="显示配对码",state="disabled")
            return
        if not self.listening and not state["paired"]:
            self.badge.config(text="正在启动" if self.checking_firewall else "等待局域网授权")
            note = "点「允许连接」后，请确认系统授权"
            if self.firewall_result and self.firewall_result.state=="public":
                note = "公用网络下不会申请防火墙放行"
            self.desc.config(text="正在检查 Windows 防火墙…" if self.checking_firewall else note)
            self.connection.config(text="显示配对码",state="disabled")
            return
        presence=state["presence"]
        labels={"online":"手机在线","waiting":"等待配对","background":"手机在后台",
                "offline":"手机已离线","idle":"已配对 · 暂无活动"}
        if self.presence!=presence:
            self.presence=presence
            log.info(labels[presence])
        title=labels[presence]
        color={"online":"#0caa75","background":"#db9724","idle":MUTED,"offline":MUTED,"waiting":ACCENT}[presence]
        if self.matrix is not state["qr"]:
            self.matrix=state["qr"]
            self.expand_code((self.expanded or self.reopen_code) and bool(self.matrix))
            self.reopen_code = False
        if state["paired"]:
            self.connection.config(state="normal")
            age=state["age"]
            elapsed="等待重连" if age is None else "刚刚" if age<5 else f"{age} 秒前" if age<60 else f"{age//60} 分钟前"
            note={"online":"已通过远程连接" if state["remote"] else "已通过局域网连接","background":"返回前台自动检查连接",
                  "offline":"已保留配对，等待重连","idle":"手机可能已熄屏或离线"}[presence]
            detail="已恢复配对，等待手机自动重连" if age is None else f"{note}  ·  上次联系 {elapsed}"
            host=self.panel.host
            if self.network_lost and not state["remote"]:
                detail="正在查找新的局域网地址，已有配对已保留"
            elif (presence in ("idle","offline") and not relay and host.record and host.record.get("address")
                  and host.record["address"]!=host.server_address[0]):
                detail="电脑地址已变化，若手机仍离线请重新扫码"
            action="解除配对"
        elif self.matrix:
            left=state["remaining"]
            detail=f"远程连接可用密钥配对  ·  局域网扫码 {left//60:02d}:{left%60:02d}"
            action="收起配对码" if self.expanded else "显示配对码"
        else:
            title="配对码已过期"
            detail="刷新配对码后，用手机重新扫码"
            color="#db9724"
            action="刷新配对码"
        self.phone.config(image=self.icon("phone",color))
        self.badge.config(text=title,fg=INK)
        self.desc.config(text=detail)
        self.connection.config(text=action)

    def draw_rows(self, projects, recent, unavailable):
        u=self.u
        for w in self.entries.winfo_children():
            w.destroy()
        term=self.query.get().strip().casefold()
        total=len(projects)
        if term:
            projects=[p for p in projects if term in p["name"].casefold() or term in p["path"].casefold() or term in p["engine"]]
            recent=[p for p in recent if term in p.casefold()]
            unavailable=[(p,e) for p,e in unavailable if term in p.casefold() or term in e]
        count=f"{len(projects)} / {total}" if term else str(total)
        self.count.config(text="共享项目   "+count)
        if term and not (projects or recent or unavailable):
            self.text(self.entries,"没有符合条件的项目",15,MUTED).pack(pady=u(40))
        elif not term and not projects and not unavailable:
            self.text(self.entries,"还没有共享项目",16,INK,True).pack(pady=(u(40),u(6)))
            self.text(self.entries,"选择 Codex 或 OpenCode 并添加文件夹后，手机会自动同步列表。",13,MUTED).pack(pady=(0,u(35)))
        def draw(name,path,action,title,active=False,item=None,missing=False,engine="codex"):
            line=tk.Frame(self.entries,bg=WHITE)
            line.pack(fill="x",padx=u(7),pady=u(17))
            if item:
                key=item["id"]
                shown=item["visible"]
                def menu():
                    popup=tk.Menu(line,tearoff=False,font=self.font(14))
                    access=("关闭项目文件上传" if item["uploads"] else "开启项目文件上传…") if item["followsCodex"] else (
                            "设为只读" if item["writable"] else "开启读写与手机审批…")
                    popup.add_command(label=access,
                                      command=lambda:self.change_access(item), state="normal" if shown else "disabled")
                    popup.add_command(label="关闭项目文件下载" if item["downloads"] else "开启项目文件下载…",
                                      command=lambda:self.change_downloads(item), state="normal" if shown else "disabled")
                    popup.add_separator()
                    popup.add_command(label="移除项目…",command=lambda:self.remove(key,name))
                    try:
                        popup.tk_popup(more.winfo_rootx(),more.winfo_rooty()+more.winfo_height())
                    finally:
                        popup.grab_release()
                more=self.button(line,"",menu)
                more.configure(bg=WHITE,image=self.icon("more",MUTED),padx=u(10),pady=u(7))
                more.pack(side="right",padx=(u(10),0))
                switch=tk.Label(line,image=self.icon("on" if shown else "off"),bd=0,padx=0,pady=0,
                                bg=WHITE,cursor="hand2",takefocus=True)
                switch.pack(side="right")
                caption=self.text(line,"在手机端显示" if shown else "手机端已隐藏",13,ACCENT if shown else MUTED)
                caption.config(cursor="hand2")
                caption.pack(side="right",padx=u(9))
                def toggle(e):
                    try:
                        self.panel.set_visible(key,not shown)
                        self.update_panel()
                    except Problem as exc:
                        self.alert(exc.text)
                for control in (switch,caption):
                    control.bind("<Button-1>",toggle)
                    control.bind("<space>",toggle)
                    control.bind("<Return>",toggle)
                switch.bind("<FocusIn>",lambda e:switch.config(bg=WASH))
                switch.bind("<FocusOut>",lambda e:switch.config(bg=WHITE))
            else:
                if missing:
                    self.button(line,"移除",lambda:self.forget_unavailable(path,engine)).pack(side="right",padx=(u(8),0))
                self.button(line,title,action).pack(side="right",padx=(u(12),0))
            glyph=tk.Label(line,image=self.icon("folder"),bg=WHITE,bd=0,padx=0,pady=0)
            glyph.pack(side="left",padx=(0,u(12)))
            meta=tk.Frame(line,bg=WHITE)
            meta.pack(fill="x",expand=True,side="left")
            if item:
                if item["followsCodex"]:
                    name += "  ·  跟随 Codex"
                    if item["uploads"]:
                        name += "  ·  可上传"
                else:
                    name += "  ·  读写" if item["writable"] else "  ·  只读"
                if item["downloads"]:
                    name += "  ·  可下载"
                if item.get("approvalThread"):
                    name += "  ·  等待手机审批"
                elif active:
                    name += "  ·  回复中"
            self.text(meta,name,15,INK,True).pack(anchor="w",fill="x")
            detail=self.text(meta,path,12,MUTED)
            detail.pack(anchor="w",fill="x")
            detail.bind("<Configure>",lambda e:detail.config(wraplength=max(100,e.width-5)))
            tk.Frame(self.entries,bg=LINE,height=1).pack(fill="x",padx=u(18))
        for p in projects:
            name=p["name"] if p["engine"]=="opencode" else p["name"]+"  ·  Codex"
            draw(name,p["path"],None,None,p["busy"],p)
        if unavailable:
            self.text(self.entries,"目录暂不可用",15,"#a05b1c",True).pack(anchor="w",padx=u(8),pady=(u(18),u(4)))
            for path,engine in unavailable:
                name=(Path(path).name or path)+(" · OpenCode" if engine=="opencode" else " · Codex")
                draw(name,path,lambda p=path,e=engine:self.retry(p,e),"重试",missing=True,engine=engine)
        if recent:
            self.text(self.entries,"最近使用",15,MUTED,True).pack(anchor="w",padx=u(20),pady=(u(18),u(4)))
            for path in recent:
                draw(Path(path).name or path,path,lambda p=path:self.add(p),"重新添加")

    def retry(self,path,engine="codex"):
        try:
            self.panel.retry(path,engine)
            self.update_panel()
        except (OSError,ValueError,RuntimeError,Problem) as exc:
            self.alert(exc.text if isinstance(exc,Problem) else "目录仍不可用，请检查磁盘或文件夹位置。")

    def forget_unavailable(self,path,engine="codex"):
        if messagebox.askyesno("移除记录",f"从轻连移除此目录的记录？\n{path}",parent=self.root):
            self.panel.forget_unavailable(path,engine)
            self.update_panel()

    def add_menu(self):
        if self.panel:
            try:
                self.tool_menu.tk_popup(self.add_button.winfo_rootx(),
                                        self.add_button.winfo_rooty()+self.add_button.winfo_height())
            finally:
                self.tool_menu.grab_release()

    def add(self,path=None,*,engine="codex"):
        tool="OpenCode" if engine=="opencode" else "Codex"
        if not path and engine=="opencode":
            from opencode_bridge import find_opencode
            try:
                find_opencode()
            except Problem as exc:
                self.alert(exc.text)
                return
        path=path or filedialog.askdirectory(parent=self.root,title=f"选择 {tool} 项目文件夹",mustexist=True)
        if not path:
            return
        try:
            self.panel.add(path,engine=engine)
            if self.search_box.winfo_manager():
                self.close_search()
            self.page(0)
            self.update_panel()
            self.canvas.yview_moveto(0)
        except (OSError,Problem) as exc:
            self.alert(exc.text if isinstance(exc,Problem) else "无法访问项目文件夹，请重新选择。")

    def change_downloads(self,item):
        enabled = not item["downloads"]
        if enabled and not messagebox.askyesno("开启项目文件下载",item["name"]+"\n"+item["path"]+
                "\n\n已配对的手机将能浏览和下载此目录及子目录中的普通文件，包括已有文件。"
                "请先移出敏感资料。下载权限独立于聊天权限。\n\n确认开启？",parent=self.root,default="no"):
            return
        try:
            self.panel.set_downloads(item["id"], enabled)
            self.update_panel()
        except Problem as exc:
            self.alert(exc.text)

    def change_access(self, item):
        enabled=not item["writable"]
        if enabled and item["followsCodex"]:
            if not messagebox.askyesno("开启项目文件上传",item["name"]+"\n"+item["path"]+
                    "\n\n手机发送的普通附件会直接保存在项目的新文件夹中。聊天仍使用电脑上的 Codex 配置。\n\n确认开启？",parent=self.root,default="no"):
                return
        elif enabled:
            if not messagebox.askyesno("开启项目读写",item["name"]+"\n"+item["path"]+"\n\nOpenCode 写入文件和执行命令前会请求手机确认。"+
                    "\n手机发送的普通附件会直接保存在项目的新文件夹中。批准的命令可能影响项目外的文件。请只为可信项目开启。\n\n确认开启？",parent=self.root,default="no"):
                return
        try:
            self.panel.set_writable(item["id"],enabled)
            self.update_panel()
        except Problem as exc:
            self.alert(exc.text)

    def remove(self,key,name="此项目"):
        if not messagebox.askyesno("移除项目",f"从轻连移除「{name}」？\n电脑文件和工具中的历史会话将保留。",parent=self.root):
            return
        try:
            self.panel.remove(key,forget=True)
            self.update_panel()
        except Problem as exc:
            self.alert(exc.text)

    def renew_code(self):
        paired=self.panel.state()["paired"]
        if paired and not messagebox.askyesno(
                "解除配对","解除后，手机需要重新配对才能访问共享项目。",parent=self.root):
            return
        if self.panel.state()["paired"]!=paired:
            self.update_panel()
            return
        try:
            self.panel.renew()
        except OSError:
            self.alert("解除失败，配对记录仍然有效，请检查 data 目录权限或关闭轻连。")
            return
        self.update_panel()
        if not paired:
            self.expand_code(True)

    def callback_error(self,kind,exc,tb):
        self.alert("窗口操作失败 · "+kind.__name__+"  "+str(exc))

    def alert(self,text):
        log.warning(text)
        messagebox.showwarning("轻连",text,parent=self.root)

    def hide(self):
        if self.ending:
            return
        if not self.tray or not self.tray.available:
            if messagebox.askyesno("轻连", "系统托盘暂不可用。要退出轻连并停止手机连接吗？"
                                   "\n选「否」将最小化到任务栏。", parent=self.root):
                self.quit()
            else:
                self.root.iconify()
            return
        self.was_maximized = self.root.state() == "zoomed"
        self.root.withdraw()
        log.info("已隐藏至系统托盘，服务继续运行")

    def restore(self):
        if self.ending:
            return
        hidden = self.root.state() == "withdrawn"
        self.root.deiconify()
        if hidden and self.was_maximized:
            self.root.state("zoomed")
        self.root.lift()
        self.root.focus_force()
        if self.tray:
            from windows_tray import foreground
            foreground(int(self.root.frame(), 16))

    def quit(self):
        if self.ending:
            return
        if self.panel and any(p["busy"] for p in self.panel.state()["projects"]):
            self.restore()
            if not messagebox.askyesno("退出轻连","仍有会话正在回复。确定要中断并退出吗？",parent=self.root):
                return
        self.ending=True
        if self.tick_timer is not None:
            self.root.after_cancel(self.tick_timer)
        if self.tray:
            self.tray.close()
        self.root.withdraw()
        self.stop_host()
        log.removeHandler(self.logs)
        self.root.destroy()

    def stop_host(self):
        if self.panel:
            host=self.panel.host
            try:
                if self.listening:
                    host.shutdown()
                host.server_close()
            finally:
                host.projects.close()
                self.panel=None


def launch(projects,ip):
    ctypes.windll.user32.SetProcessDPIAware()
    from windows_tray import restore_existing
    if not projects and not ip and restore_existing(dashboard.project_file()):
        return
    root=tk.Tk()
    window=Window(root,projects,ip)
    try:
        root.mainloop()
    finally:
        window.stop_host()
        if window.tray:
            window.tray.close()
