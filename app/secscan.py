"""Quét bảo mật router MikroTik, mỗi router 1 lần/ngày, chỉ đọc.

Ý luật lấy từ MikroDash (github.com/SecOps-7/MikroDash, internal/secscan/checks.go, giấy phép MIT),
viết lại bằng Python cho RosPatrol, chạy cả RouterOS v6 lẫn v7. Khác MikroDash:
- Rule drop theo đúng cổng WAN (`in-interface=pppoe-out1`, `in-interface-list=WAN`) được tính là đã chặn.
  Router nhiều WAN thì từng cổng WAN phải được chặn; cổng nào hở thì ghi tên cổng đó.
- Một rule accept "mở hết" cho cổng WAN nằm trên rule drop thì cổng đó vẫn tính là hở (có xét thứ tự).
- Bỏ các luật không thực tế với khách lẻ (SSH crypto, syslog, device-mode, độ dài mật khẩu…).

Không bao giờ đọc mật khẩu, secret, passphrase: mục nào có thì chỉ đọc đúng các cột cần (`.proplist`).
Router thiếu mục nào (bản cũ, không có gói) thì luật cần mục đó bị bỏ qua, không báo sai.
"""
import ipaddress
import time
from datetime import datetime

from collector import _gw_iface
from routeros import RouterOSError

# đường dẫn -> các cột cần đọc (None = đọc cả dòng, chỉ dùng cho bảng firewall vì cột nào cũng có thể là điều kiện)
MENUS = {
    "/ip/service": "name,port,disabled,dynamic,address,available-from,certificate",
    "/ip/firewall/filter": None,
    "/ipv6/firewall/filter": None,
    "/ipv6/settings": "disable-ipv6",
    "/ipv6/address": "address,interface,disabled,link-local,global",
    "/ip/dns": "allow-remote-requests",
    "/ip/route": "dst-address,gateway,gateway-status,immediate-gw,active,disabled",
    "/interface/list/member": "interface,list,disabled",
    "/interface/pppoe-client": "name,disabled,running",
    "/ip/neighbor/discovery-settings": "discover-interface-list",
    "/tool/mac-server": "allowed-interface-list",
    "/tool/mac-server/mac-winbox": "allowed-interface-list",
    "/tool/romon": "enabled",
    "/tool/bandwidth-server": "enabled,authenticate",
    "/ip/upnp": "enabled",
    "/ip/socks": "enabled",
    "/ip/proxy": "enabled",
    "/ip/smb": "enabled,status",
    "/interface/pptp-server/server": "enabled",
    "/interface/l2tp-server/server": "enabled,use-ipsec",
    "/snmp": "enabled",
    "/snmp/community": "name,addresses,security,write-access,disabled",
    "/user": "name,group,disabled",
    "/certificate": "name,invalid-after,private-key",
    # Wi-Fi: gói wireless cũ (v6, v7 hAP ac²) và gói wifi mới (v7). Không đọc passphrase.
    "/interface/wireless": "name,disabled,security-profile,mode",
    "/interface/wireless/security-profiles": "name,mode,authentication-types,unicast-ciphers",
    "/interface/wifi": "name,disabled,security,configuration,security.authentication-types,security.wps",
    "/interface/wifi/security": "name,authentication-types,wps",
    "/interface/wifi/configuration": "name,security,security.authentication-types,security.wps",
}

SEV_ORDER = {"crit": 0, "warn": 1, "info": 2}


def read(api):
    """Đọc các mục cần cho luật. Trả {đường dẫn: [dòng]}; mục router không có thì không có khoá."""
    out = {}
    for path, props in MENUS.items():
        args = [f"=.proplist={props}"] if props else []
        if path == "/ip/route":
            args.append("?dst-address=0.0.0.0/0")  # chỉ route mặc định, không kéo cả bảng route
        try:
            out[path] = api.print(path, *args)
        except RouterOSError:
            continue  # router không có mục này (bản cũ, thiếu gói, không đủ quyền)
    return out


# ---------- đọc giá trị ----------

def _yes(v):
    return str(v).lower() in ("true", "yes")


def _on(r):
    return not _yes(r.get("disabled"))


def _one(inp, path):
    rows = inp.get(path)
    return rows[0] if rows else None


def _states(v):
    return {s.strip() for s in str(v or "").split(",") if s.strip()}


