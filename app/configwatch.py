"""Báo khi cấu hình router bị đổi. Chỉ đọc, so ảnh chụp cấu hình lần này với lần trước.

Nhóm 1 (hay bị lợi dụng: user, scheduler, script, firewall, dịch vụ, VPN…) so mỗi 15 phút.
Nhóm 2 (IP, route, DNS, interface, phiên bản…) so mỗi ngày, cùng lượt quét bảo mật.

Không bao giờ đọc mật khẩu, khoá, secret. Nội dung script và scheduler chỉ lưu mã băm (hay chứa mật khẩu),
nên chỉ biết "đã đổi nội dung". Mục dynamic (DHCP lease, IP PPPoE, address-list do rule tự thêm…) bỏ qua.
"""
import hashlib
import re
import time
from datetime import datetime

from routeros import RouterOSError

# bảng -> (nhãn tiếng Việt, .proplist (None = cả dòng), cột làm khoá, nhóm)
# khoá None = rule firewall: nhận theo nội dung, đổi thứ tự không tính là đổi
TABLES = {
    "/user": ("user", "name,group,address,disabled", ("name",), 1),
    "/user/group": ("nhóm quyền", "name,policy", ("name",), 1),
    "/system/scheduler": ("scheduler", "name,on-event,interval,start-time,disabled,policy", ("name",), 1),
    "/system/script": ("script", "name,source,policy,dont-require-permissions", ("name",), 1),
    "/ip/firewall/filter": ("rule firewall", None, None, 1),
    "/ip/firewall/nat": ("rule NAT", None, None, 1),
    "/ip/firewall/raw": ("rule raw", None, None, 1),
    "/ip/service": ("dịch vụ", "name,port,disabled,address,available-from,certificate,dynamic", ("name",), 1),
    "/ppp/secret": ("tài khoản VPN/PPP", "name,service,profile,local-address,remote-address,disabled", ("name",), 1),
    "/interface/pptp-server/server": ("máy chủ PPTP", "enabled", (), 1),
    "/interface/l2tp-server/server": ("máy chủ L2TP", "enabled,use-ipsec", (), 1),
    "/interface/sstp-server/server": ("máy chủ SSTP", "enabled,port", (), 1),
    "/interface/ovpn-server/server": ("máy chủ OpenVPN", "enabled,port", (), 1),
    "/interface/wireguard": ("WireGuard", "name,listen-port,disabled", ("name",), 1),
    "/interface/wireguard/peers": ("peer WireGuard",
                                   "interface,public-key,allowed-address,endpoint-address,endpoint-port,disabled,comment,name",
                                   ("public-key",), 1),
    "/ip/socks": ("SOCKS", "enabled,port", (), 1),
    "/ip/proxy": ("web proxy", "enabled,port", (), 1),
    "/ip/upnp": ("UPnP", "enabled", (), 1),
    "/snmp": ("SNMP", "enabled", (), 1),
    "/snmp/community": ("community SNMP", "name,addresses,write-access,security,disabled", ("name",), 1),
    # nhóm 2
    "/ip/address": ("IP", "address,interface,disabled,dynamic", ("address", "interface"), 2),
    "/ip/route": ("route", "dst-address,gateway,distance,routing-table,routing-mark,disabled,dynamic",
                  ("dst-address", "gateway", "routing-table", "routing-mark"), 2),
    "/ip/dns": ("DNS", "servers,allow-remote-requests", (), 2),
    "/ip/dns/static": ("DNS tĩnh", "name,regexp,address,type,cname,disabled,dynamic", ("name", "regexp", "type"), 2),
    "/ip/dhcp-server/network": ("mạng DHCP", "address,gateway,dns-server", ("address",), 2),
    "/ip/firewall/address-list": ("address-list", "list,address,disabled,dynamic", ("list", "address"), 2),
    "/interface": ("interface", "name,type,disabled,dynamic", ("name",), 2),
    "/system/identity": ("tên router", "name", (), 2),
    "/system/package": ("gói", "name,version,disabled", ("name",), 2),
}

_DROP = {".id", ".nextid", "bytes", "packets", "dynamic", "invalid", "running", "place-before"}
_HASHED = {"source", "on-event"}
BIG_LIST = 200   # address-list có hơn ngần này mục thì chỉ lưu số mục + mã băm


def _h(s):
    return hashlib.sha256(str(s).encode()).hexdigest()[:12]


def _clean(path, row):
    out = {}
    for k, v in row.items():
        if k in _DROP or v in (None, ""):
            continue
        out[k] = _h(v) if k in _HASHED else v
    return out


