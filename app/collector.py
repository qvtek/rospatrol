"""Đọc số liệu từ một router MikroTik qua API."""
import ipaddress
import re
import time

from routeros import RouterOS, RouterOSError

_UPTIME_RE = re.compile(r"(\d+)([wdhms])")
_UNITS = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}

# bộ đệm: bộ đếm byte lần đọc trước (để tính tốc độ) và đường dẫn wifi dùng được
_prev_counters = {}
_wifi_paths = {}

WIFI_TABLES = [
    "/interface/wifi/registration-table",
    "/interface/wifiwave2/registration-table",
    "/interface/wireless/registration-table",
    "/caps-man/registration-table",
]


def parse_uptime(s):
    if not s:
        return None
    total = 0
    m = re.search(r"(\d+):(\d+):(\d+)$", s)  # kiểu cũ: 1w2d03:04:05
    if m:
        total += int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        s = s[: m.start()]
    for num, unit in _UPTIME_RE.findall(s):
        total += int(num) * _UNITS[unit]
    return total


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _bool(v):
    return str(v).lower() == "true"


def _health(api):
    temp = volt = None
    try:
        rows = api.print("/system/health")
    except RouterOSError:
        return None, None
    if rows and "name" in rows[0] and "value" in rows[0]:  # RouterOS v7
        vals = {r["name"]: r.get("value") for r in rows}
    else:  # RouterOS v6
        vals = rows[0] if rows else {}
    for key in ("cpu-temperature", "temperature", "board-temperature1", "switch-temperature"):
        if _num(vals.get(key)) is not None:
            temp = _num(vals.get(key))
            break
    volt = _num(vals.get("voltage"))
    return temp, volt


def _wan_iface(api):
    try:
        rows = api.print("/ip/route", "?dst-address=0.0.0.0/0", "?active=true")
    except RouterOSError:
        return None
    for r in rows:
        for gw in (r.get("immediate-gw"), r.get("gateway-status"), r.get("gateway")):
            name = _gw_iface(gw)
            if name:
                return name
    return None


def _is_ip(s):
    try:
        ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


def _gw_iface(gw):
    """Lấy tên cổng từ chuỗi gateway của route.
    v7 immediate-gw: '1.2.3.4%ether1' hoặc 'pppoe-out1'
    v6 gateway-status: '1.2.3.4 reachable via  ether1' (2 dấu cách) hoặc 'pppoe-out1 reachable'
    Có thể nhiều gateway, ngăn bằng dấu phẩy: lấy cái đầu."""
    if not gw:
        return None
    first = gw.split(",")[0].strip()
    m = re.search(r"%(\S+)$", first) or re.search(r"via\s+(\S+)", first)
    if m:
        return m.group(1)
    tok = first.split()[0] if first.split() else ""
    if tok and not _is_ip(tok):
        return tok
    return None


def _count(api, path, *query):
    try:
        _, done = api.talk(path + "/print", "=count-only=", *query)
        if "ret" in done:
            return int(done["ret"])
    except (RouterOSError, ValueError):
        pass
    try:
        return len(api.print(path, "=.proplist=.id", *query))
    except RouterOSError:
        return None


def _wifi_clients(api, key):
    paths = _wifi_paths.get(key)
    if paths is None:
        paths = []
        for p in WIFI_TABLES:
            try:
                api.print(p, "=.proplist=.id")
                paths.append(p)
            except RouterOSError:
                pass
        _wifi_paths[key] = paths
    if not paths:
        return None
    total = 0
    for p in paths:
        c = _count(api, p)
        total += c or 0
    return total


_RTT_RE = re.compile(r"(\d+(?:\.\d+)?)(ms|us|s)")


def parse_rtt(s):
    """'12ms345us' / '1s2ms' / '345us' / '12ms' -> mili giây."""
    if not s:
        return None
    total, found = 0.0, False
    for num, unit in _RTT_RE.findall(s):
        found = True
        total += float(num) * {"s": 1000, "ms": 1, "us": 0.001}[unit]
    return round(total, 2) if found else _num(s)


