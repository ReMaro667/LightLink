"""One local, user-bound pairing beside the portable EXE."""
import ctypes
import json
import os
from ctypes import wintypes as win
from pathlib import Path
from tempfile import NamedTemporaryFile


class Blob(ctypes.Structure):
    _fields_ = [("size", win.DWORD), ("data", ctypes.c_void_p)]


def protect(data, *, decrypt=False):
    # Current Windows logon only. No machine-wide flag, no UI prompts.
    buf = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(buf))
    target = Blob()
    api = ctypes.WinDLL("crypt32", use_last_error=True)
    call = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(target.data))


class Pairing:
    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return None
        return json.loads(protect(raw, decrypt=True))

    def save(self, record):
        encrypted = protect(json.dumps(record).encode())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as tmp:
            name = Path(tmp.name)
            try:
                tmp.write(encrypted)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp.close()
                name.replace(self.path)
            finally:
                tmp.close()
                name.unlink(missing_ok=True)

    def clear(self):
        self.path.unlink(missing_ok=True)