def _port_in(spec, p):
    for part in str(spec or "").split(","):
        lo, _, hi = part.partition("-")
        try:
            a = int(lo)
            b = int(hi) if hi else a
        except ValueError:
            continue
        if a <= p <= b:
            return True
    return False


# ---------- cổng WAN và danh sách cổng ----------

def _lists(inp):
    """{tên list viết hoa: {cổng}}."""
    out = {}
    for r in inp.get("/interface/list/member") or []:
        if _on(r) and r.get("interface"):
            out.setdefault(str(r.get("list", "")).upper(), set()).add(r["interface"])
    return out


def wan_ifaces(inp, hint=None):
    """Các cổng Internet đi vào: cổng của route mặc định (cả route dự phòng) + PPPoE client đang chạy + cổng
    RosPatrol đã dò. Không lấy cả list WAN: ether1 chạy PPPoE nằm trong list WAN nhưng Internet không vào qua nó.
    Không dò được cổng nào thì mới dùng list WAN."""
    w = set()
    for r in inp.get("/ip/route") or []:
        if r.get("dst-address") == "0.0.0.0/0" and _on(r):
            for k in ("immediate-gw", "gateway-status", "gateway"):
                name = _gw_iface(r.get(k))
                if name:
                    w.add(name)
                    break
    for r in inp.get("/interface/pppoe-client") or []:
        if _on(r) and _yes(r.get("running")) and r.get("name"):
            w.add(r["name"])
    if hint:
        w.add(hint)
    if not w:
        w = set(_lists(inp).get("WAN", set()))
    return sorted(w)


# ---------- firewall ----------

# cột không thu hẹp phạm vi rule
_NOT_MATCH = {".id", "chain", "action", "disabled", "dynamic", "invalid", "bytes", "packets", "comment", "log",
              "log-prefix", "reject-with", "jump-target", ".nextid", "place-before"}


def _covers_if(r, iface, lists):
    """Rule có áp dụng cho gói đi vào từ cổng iface không (chỉ xét điều kiện cổng). iface=None: mọi cổng."""
    ii, il = r.get("in-interface") or "", r.get("in-interface-list") or ""
    if iface is None:
        # không biết cổng WAN: chỉ tính rule không gắn cổng, hoặc gắn kiểu loại trừ (!LAN)
        return not (ii and not ii.startswith("!")) and not (il and not il.startswith("!"))
    if ii:
        if ii.startswith("!"):
            if ii[1:] == iface:
                return False
        elif ii != iface:
            return False
    if il:
        neg = il.startswith("!")
        name = il.lstrip("!").upper()
        inside = name == "ALL" or iface in lists.get(name, set())
        if inside == neg:
            return False
    return True


def _covers_proto(r, proto):
    """Rule có áp cho giao thức proto không. proto=None: chỉ tính rule không gắn giao thức."""
    p = str(r.get("protocol") or "")
    if not p:
        return True
    if proto is None:
        return False
    neg, name = p.startswith("!"), p.lstrip("!")
    same = name == proto or (name, proto) in (("6", "tcp"), ("17", "udp"))
    return same != neg


def _broad(r, chain_kind):
    """Rule chỉ có điều kiện cổng (và vài điều kiện không làm hẹp đi đáng kể) = áp cho mọi gói từ cổng đó."""
    for k, v in r.items():
        if k in _NOT_MATCH or v in ("", None) or k in ("in-interface", "in-interface-list", "protocol"):
            continue
        if k in ("src-address-list", "src-address") and str(v).startswith("!"):
            continue  # "chặn hết trừ máy quản trị" vẫn là chặn
        if k == "connection-state" and "new" in _states(v):
            continue
        if k == "connection-nat-state" and v == "!dstnat" and chain_kind == "forward":
            continue  # rule mặc định của MikroTik: drop kết nối mới từ WAN không qua dstnat
        return False
    return True


def _drop(r):
    return r.get("action") in ("drop", "reject", "tarpit")