def ping_target(api, t):
    """Ping một địa chỉ từ chính router. Trả về {ok, rtt, loss, error}."""
    args = [f"=address={t['address']}", "=count=3", "=interval=200ms"]
    if t.get("interface"):
        args.append(f"=interface={t['interface']}")
    if t.get("routing_table"):
        args.append(f"=routing-table={t['routing_table']}")
    try:
        rows, _ = api.talk("/ping", *args)
    except RouterOSError as e:
        return {"ok": False, "rtt": None, "loss": 100.0, "error": str(e)}
    sent = recv = 0
    rtts = []
    for r in rows:
        if "sent" in r:
            sent = int(_num(r.get("sent")) or sent)
            recv = int(_num(r.get("received")) or 0)
        if r.get("time") and not r.get("status"):
            v = parse_rtt(r["time"])
            if v is not None:
                rtts.append(v)
    if not sent:
        sent = 3
        recv = len(rtts)
    loss = round((sent - recv) * 100 / sent, 1) if sent else 100.0
    avg = parse_rtt(rows[-1].get("avg-rtt")) if rows and rows[-1].get("avg-rtt") else None
    if avg is None and rtts:
        avg = round(sum(rtts) / len(rtts), 2)
    err = None
    if recv == 0:
        statuses = {r.get("status") for r in rows if r.get("status")}
        err = ", ".join(sorted(statuses)) or "không phản hồi"
    return {"ok": recv > 0, "rtt": avg, "loss": loss, "error": err}


def read_netwatch(api):
    """Đọc công cụ Netwatch có sẵn trong RouterOS (nếu đã cấu hình)."""
    try:
        rows = api.print("/tool/netwatch")
    except RouterOSError:
        return []
    out = []
    for r in rows:
        if _bool(r.get("disabled")):
            continue
        out.append({"host": r.get("host"), "status": r.get("status", "unknown"),
                    "since": r.get("since", ""), "comment": r.get("comment", ""),
                    "type": r.get("type", "")})
    return out


