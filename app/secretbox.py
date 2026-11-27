"""Mã hoá mật khẩu router khi lưu vào DB, chỉ dùng thư viện chuẩn.

Cách làm: dòng khoá sinh từ HMAC-SHA256(khoá, nonce || bộ đếm) rồi XOR với dữ liệu,
kèm thẻ HMAC-SHA256 để phát hiện dữ liệu bị sửa (encrypt-then-MAC).
Khoá gốc nằm ở /data/secret.key (tự tạo lần đầu) hoặc biến môi trường ROSPATROL_SECRET.
"""
import base64
import hashlib
import hmac
import os

PREFIX = "enc1:"


class SecretBox:
    def __init__(self, data_dir, env_secret=""):
        if env_secret:
            master = hashlib.sha256(env_secret.encode()).digest()
        else:
            path = os.path.join(data_dir, "secret.key")
            if os.path.exists(path):
                with open(path, "rb") as f:
                    master = f.read()
            else:
                master = os.urandom(32)
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(master)
        self.k_enc = hmac.new(master, b"enc", hashlib.sha256).digest()
        self.k_mac = hmac.new(master, b"mac", hashlib.sha256).digest()

    def _stream(self, nonce, n):
        out, ctr = b"", 0
        while len(out) < n:
            out += hmac.new(self.k_enc, nonce + ctr.to_bytes(8, "big"), hashlib.sha256).digest()
            ctr += 1
        return out[:n]

    def encrypt(self, text):
        if not text:
            return ""
        if text.startswith(PREFIX):
            return text
        pt = text.encode()
        nonce = os.urandom(16)
        ct = bytes(a ^ b for a, b in zip(pt, self._stream(nonce, len(pt))))
        tag = hmac.new(self.k_mac, nonce + ct, hashlib.sha256).digest()[:16]
        return PREFIX + base64.b64encode(nonce + ct + tag).decode()

    def decrypt(self, value):
        if not value:
            return ""
        if not value.startswith(PREFIX):
            return value  # dữ liệu cũ chưa mã hoá
        raw = base64.b64decode(value[len(PREFIX):])
        nonce, ct, tag = raw[:16], raw[16:-16], raw[-16:]
        good = hmac.new(self.k_mac, nonce + ct, hashlib.sha256).digest()[:16]
        if not hmac.compare_digest(tag, good):
            raise ValueError("không giải mã được mật khẩu (sai khoá secret.key?)")
        return bytes(a ^ b for a, b in zip(ct, self._stream(nonce, len(ct)))).decode()
