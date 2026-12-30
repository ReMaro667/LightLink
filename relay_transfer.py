"""Portable, password-protected relay preset. Never transport phone credentials."""
import base64
import json
import os
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from relay_client import validate_setup


HEADER = b"LightLink-Relay-1\n"
MAX_BYTES = 4096


def new_transfer(directory, preset):
    """Create a unique file without keeping the new passphrase on disk."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    password = "-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(4))
    path = Path(directory)/("LightLink-"+secrets.token_hex(4)+".llrelay")
    export_preset(path, preset, password)
    return path, password


def _cipher(password, salt):
    if not 12 <= len(password.strip()) <= 256 or len(password)>256:
        raise ValueError("请使用 12 至 256 个字符的迁移口令")
    kdf = Argon2id(salt=salt, length=32, iterations=3, lanes=4, memory_cost=65536)
    return Fernet(base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8"))))


def export_preset(path, preset, password):
    path = Path(path)
    if path.suffix.lower() != ".llrelay":
        raise ValueError("请使用 .llrelay 文件扩展名")
    record = validate_setup(preset["origin"], preset["secret"])
    salt = secrets.token_bytes(16)
    payload = _cipher(password, salt).encrypt(json.dumps(record).encode())
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(HEADER + salt + payload)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            name.replace(path)
        finally:
            tmp.close()
            name.unlink(missing_ok=True)


def import_preset(path, password):
    with Path(path).open("rb") as src:
        raw = src.read(MAX_BYTES+1)
    if not raw.startswith(HEADER) or not len(HEADER)+16 < len(raw) <= MAX_BYTES:
        raise ValueError("请选择由轻连导出的 .llrelay 文件")
    body = raw[len(HEADER):]
    try:
        plain = _cipher(password, body[:16]).decrypt(body[16:])
    except InvalidToken:
        raise ValueError("迁移口令不正确或文件已损坏") from None
    record = json.loads(plain)
    if not isinstance(record, dict):
        raise ValueError("中转配置格式有误")
    return validate_setup(record.get("origin"), record.get("secret"))