def poll_router(router, defaults, timeout=6, targets=None):
    """router: dict từ DB. Trả về dict trạng thái (ok=True/False)."""
    key = router["id"]
    t0 = time.time()
    user = router.get("username") or defaults.get("user", "")
    pwd = router.get("password") or defaults.get("password", "")
    try:
        api = RouterOS(router["host"], router.get("port") or 8728, user, pwd,
                       timeout=timeout, use_ssl=bool(router.get("use_ssl")))
    except (OSError, RouterOSError) as e:
        return {"ok": False, "error": _err_text(e), "ts": time.time()}

    try:
        latency = round((time.time() - t0) * 1000)
        res = (api.print("/system/resource") or [{}])[0]
        ident = (api.print("/system/identity") or [{}])[0].get("name")
        rb = {}
        try:
            rb = (api.print("/system/routerboard") or [{}])[0]
        except RouterOSError:
            pass
        temp, volt = _health(api)

        ifaces_raw = api.print(
            "/interface",
            "=.proplist=name,type,running,disabled,comment,rx-byte,tx-byte,link-downs,last-link-down-time",
        )
        now = time.time()
        prev = _prev_counters.get(key)
        cur = {}
        interfaces = []
        for i in ifaces_raw:
            name = i.get("name")
            rx, tx = _num(i.get("rx-byte")), _num(i.get("tx-byte"))
            cur[name] = (rx, tx)
            rx_bps = tx_bps = None
            if prev and name in prev["c"] and rx is not None and tx is not None:
                dt = now - prev["t"]
                prx, ptx = prev["c"][name]
                if dt > 0 and prx is not None and rx >= prx and tx >= ptx:
                    rx_bps = (rx - prx) * 8 / dt
                    tx_bps = (tx - ptx) * 8 / dt
            interfaces.append({
                "name": name,
                "type": i.get("type"),
                "running": _bool(i.get("running")),
                "disabled": _bool(i.get("disabled")),
                "comment": i.get("comment", ""),
                "rx_bps": rx_bps,
                "tx_bps": tx_bps,
                "link_downs": int(_num(i.get("link-downs")) or 0),
                "last_down": i.get("last-link-down-time", ""),
            })
        _prev_counters[key] = {"t": now, "c": cur}

        wan = router.get("wan_iface") or _wan_iface(api)
        wan_row = next((x for x in interfaces if x["name"] == wan), None)

        cloud = {}
        try:
            cloud = (api.print("/ip/cloud") or [{}])[0]
        except RouterOSError:
            pass

        target_res = {}
        for t in targets or []:
            target_res[t["id"]] = ping_target(api, t)
        netwatch = read_netwatch(api)

        wifi = _wifi_clients(api, key)
        has_radio = any(str(x["type"]).startswith(("wlan", "wifi", "cap")) for x in interfaces)
        if not wifi and not has_radio:
            wifi = None  # router không có Wi-Fi: ẩn thay vì hiện 0

        mem_total = _num(res.get("total-memory"))
        mem_free = _num(res.get("free-memory"))
        hdd_total = _num(res.get("total-hdd-space"))
        hdd_free = _num(res.get("free-hdd-space"))

        return {
            "ok": True,
            "ts": now,
            "latency_ms": latency,
            "identity": ident,
            "board": res.get("board-name"),
            "model": res.get("board-name") or rb.get("model"),
            "model_code": rb.get("model"),
            "serial": rb.get("serial-number"),
            "firmware": rb.get("current-firmware"),
            "version": res.get("version"),
            "arch": res.get("architecture-name"),
            "uptime_s": parse_uptime(res.get("uptime")),
            "cpu": _num(res.get("cpu-load")),
            "cpu_count": int(_num(res.get("cpu-count")) or 1),
            "mem_total": mem_total,
            "mem_used": (mem_total - mem_free) if mem_total and mem_free is not None else None,
            "hdd_total": hdd_total,
            "hdd_used": (hdd_total - hdd_free) if hdd_total and hdd_free is not None else None,
            "temp": temp,
            "voltage": volt,
            "wan_iface": wan,
            "wan_running": wan_row["running"] if wan_row else None,
            "rx_bps": wan_row["rx_bps"] if wan_row else None,
            "tx_bps": wan_row["tx_bps"] if wan_row else None,
            "public_ip": cloud.get("public-address"),
            "dns_name": cloud.get("dns-name"),
            "dhcp_leases": _count(api, "/ip/dhcp-server/lease", "?status=bound"),
            "wifi_clients": wifi,
            "fw_upgrade": rb.get("upgrade-firmware") if rb.get("upgrade-firmware")
            and rb.get("current-firmware") and rb.get("upgrade-firmware") != rb.get("current-firmware") else None,
            "interfaces": interfaces,
            "targets": target_res,
            "netwatch": netwatch,
        }
    except (OSError, RouterOSError) as e:
        return {"ok": False, "error": _err_text(e), "ts": time.time()}
    finally:
        api.close()


def forget(router_id):
    _prev_counters.pop(router_id, None)
    _wifi_paths.pop(router_id, None)


def _err_text(e):
    s = str(e)
    if isinstance(e, socket_timeout_types()):
        return "hết thời gian chờ (router không trả lời)"
    if isinstance(e, ConnectionRefusedError):
        return "bị từ chối kết nối (API tắt hoặc sai cổng)"
    if isinstance(e, OSError) and "No route" in s:
        return "không có đường tới router"
    if "Name or service not known" in s or "Temporary failure in name resolution" in s:
        return "không phân giải được tên miền"
    return s or e.__class__.__name__


def socket_timeout_types():
    import socket
    return (socket.timeout, TimeoutError)