def open_ifaces(rows, chain, wans, lists, ipv6=False, proto=None):
    """Các cổng WAN mà chain không chặn phần còn lại (của giao thức proto, None = mọi giao thức).
    Rule đầu tiên (theo thứ tự) mở hết / chặn hết quyết định."""
    kind = "forward" if chain == "forward" and not ipv6 else chain
    targets = wans or [None]
    bad = []
    for w in targets:
        verdict = None
        for r in rows:
            if r.get("chain") != chain or not _on(r) or not _covers_if(r, w, lists) or not _broad(r, kind) \
                    or not _covers_proto(r, proto):
                continue
            if _drop(r):
                verdict = "closed"
                break
            if r.get("action") == "accept" and not (r.get("connection-state") or r.get("connection-nat-state")):
                verdict = "open"  # accept toàn bộ gói từ cổng WAN nằm trên rule drop
                break
        if verdict != "closed":
            bad.append(w or "")
    return bad


def _has_invalid_drop(rows, chain):
    return any(r.get("chain") == chain and _on(r) and _drop(r) and "invalid" in _states(r.get("connection-state"))
               for r in rows)


def _drops_53(rows, iface, lists):
    for r in rows:
        if r.get("chain") == "input" and _on(r) and _drop(r) and _port_in(r.get("dst-port"), 53) \
                and _covers_if(r, iface, lists) and r.get("protocol") in (None, "", "udp", "!tcp"):
            narrowed = any((r.get(k) or "") and not str(r.get(k)).startswith("!")
                           for k in ("src-address", "src-address-list"))
            if not narrowed:
                return True
    return False


# ---------- Wi-Fi ----------

def _wifi_auth(inp):
    """[(tên SSID/cổng, auth-types, cipher, wps)] của các cổng Wi-Fi đang bật. Không xác định được thì bỏ qua cổng đó."""
    out = []
    profs = {p.get("name"): p for p in inp.get("/interface/wireless/security-profiles") or []}
    for w in inp.get("/interface/wireless") or []:
        if not _on(w):
            continue
        p = profs.get(w.get("security-profile") or "default")
        if not p:
            continue
        auth = "" if p.get("mode") == "none" else (p.get("authentication-types") or "")
        if p.get("mode") not in (None, "", "none") and not auth:
            continue  # mode bật mà không thấy auth: không đoán
        out.append((w.get("name"), auth, p.get("unicast-ciphers") or "", ""))
    secs = {s.get("name"): s for s in inp.get("/interface/wifi/security") or []}
    confs = {c.get("name"): c for c in inp.get("/interface/wifi/configuration") or []}
    for w in inp.get("/interface/wifi") or []:
        if not _on(w):
            continue
        auth = wps = None
        srcs = [w]
        c = confs.get(w.get("configuration"))
        if c:
            srcs.append(c)
        for src in srcs:
            if auth is None and "security.authentication-types" in src:
                auth, wps = src.get("security.authentication-types") or "", src.get("security.wps")
            if auth is None and src.get("security") in secs:
                s = secs[src["security"]]
                if "authentication-types" in s:
                    auth, wps = s.get("authentication-types") or "", s.get("wps")
        if auth is None:
            continue
        out.append((w.get("name"), auth, "", wps or ""))
    return out


# ---------- chứng chỉ ----------

_MON = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                    "dec"), 1)}


def _cert_time(s):
    s = str(s or "").strip()
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, f).timestamp()
        except ValueError:
            pass
    try:  # v6: dec/20/2035 03:02:11
        d, t = (s.split() + ["00:00:00"])[:2]
        mon, day, year = d.split("/")
        hh, mm, ss = (int(x) for x in t.split(":"))
        return datetime(int(year), _MON[mon.lower()], int(day), hh, mm, ss).timestamp()
    except (ValueError, KeyError):
        return None


def _v6_public(a):
    """Địa chỉ IPv6 ra được Internet: bỏ link-local fe80::, ::1, ULA fc00::/7."""
    if _yes(a.get("link-local")):
        return False
    try:
        ip = ipaddress.ip_interface(str(a.get("address") or "")).ip
    except ValueError:
        return False
    return ip.is_global


# ---------- luật ----------