def fetch(api, group=1):
    """Đọc thô các bảng của nhóm (1 hoặc 1+2). Bảng router không có thì bỏ."""
    raw = {}
    for path, (_label, props, _key, g) in TABLES.items():
        if g > group:
            continue
        args = [f"=.proplist={props}"] if props else []
        try:
            raw[path] = api.print(path, *args)
        except RouterOSError:
            continue
    return raw


def read(api, group=1):
    return normalize(fetch(api, group))


def normalize(raw):
    """Bảng thô -> ảnh chụp: bỏ mục dynamic, bộ đếm, .id; băm nội dung script; gom address-list lớn."""
    out = {}
    for path, rows in raw.items():
        if path not in TABLES:
            continue
        out[path] = [_clean(path, r) for r in rows if str(r.get("dynamic", "")).lower() not in ("true", "yes")]
    al = out.get("/ip/firewall/address-list")
    if al is not None:
        out["/ip/firewall/address-list"] = _squash_lists(al)
    return out


def _squash_lists(rows):
    """List lớn (danh sách chặn hàng nghìn IP) gom thành 1 dòng: số mục + mã băm."""
    by = {}
    for r in rows:
        by.setdefault(r.get("list", ""), []).append(r)
    out = []
    for name, items in by.items():
        if len(items) > BIG_LIST:
            out.append({"list": name, "address": f"({len(items)} mục)",
                        "hash": _h(sorted((i.get("address"), i.get("disabled")) for i in items))})
        else:
            out.extend(items)
    return out


# ---------- so sánh ----------

def _rule_sig(r):
    return tuple(sorted((k, v) for k, v in r.items() if k not in ("disabled", "comment")))


def _index(path, rows):
    """{khoá: dòng}. Rule firewall khoá theo nội dung (trùng nội dung thì đánh số)."""
    key = TABLES[path][2]
    idx = {}
    for r in rows:
        if key is None:
            k = _rule_sig(r)
        elif key == ():
            k = ("",)
        else:
            k = tuple(r.get(c, "") for c in key)
        n = 0
        while (k, n) in idx:
            n += 1
        idx[(k, n)] = r
    return idx


def diff(old, new):
    """So 2 ảnh chụp (chỉ các bảng có trong cả hai). Trả [{"path", "op": add|del|mod, "row", "old"}]."""
    out = []
    for path in TABLES:
        if path not in old or path not in new:
            continue
        a, b = _index(path, old[path]), _index(path, new[path])
        for k in b.keys() - a.keys():
            out.append({"path": path, "op": "add", "row": b[k]})
        for k in a.keys() - b.keys():
            out.append({"path": path, "op": "del", "row": a[k]})
        for k in a.keys() & b.keys():
            if a[k] != b[k]:
                out.append({"path": path, "op": "mod", "row": b[k], "old": a[k]})
    return out


# ---------- viết câu ----------

_RULE_SHOW = ("chain", "action", "protocol", "dst-port", "in-interface", "in-interface-list", "src-address",
              "src-address-list", "dst-address", "connection-state", "to-addresses", "to-ports")


def _rule_text(r):
    s = " ".join(f"{k}={r[k]}" if k not in ("chain", "action") else r[k] for k in _RULE_SHOW if r.get(k))
    if r.get("comment"):
        s += f' "{r["comment"]}"'
    return s


def _name(path, r):
    key = TABLES[path][2]
    if key is None:
        return _rule_text(r)
    if path == "/interface/wireguard/peers":
        return (r.get("comment") or r.get("name") or r.get("public-key", "")[:10] + "…") + \
            (f" ({r['allowed-address']})" if r.get("allowed-address") else "")
    if path == "/ip/route":
        return f"{r.get('dst-address')} qua {r.get('gateway')}"
    if path == "/ip/firewall/address-list":
        return f"{r.get('list')}: {r.get('address')}"
    return " ".join(str(r.get(c)) for c in key if r.get(c)) if key else ""


def _off(v):
    return str(v).lower() in ("true", "yes")


