"""Client tối giản cho RouterOS API (cổng 8728 / 8729-SSL). Chỉ dùng thư viện chuẩn."""
import hashlib
import socket
import ssl


class RouterOSError(Exception):
    pass


class RouterOS:
    def __init__(self, host, port=8728, username="", password="", timeout=6, use_ssl=False):
        self.host = host
        self.port = int(port)
        self.timeout = timeout
        raw = socket.create_connection((host, self.port), timeout=timeout)
        if use_ssl:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            ctx.set_ciphers("ALL:@SECLEVEL=0")
            raw = ctx.wrap_socket(raw, server_hostname=host)
        self.sock = raw
        self.sock.settimeout(timeout)
        self._login(username, password)

    # ---------- mã hoá độ dài ----------
    @staticmethod
    def _enc_len(n):
        if n < 0x80:
            return bytes([n])
        if n < 0x4000:
            return (n | 0x8000).to_bytes(2, "big")
        if n < 0x200000:
            return (n | 0xC00000).to_bytes(3, "big")
        if n < 0x10000000:
            return (n | 0xE0000000).to_bytes(4, "big")
        return b"\xf0" + n.to_bytes(4, "big")

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise RouterOSError("mất kết nối tới router")
            buf += chunk
        return buf

    def _read_len(self):
        b = self._recv_exact(1)[0]
        if b < 0x80:
            return b
        if b < 0xC0:
            return ((b & 0x3F) << 8) | self._recv_exact(1)[0]
        if b < 0xE0:
            return ((b & 0x1F) << 16) | int.from_bytes(self._recv_exact(2), "big")
        if b < 0xF0:
            return ((b & 0x0F) << 24) | int.from_bytes(self._recv_exact(3), "big")
        return int.from_bytes(self._recv_exact(4), "big")

    def _write_sentence(self, words):
        data = b""
        for w in words:
            wb = w.encode("utf-8")
            data += self._enc_len(len(wb)) + wb
        data += b"\x00"
        self.sock.sendall(data)

    def _read_sentence(self):
        words = []
        while True:
            n = self._read_len()
            if n == 0:
                return words
            words.append(self._recv_exact(n).decode("utf-8", "replace"))

    # ---------- lệnh ----------
    def talk(self, command, *args):
        """Gửi lệnh, trả về (danh sách bản ghi !re, thuộc tính của !done)."""
        self._write_sentence([command, *args])
        rows, done = [], {}
        while True:
            sentence = self._read_sentence()
            if not sentence:
                continue
            kind, attrs = sentence[0], {}
            for w in sentence[1:]:
                if w.startswith("="):
                    k, _, v = w[1:].partition("=")
                    attrs[k] = v
            if kind == "!re":
                rows.append(attrs)
            elif kind == "!done":
                done = attrs
                return rows, done
            elif kind == "!trap":
                # đọc tiếp tới !done rồi báo lỗi
                msg = attrs.get("message", "lỗi không rõ")
                while self._read_sentence()[:1] != ["!done"]:
                    pass
                raise RouterOSError(msg)
            elif kind == "!fatal":
                raise RouterOSError(" ".join(sentence[1:]) or "fatal")
            elif kind == "!empty":
                continue

    def print(self, path, *args):
        rows, _ = self.talk(path.rstrip("/") + "/print", *args)
        return rows

    def _login(self, username, password):
        try:
            _, done = self.talk("/login", f"=name={username}", f"=password={password}")
        except RouterOSError as e:
            raise RouterOSError(f"đăng nhập thất bại: {e}")
        if "ret" in done:  # RouterOS < 6.43: kiểu challenge MD5
            chal = bytes.fromhex(done["ret"])
            md = hashlib.md5(b"\x00" + password.encode() + chal).hexdigest()
            try:
                self.talk("/login", f"=name={username}", f"=response=00{md}")
            except RouterOSError as e:
                raise RouterOSError(f"đăng nhập thất bại: {e}")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