def evaluate(inp, wan_hint=None, now=None):
    """inp: kết quả read(). Trả [{"id", "sev", "items": [chi tiết]}] các luật bị dính, nặng trước."""
    now = now or time.time()
    found = []

    def hit(rid, sev, items=None):
        found.append({"id": rid, "sev": sev, "items": [str(x) for x in (items or [])]})

    lists = _lists(inp)
    wans = wan_ifaces(inp, wan_hint)
    fw = inp.get("/ip/firewall/filter")
    # xét TCP và UDP riêng: nhiều router chỉ chặn protocol=tcp từ WAN, Winbox/SSH đã kín nhưng UDP (DNS…) còn hở
    open_in = open_ifaces(fw, "input", wans, lists, proto="tcp") if fw is not None else None
    open_udp = open_ifaces(fw, "input", wans, lists, proto="udp") if fw is not None else None

    # 1. chain input không chặn phần còn lại
    if open_in:
        hit("fw-input", "crit", open_in)
    if open_udp:
        udp_only = [w for w in open_udp if w not in (open_in or [])]
        if udp_only:
            hit("fw-input-udp", "warn", udp_only)
    # 2. forward không chặn kết nối mới từ WAN (IPv4 sau NAT nên để mức nên sửa)
    if fw is not None:
        open_fw = open_ifaces(fw, "forward", wans, lists)
        if open_fw:
            hit("fw-forward", "warn", open_fw)
    # 3. DNS mở ra Internet
    dns = _one(inp, "/ip/dns")
    if dns and _yes(dns.get("allow-remote-requests")) and open_udp is not None:
        leak = [w for w in open_udp if not _drops_53(fw, w or None, lists)]
        if leak:
            hit("dns-open", "crit", leak)
    # 4, 18. Wi-Fi
    wifi = _wifi_auth(inp)
    if wifi:
        opened = [n for n, a, _c, _w in wifi if not a.strip()]
        if opened:
            hit("wifi-open", "crit", opened)
        weak = [n for n, a, c, _w in wifi if a.strip() and ({"wpa-psk", "wpa-eap"} & set(a.split(",")) or "tkip" in c)]
        if weak:
            hit("wifi-weak", "warn", weak)
        wps = [n for n, _a, _c, w in wifi if w and w not in ("disable", "disabled")]
        if wps:
            hit("wifi-wps", "warn", wps)
    # 5, 17. SNMP
    snmp = _one(inp, "/snmp")
    if snmp and _yes(snmp.get("enabled")):
        comms = [c for c in inp.get("/snmp/community") or [] if _on(c)]
        wr = [c.get("name") for c in comms if _yes(c.get("write-access"))]
        if wr:
            hit("snmp-write", "crit", wr)
        weak = [c.get("name") for c in comms if c.get("name") == "public" or c.get("security") == "none"
                or not (c.get("addresses") or "").strip() or "0.0.0.0/0" in (c.get("addresses") or "")
                or "::/0" in (c.get("addresses") or "")]
        if weak:
            hit("snmp-weak", "warn", sorted(set(weak)))
    # 6. SOCKS, PPTP
    for path, rid in (("/ip/socks", "socks"), ("/interface/pptp-server/server", "pptp")):
        r = _one(inp, path)
        if r and _yes(r.get("enabled")):
            hit(rid, "crit")

    # 7. dịch vụ quản trị không mã hoá
    svcs = [s for s in inp.get("/ip/service") or [] if _on(s) and not _yes(s.get("dynamic"))]

    def limited(s):
        return bool((str(s.get("address") or "") + str(s.get("available-from") or "")).strip(", "))

    plain = [f"{s['name']} (cổng {s.get('port')})" for s in svcs
             if s.get("name") in ("telnet", "ftp", "www") or (s.get("name") == "api" and not limited(s))]
    if plain:
        hit("svc-plain", "warn", plain)
    # 8. dịch vụ quản trị mở cho mọi địa chỉ khi firewall cũng không chặn
    if open_in:
        loose = [s["name"] for s in svcs if not limited(s)]
        if loose:
            hit("svc-any", "warn", loose)
    # 9. user admin
    if any(u.get("name") == "admin" and _on(u) for u in inp.get("/user") or []):
        hit("admin", "warn")
    # 10–13
    for path, rid in (("/ip/upnp", "upnp"), ("/ip/proxy", "proxy")):
        r = _one(inp, path)
        if r and _yes(r.get("enabled")):
            hit(rid, "warn")
    smb = _one(inp, "/ip/smb")
    if smb and (_yes(smb.get("enabled")) or (smb.get("status") not in (None, "", "disabled"))):
        hit("smb", "warn")
    l2tp = _one(inp, "/interface/l2tp-server/server")
    if l2tp and _yes(l2tp.get("enabled")) and l2tp.get("use-ipsec") in (None, "", "no"):
        hit("l2tp", "warn")
    # 14. bandwidth-test server
    bw = _one(inp, "/tool/bandwidth-server")
    if bw and _yes(bw.get("enabled")):
        hit("btest", "warn", [] if _yes(bw.get("authenticate")) else ["không cần đăng nhập"])
    # 15. RoMON
    rm = _one(inp, "/tool/romon")
    if rm and _yes(rm.get("enabled")):
        hit("romon", "warn")
    # 16. MAC Telnet / MAC WinBox trên mọi cổng
    macs = []
    for path, label in (("/tool/mac-server", "MAC Telnet"), ("/tool/mac-server/mac-winbox", "MAC WinBox")):
        r = _one(inp, path)
        if r and r.get("allowed-interface-list") in ("all", "static", "dynamic"):
            macs.append(label)
    if macs:
        hit("mac", "warn", macs)
    # 19. chứng chỉ của router (có khoá riêng) hết hạn hoặc còn dưới 30 ngày
    certs = []
    for c in inp.get("/certificate") or []:
        if c.get("private-key") not in (None, "") and not _yes(c.get("private-key")):
            continue
        t = _cert_time(c.get("invalid-after"))
        if t is None:
            continue
        days = (t - now) / 86400
        if days < 0:
            certs.append(f"{c.get('name')} (đã hết hạn {datetime.fromtimestamp(t).strftime('%d/%m/%Y')})")
        elif days < 30:
            certs.append(f"{c.get('name')} (còn {int(days)} ngày)")
    if certs:
        hit("cert", "warn", certs)
    # 20. cổng vừa WAN vừa LAN
    both = sorted(lists.get("WAN", set()) & lists.get("LAN", set()))
    if both:
        hit("wan-lan", "warn", both)
    # 21. IPv6 đang dùng mà không chặn
    v6s = _one(inp, "/ipv6/settings")
    v6fw = inp.get("/ipv6/firewall/filter")
    v6on = not (v6s and _yes(v6s.get("disable-ipv6")))
    v6glob = any(_on(a) and _v6_public(a) for a in inp.get("/ipv6/address") or [])
    if v6on and v6glob and v6fw is not None:
        gaps = []
        for chain in ("input", "forward"):
            o = open_ifaces(v6fw, chain, wans, lists, ipv6=True)
            if o:
                gaps.append(chain)
        if gaps:
            hit("ipv6", "warn", gaps)
    # 22. không drop gói invalid (nhắc nhẹ)
    if fw is not None:
        miss = [c for c in ("input", "forward") if not _has_invalid_drop(fw, c)]
        if miss:
            hit("invalid", "info", miss)
    # 23. neighbor discovery trên mọi cổng (nhắc nhẹ)
    nd = _one(inp, "/ip/neighbor/discovery-settings")
    if nd and nd.get("discover-interface-list") in ("all", "static", "dynamic"):
        hit("discovery", "info")

    found.sort(key=lambda f: SEV_ORDER[f["sev"]])
    return found


