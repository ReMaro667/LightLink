"""Windows notification icon. Its hidden owner shares Tk's GUI thread and message loop."""
import ctypes as c
from collections import deque
from ctypes import wintypes as w
import hashlib
import logging
import os

log = logging.getLogger("lightlink")
user = c.WinDLL("user32", use_last_error=True)
shell = c.WinDLL("shell32", use_last_error=True)
WNDPROC = c.WINFUNCTYPE(w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
WM_TRAY, WM_RESTORE = 0x8001, 0x8002
WM_CONTEXTMENU, WM_LBUTTONUP, WM_RBUTTONUP = 0x7B, 0x202, 0x205
NIN_SELECT, NIN_KEYSELECT = 0x400, 0x401
NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETFOCUS, NIM_SETVERSION = range(5)
OPEN, EXIT = 1, 2
GWLP_WNDPROC = -4


class IconData(c.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT),
        ("uCallbackMessage", w.UINT), ("hIcon", w.HICON), ("szTip", w.WCHAR * 128),
        ("dwState", w.DWORD), ("dwStateMask", w.DWORD), ("szInfo", w.WCHAR * 256),
        ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
        ("guidItem", c.c_byte * 16), ("hBalloonIcon", w.HICON),
    ]


def bind(name, result, *args):
    fn = getattr(user, name)
    fn.restype, fn.argtypes = result, args
    return fn


create = bind("CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
              c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
set_proc = bind("SetWindowLongPtrW", w.LPVOID, w.HWND, c.c_int, w.LPVOID)
call = bind("CallWindowProcW", w.LPARAM, w.LPVOID, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
find = bind("FindWindowW", w.HWND, w.LPCWSTR, w.LPCWSTR)
post = bind("PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
foreground = bind("SetForegroundWindow", w.BOOL, w.HWND)
load_icon = bind("LoadImageW", w.HICON, w.HINSTANCE, w.LPCWSTR, w.UINT, c.c_int, c.c_int, w.UINT)
destroy_icon = bind("DestroyIcon", w.BOOL, w.HICON)
destroy = bind("DestroyWindow", w.BOOL, w.HWND)
create_menu = bind("CreatePopupMenu", w.HMENU)
append = bind("AppendMenuW", w.BOOL, w.HMENU, w.UINT, w.WPARAM, w.LPCWSTR)
popup = bind("TrackPopupMenu", w.UINT, w.HMENU, w.UINT, c.c_int, c.c_int, c.c_int, w.HWND, w.LPVOID)
destroy_menu = bind("DestroyMenu", w.BOOL, w.HMENU)
cursor = bind("GetCursorPos", w.BOOL, c.POINTER(w.POINT))
taskbar_created = bind("RegisterWindowMessageW", w.UINT, w.LPCWSTR)("TaskbarCreated")
notify = shell.Shell_NotifyIconW
notify.argtypes, notify.restype = (w.DWORD, c.POINTER(IconData)), w.BOOL


def owner_name(cache):
    # Separate portable copies have independent settings and can run side by side.
    key = os.path.normcase(str(cache.resolve())).encode("utf-8")
    return "LightLink.Tray." + hashlib.sha256(key).hexdigest()[:24]


def restore_existing(cache):
    hwnd = find("Static", owner_name(cache))
    return bool(hwnd and post(hwnd, WM_RESTORE, 0, 0))


class Tray:
    def __init__(self, root, cache, icon, show, quit_app):
        self.root, self.show, self.quit_app = root, show, quit_app
        self.callback = WNDPROC(self.dispatch)
        self.pending = deque()
        self.timer = None
        self.old_proc = self.retry = None
        self.available = False
        # A message-only window would miss Explorer's TaskbarCreated broadcast.
        hwnd = create(0, "Static", owner_name(cache), 0x80000000, 0, 0, 0, 0, None, None, None, None)
        if not hwnd:
            raise c.WinError(c.get_last_error())
        self.data = IconData(cbSize=c.sizeof(IconData), hWnd=hwnd, uID=1, uVersion=4,
                             uFlags=0x87, uCallbackMessage=WM_TRAY, szTip="轻连 · LightLink")
        try:
            self.old_proc = set_proc(hwnd, GWLP_WNDPROC, self.callback)
            if not self.old_proc:
                raise c.WinError(c.get_last_error())
            size = user.GetSystemMetrics(49)  # SM_CXSMICON
            self.data.hIcon = load_icon(None, str(icon), 1, size, size, 0x10)  # LR_LOADFROMFILE
            if not self.data.hIcon:
                # Source checkout before the first EXE build.
                self.data.hIcon = load_icon(None, c.cast(32512, w.LPCWSTR), 1, size, size, 0)
            if not self.data.hIcon:
                raise c.WinError(c.get_last_error())
            self.register()
            self.poll()
        except Exception:
            self.close()
            raise

    def register(self):
        if self.retry:
            self.root.after_cancel(self.retry)
            self.retry = None
        if not self.data.hWnd:
            return
        self.available = bool(notify(NIM_ADD, self.data) or notify(NIM_MODIFY, self.data))
        if self.available:
            notify(NIM_SETVERSION, self.data)
        else:
            if self.root.state() == "withdrawn":
                self.show()
            self.retry = self.root.after(3000, self.register)

    def menu(self):
        hwnd = self.data.hWnd
        menu = create_menu()
        if not menu:
            self.show()
            return
        try:
            append(menu, 0, OPEN, "打开轻连")
            append(menu, 0x800, 0, None)
            append(menu, 0, EXIT, "退出轻连")
            point = w.POINT()
            cursor(c.byref(point))
            foreground(hwnd)
            # TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON
            choice = popup(menu, 0x182, point.x, point.y, 0, hwnd, None)
            post(hwnd, 0, 0, 0)
        finally:
            destroy_menu(menu)
        if choice == OPEN:
            self.show()
        elif choice == EXIT:
            self.quit_app()
        else:
            notify(NIM_SETFOCUS, self.data)

    def poll(self):
        self.timer = None
        try:
            while self.pending and self.data.hWnd:
                self.pending.popleft()()
        finally:
            if self.data.hWnd:
                self.timer = self.root.after(100, self.poll)

    def dispatch(self, hwnd, message, wp, lp):
        # Never re-enter _tkinter from a ctypes window procedure, even via after_idle.
        try:
            if message == WM_TRAY:
                event = lp & 0xffff
                if event in (NIN_SELECT, NIN_KEYSELECT, WM_LBUTTONUP):
                    self.pending.append(self.show)
                elif event in (WM_CONTEXTMENU, WM_RBUTTONUP):
                    self.pending.append(self.menu)
                return 0
            if message == WM_RESTORE:
                self.pending.append(self.show)
                return 0
            if taskbar_created and message == taskbar_created:
                self.available = False
                self.pending.append(self.register)
                return 0
            if message == 0x10:  # Only the app may destroy this hidden owner.
                return 0
            return call(self.old_proc, hwnd, message, wp, lp)
        except Exception:
            log.exception("托盘操作失败")
            return 0

    def close(self):
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.pending.clear()
        if self.retry:
            self.root.after_cancel(self.retry)
            self.retry = None
        hwnd = self.data.hWnd
        if not hwnd:
            return
        notify(NIM_DELETE, self.data)
        self.available = False
        if self.old_proc:
            set_proc(hwnd, GWLP_WNDPROC, self.old_proc)
        destroy(hwnd)
        self.data.hWnd = None
        if self.data.hIcon:
            destroy_icon(self.data.hIcon)
            self.data.hIcon = None
