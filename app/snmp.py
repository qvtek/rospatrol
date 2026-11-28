"""Client SNMP v2c tối giản (get / walk bằng GETBULK) qua UDP. Chỉ dùng thư viện chuẩn.

SNMP v3 cần mã hoá AES/DES nên không làm ở đây: dùng community v2c riêng và
chỉ cho máy chạy RosPatrol vào UDP 161 trên firewall của NAS."""
import os
import socket


class SNMPError(Exception):
    pass


# ---------- mã hoá BER ----------
def _len(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _tlv(tag, body):
    return bytes([tag]) + _len(len(body)) + body


def _int(v):
    n = max(1, (v.bit_length() + 8) // 8)
    return _tlv(0x02, v.to_bytes(n, "big", signed=True))


def _oid(oid):
    parts = [int(x) for x in oid.strip(".").split(".")]
    if len(parts) < 2:
        raise SNMPError(f"OID không hợp lệ: {oid}")
    out = bytearray([parts[0] * 40 + parts[1]])
    for p in parts[2:]:
        chunk = [p & 0x7F]
        p >>= 7
        while p:
            chunk.append(0x80 | (p & 0x7F))
            p >>= 7
        out += bytes(reversed(chunk))
    return _tlv(0x06, bytes(out))


def _decode(buf, i=0):
    """Trả về (tag, giá trị, vị trí kế tiếp)."""
    tag = buf[i]
    i += 1
    n = buf[i]
    i += 1
    if n & 0x80:
        k = n & 0x7F
        n = int.from_bytes(buf[i:i + k], "big")
        i += k
    body = buf[i:i + n]
    end = i + n
    if len(body) < n:
        raise SNMPError("gói tin SNMP bị cắt")
    if tag == 0x02:
        return tag, int.from_bytes(body, "big", signed=True), end
    if tag in (0x41, 0x42, 0x43, 0x46):  # Counter32, Gauge32, TimeTicks, Counter64
        return tag, int.from_bytes(body, "big"), end
    if tag == 0x04:
        return tag, body, end
    if tag == 0x40:  # IpAddress
        return tag, ".".join(str(b) for b in body), end
    if tag == 0x06:
        first = body[0]
        parts = [first // 40, first % 40]
        v = 0
        for b in body[1:]:
            v = (v << 7) | (b & 0x7F)
            if not b & 0x80:
                parts.append(v)
                v = 0
        return tag, ".".join(map(str, parts)), end
    if tag in (0x05, 0x80, 0x81, 0x82):  # NULL, noSuchObject, noSuchInstance, endOfMibView
        return tag, None, end
    if tag & 0x20:  # SEQUENCE / PDU
        items, j = [], i
        while j < end:
            t, v, j = _decode(buf, j)
            items.append((t, v))
        return tag, items, end
    return tag, body, end


END_OF_MIB = 0x82
NO_SUCH = (0x80, 0x81)


class SNMP:
    def __init__(self, host, community="public", port=161, timeout=2.0, retries=1):
        self.host, self.port = host, int(port or 161)
        self.community = community.encode()
        self.timeout, self.retries = timeout, retries
        self.addr = socket.getaddrinfo(host, self.port, 0, socket.SOCK_DGRAM)[0]
        self.sock = socket.socket(self.addr[0], socket.SOCK_DGRAM)
        self.sock.settimeout(timeout)

    def close(self):
        self.sock.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def _request(self, pdu_tag, oids, a=0, b=0):
        rid = int.from_bytes(os.urandom(3), "big")
        vbs = b"".join(_tlv(0x30, _oid(o) + b"\x05\x00") for o in oids)
        pdu = _tlv(pdu_tag, _int(rid) + _int(a) + _int(b) + _tlv(0x30, vbs))
        msg = _tlv(0x30, _int(1) + _tlv(0x04, self.community) + pdu)
        for _ in range(self.retries + 1):
            self.sock.sendto(msg, self.addr[4])
            try:
                while True:
                    data, _src = self.sock.recvfrom(65535)
                    _t, top, _ = _decode(data)
                    pdu_items = top[2][1]
                    if pdu_items[0][1] != rid:  # trả lời muộn của lần gửi trước
                        continue
                    err = pdu_items[1][1]
                    if err:
                        raise SNMPError(_ERRORS.get(err, f"lỗi SNMP {err}"))
                    out = []
                    for _vt, vb in pdu_items[3][1]:
                        out.append((vb[0][1], vb[1][0], vb[1][1]))
                    return out
            except socket.timeout:
                continue
        raise TimeoutError("hết thời gian chờ (NAS không trả lời SNMP: sai community, chưa bật SNMP hoặc firewall chặn UDP 161)")

    def get(self, oids, chunk=12):
        """{oid: giá trị}; OID không có thì bỏ qua."""
        res = {}
        for i in range(0, len(oids), chunk):
            for oid, tag, val in self._request(0xA0, oids[i:i + chunk]):
                if tag not in NO_SUCH and tag != END_OF_MIB:
                    res[oid] = val
        return res

    def walk(self, base, max_rep=25, limit=5000):
        """[(oid, giá trị)] dưới nhánh base."""
        base = base.strip(".")
        prefix = base + "."
        out, cur = [], base
        while len(out) < limit:
            rows = self._request(0xA5, [cur], 0, max_rep)
            if not rows:
                break
            done = False
            for oid, tag, val in rows:
                if tag == END_OF_MIB or not oid.startswith(prefix):
                    done = True
                    break
                out.append((oid, val))
                cur = oid
            if done:
                break
        return out


_ERRORS = {1: "gói trả lời quá lớn", 2: "không có OID này", 3: "giá trị sai", 5: "lỗi chung của NAS"}


def text(v):
    if isinstance(v, (bytes, bytearray)):
        return v.decode("utf-8", "replace").strip("\x00 ").strip()
    return "" if v is None else str(v)


def num(v):
    if isinstance(v, (bytes, bytearray)):
        v = text(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def table(rows, base):
    """Gom kết quả walk của một bảng thành {chỉ số: {cột: giá trị}}."""
    base = base.strip(".") + "."
    out = {}
    for oid, val in rows:
        rest = oid[len(base):].split(".", 1)
        if len(rest) == 2:
            out.setdefault(rest[1], {})[int(rest[0])] = val
    return out