def scan(api, wan_hint=None):
    """Đọc + xét luật. Trả dict lưu vào DB."""
    inp = read(api)
    return {"ts": time.time(), "findings": evaluate(inp, wan_hint), "wans": wan_ifaces(inp, wan_hint),
            "menus": len(inp)}


# ---------- mốc RouterOS theo nhánh ----------

def ver_tuple(v):
    """'6.49.23 (long-term)' -> (6, 49, 23); '7.17rc1' -> (7, 17). Không đọc được thì None."""
    head = str(v or "").strip().split(" ")[0]
    out = []
    for part in head.split("."):
        num = ""
        for ch in part:
            if ch.isdigit():
                num += ch
            else:
                break
        if not num:
            break
        out.append(int(num))
        if len(num) != len(part):
            break
    return tuple(out) or None


def below_min(version, mins):
    """Mốc cần nâng tới (chuỗi) nếu version thấp hơn mốc của chính nhánh nó, không thì None.
    mins: {"6": "6.49.23", "7": "7.16"}. Không bao giờ so khác nhánh (không đề xuất 6 lên 7)."""
    cur = ver_tuple(version)
    if not cur:
        return None
    target = str((mins or {}).get(str(cur[0])) or "").strip()
    tt = ver_tuple(target)
    if not tt or tt[0] != cur[0]:
        return None
    return target if cur < tt else None
