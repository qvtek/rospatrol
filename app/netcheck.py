"""Máy chạy RosPatrol có ra được Internet không.

Khi mạng chỗ đặt RosPatrol mất, mọi router/AP ở xa cùng không đọc được. Lúc đó không phải các điểm kia rớt,
nên vòng đọc hỏi NetCheck trước khi báo rớt: mạng phía mình đang mất thì bỏ qua lần đọc lỗi đó
(không báo, không ghi là mất kết nối), có mạng lại thì đọc tiếp như thường.

Cách thử: mở kết nối TCP tới vài địa chỉ cố định (mặc định 1.1.1.1:443, 8.8.8.8:443, 9.9.9.9:443), chỉ cần một
cái được là coi như có mạng. Dùng cổng 443 vì cổng 53 hay bị router chuyển về Pi-hole trong nhà, mất mạng vẫn
kết nối được. Kết quả giữ 20 giây. Chỉ bật sau khi đã thử được ít nhất một lần, để máy cố tình không cho ra
Internet (mọi thiết bị đều trong LAN) không bao giờ bị chặn hết cảnh báo.
"""
import socket
import threading
import time

DEFAULT_HOSTS = "1.1.1.1:443,8.8.8.8:443,9.9.9.9:443"


def parse_hosts(spec):
    """'1.1.1.1:443,8.8.8.8:443' -> [(host, port)]. 'off' hoặc rỗng -> [] (tắt)."""
    spec = (spec or "").strip()
    if not spec or spec.lower() in ("off", "0", "no", "false"):
        return []
    out = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        host, _, port = part.rpartition(":")
        if not host:
            host, port = part, "443"
        try:
            out.append((host.strip("[]"), int(port)))
        except ValueError:
            continue
    return out


class NetCheck:
    def __init__(self, hosts, ttl=20, timeout=2, on_change=None):
        self.hosts = hosts
        self.ttl = ttl
        self.timeout = timeout
        self.on_change = on_change   # on_change(up: bool, since: ts lúc mất mạng)
        self.seen_ok = False
        self.down_since = None       # ts lúc phát hiện mất mạng, None = đang có mạng
        self._last = (0.0, True)
        self._lock = threading.Lock()

    @property
    def enabled(self):
        return bool(self.hosts)

    def _probe(self):
        for host, port in self.hosts:
            try:
                with socket.create_connection((host, port), timeout=self.timeout):
                    return True
            except OSError:
                continue
        return False

    def online(self, force=False):
        """True nếu có mạng, hoặc chưa biết (tắt, chưa từng thử được). Chỉ False khi chắc là mất mạng."""
        if not self.hosts:
            return True
        with self._lock:
            now = time.time()
            ts, ok = self._last
            if force or now - ts >= self.ttl:
                ok = self._probe()
                self._last = (now, ok)
                if ok:
                    self.seen_ok = True
                if not self.seen_ok:
                    return True
                if not ok and self.down_since is None:
                    self.down_since = now
                    self._notify(False, now)
                elif ok and self.down_since is not None:
                    since, self.down_since = self.down_since, None
                    self._notify(True, since)
            return ok or not self.seen_ok

    def _notify(self, up, since):
        if self.on_change:
            try:
                self.on_change(up, since)
            except Exception as e:  # noqa: BLE001
                print(f"[netcheck] {e!r}", flush=True)