def describe(ch):
    """1 thay đổi -> câu ngắn."""
    path, op, r = ch["path"], ch["op"], ch["row"]
    label = TABLES[path][0]
    nm = _name(path, r)
    if TABLES[path][2] == ():  # mục cài đặt 1 dòng (SOCKS, UPnP, DNS…)
        o = ch.get("old") or {}
        if "enabled" in r or "enabled" in o:
            on, was = _off(r.get("enabled")), _off(o.get("enabled"))
            if on != was:
                return f"{'bật' if on else 'tắt'} {label}"
        parts = [f"{k} {o.get(k, '–')} → {r.get(k, '–')}" for k in sorted(set(r) | set(o)) if r.get(k) != o.get(k)]
        return f"{label}: " + ", ".join(parts)
    if op == "add":
        extra = f" (nhóm {r['group']})" if path == "/user" and r.get("group") else ""
        return f"thêm {label} {nm}{extra}".strip()
    if op == "del":
        return f"xoá {label} {nm}".strip()
    o = ch["old"]
    if TABLES[path][2] is None:  # rule: chỉ khác disabled / comment
        if _off(r.get("disabled")) != _off(o.get("disabled")):
            return f"{'tắt' if _off(r.get('disabled')) else 'bật'} {label} {nm}"
        return f"sửa ghi chú {label} {nm}"
    if set(r) ^ set(o) == set() and all(r[k] == o[k] for k in r if k != "disabled") and "disabled" in r:
        return f"{'tắt' if _off(r.get('disabled')) else 'bật'} {label} {nm}"
    parts = []
    for k in sorted(set(r) | set(o)):
        if r.get(k) == o.get(k):
            continue
        if k in _HASHED:
            parts.append("đổi nội dung")
        elif k == "disabled":
            parts.append("tắt" if _off(r.get(k)) else "bật")
        else:
            parts.append(f"{k} {o.get(k, '–')} → {r.get(k, '–')}")
    return f"{label} {nm}: " + ", ".join(parts)


def summary(changes, limit=8):
    """Danh sách câu, nặng (user, scheduler, script) lên trước, quá limit thì gom phần còn lại."""
    order = {p: i for i, p in enumerate(TABLES)}
    lines = [describe(c) for c in sorted(changes, key=lambda c: (order[c["path"]], c["op"]))]
    if len(lines) > limit:
        lines = lines[:limit] + [f"và {len(lines) - limit} thay đổi khác"]
    return lines


# ---------- ai đổi, lúc nào (log của router) ----------

_CHG = re.compile(r"\b(added|removed|changed|moved|enabled|disabled)\b.*?\bby\s+(\S+)", re.I)
_MON = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                    "dec"), 1)}


def _log_ts(s, now):
    """'14:32:05' / 'dec/22 14:32:05' / 'dec/22/2026 14:32:05' / '2026-12-22 14:32:05' -> timestamp (giờ máy)."""
    s = str(s or "").strip()
    d = datetime.fromtimestamp(now)
    try:
        if re.fullmatch(r"\d\d:\d\d:\d\d", s):
            t = datetime.strptime(s, "%H:%M:%S")
            return d.replace(hour=t.hour, minute=t.minute, second=t.second, microsecond=0).timestamp()
        if re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", s):
            return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").timestamp()
        m = re.fullmatch(r"([a-z]{3})/(\d\d)(?:/(\d{4}))? (\d\d):(\d\d):(\d\d)", s, re.I)
        if m:
            y = int(m.group(3) or d.year)
            ts = datetime(y, _MON[m.group(1).lower()], int(m.group(2)), int(m.group(4)), int(m.group(5)),
                          int(m.group(6))).timestamp()
            if not m.group(3) and ts > now + 86400:  # log "dec/31" đọc vào đầu tháng 1: năm trước
                ts = datetime(y - 1, _MON[m.group(1).lower()], int(m.group(2)), int(m.group(4)), int(m.group(5)),
                              int(m.group(6))).timestamp()
            return ts
    except (ValueError, KeyError):
        pass
    return None


def _who(token):
    """'winbox-3.41/tcp-msg(winbox):kythuat@113.1.2.3' -> 'kythuat'; 'kythuat' -> 'kythuat'."""
    m = re.search(r"([^\s:()@/]+)@", token)  # v7: tcp-msg(winbox):admin@1.2.3.4/terminal/action:1
    if m:
        return m.group(1)
    return token.split(":")[-1].strip("()") or token


def read_log(api):
    try:
        return api.print("/log", "=.proplist=time,topics,message")
    except RouterOSError:
        return []


def who_when(log_rows, since, now=None):
    """[(user, lúc)] các dòng log đổi cấu hình từ `since`. Dòng không đọc được giờ thì vẫn lấy (lúc None)."""
    now = now or time.time()
    out = []
    for r in log_rows:
        m = _CHG.search(r.get("message", ""))
        if not m:
            continue
        ts = _log_ts(r.get("time"), now)
        if ts is not None and ts < since - 120:
            continue
        out.append((_who(m.group(2)), ts))
    return out


def who_text(entries, tz=None):
    """'kythuat, 14:32 23/12' hoặc 'kythuat, admin, từ 14:02 tới 14:40 23/12' hoặc ''."""
    if not entries:
        return ""
    users = []
    for u, _t in entries:
        if u not in users:
            users.append(u)
    times = sorted(t for _u, t in entries if t)
    if not times:
        return ", ".join(users)

    def f(t):
        return datetime.fromtimestamp(t, tz).strftime("%H:%M %d/%m")
    when = f(times[-1]) if times[-1] - times[0] < 600 else f"từ {f(times[0])[:5]} tới {f(times[-1])}"
    return ", ".join(users) + ", " + when
