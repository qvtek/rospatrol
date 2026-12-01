"""Đọc số liệu AP Wi-Fi qua SNMP v2c.

- Aruba Instant (AI-AP-MIB, nhánh 1.3.6.1.4.1.14823.2.3.3.1): hỏi Virtual Controller là có
  cả cụm — từng AP, từng radio (kênh, công suất, noise, độ nghẽn), SSID, client.
- Hãng khác (Ruijie, Aerohive, UniFi, TP-Link…): dùng MIB chuẩn (SNMPv2-MIB, IF-MIB,
  HOST-RESOURCES, UCD) nên có uptime, băng thông cổng, CPU/RAM nếu AP có trả. Số client
  và kênh cần MIB riêng của hãng: dùng nút "Xuất dữ liệu SNMP" (dump) để xem AP trả gì.
"""
import re
import time

from nascollector import CPU_RAW, MEM, _cpu, _err_text, _natural, _u32
from snmp import SNMP, SNMPError, num, table, text

SYS = "1.3.6.1.2.1.1"
SYS_DESCR, SYS_OBJID, SYS_UPTIME, SYS_NAME = SYS + ".1.0", SYS + ".2.0", SYS + ".3.0", SYS + ".5.0"
HR_PROC_LOAD = "1.3.6.1.2.1.25.3.3.1.2"
HR_STORAGE = "1.3.6.1.2.1.25.2.3.1"
RAM_TYPE = "1.3.6.1.2.1.25.2.1.2"
IF_DESCR = "1.3.6.1.2.1.2.2.1.2"
IF_OPER = "1.3.6.1.2.1.2.2.1.8"
IF_IN32, IF_OUT32 = "1.3.6.1.2.1.2.2.1.10", "1.3.6.1.2.1.2.2.1.16"
IF_NAME = "1.3.6.1.2.1.31.1.1.1.1"
IF_IN64, IF_OUT64 = "1.3.6.1.2.1.31.1.1.1.6", "1.3.6.1.2.1.31.1.1.1.10"

# ---------- Aruba Instant (AI-AP-MIB) ----------
AI = "1.3.6.1.4.1.14823.2.3.3.1"
AI_INFO = {"vc_name": AI + ".1.2.0", "vc_version": AI + ".1.4.0", "vc_ip": AI + ".1.5.0",
           "master_ip": AI + ".1.6.0", "conductor_ip": AI + ".1.16.0"}
AI_SSID = AI + ".1.7.1"     # aiWlanSSIDTable: 2 tên, 3 trạng thái, 4 số client, 5 ẩn
AI_AP = AI + ".2.1.1"       # aiAccessPointTable
AI_RADIO = AI + ".2.2.1"    # aiRadioTable
AI_WLAN = AI + ".2.3.1"     # aiWlanTable (BSSID -> ESSID)
AI_CLIENT = AI + ".2.4.1"   # aiClientTable
# cột cần đọc của từng bảng (đọc theo cột để khỏi kéo các bộ đếm không dùng)
AP_COLS = {2: "name", 3: "ip", 4: "serial", 6: "model", 7: "cpu", 8: "mem_free", 9: "uptime", 10: "mem_total",
           11: "status", 13: "role"}
RADIO_COLS = {3: "mac", 4: "channel", 5: "power", 6: "noise", 7: "util4", 8: "util64", 12: "tx_bytes",
              16: "rx_bytes", 20: "status", 21: "clients", 22: "mode"}
WLAN_COLS = {3: "essid", 4: "bssid"}
CLIENT_COLS = {2: "bssid", 3: "ip", 4: "ap_ip", 5: "name", 6: "os", 7: "snr", 11: "tx_rate", 15: "rx_rate",
               16: "uptime"}
MAX_CLIENTS = 1000

_SKIP_IF = re.compile(r"^(lo|docker|veth|tun|tap|sit|gre|dummy|ip6|teql|imq|ifb|bond\d+\.|null)", re.I)
_UPLINK = re.compile(r"^(eth|ge|gi|gigabit|enet|lan|uplink|port|bond|e\d)", re.I)

_prev = {}


def forget(did):
    _prev.pop(did, None)


def _mac(idx_or_bytes):
    if isinstance(idx_or_bytes, (bytes, bytearray)):
        b = list(idx_or_bytes)
    else:
        b = [int(x) for x in str(idx_or_bytes).split(".")]
    return ":".join(f"{x:02x}" for x in b[:6]) if len(b) >= 6 else ""


def _rate32(cur, old, dt):
    """bps từ bộ đếm byte 32 bit (có thể quay vòng)."""
    if cur is None or old is None or dt <= 0:
        return None
    d = cur - old
    if d < 0:
        d += 1 << 32
        if d > (1 << 31):  # lệch quá lớn: AP khởi động lại, bỏ một nhịp
            return None
    return d * 8 / dt


def _rate64(cur, old, dt):
    if cur is None or old is None or dt <= 0 or cur < old:
        return None
    return (cur - old) * 8 / dt


def band_of(channel):
    """'36E', '149+', '6' -> '5G' / '2.4G'; kênh 6 GHz Aruba ghi kèm chữ (vd '6G-37')."""
    s = str(channel or "")
    if s.lower().startswith("6g"):
        return "6G"
    m = re.match(r"\d+", s)
    if not m:
        return None
    return "2.4G" if int(m.group()) <= 14 else "5G"


def _macint(m):
    try:
        return int(m.replace(":", ""), 16)
    except ValueError:
        return None


def _radio_for_bssid(radios, bssid):
    """BSSID của Aruba = MAC radio + một số nhỏ: lấy radio có MAC gần nhất mà không lớn hơn BSSID."""
    b = _macint(bssid) if bssid else None
    if b is None or not radios:
        return None
    best = None
    for rd in radios:
        m = _macint(rd.get("mac") or "")
        if m is not None and 0 <= b - m < 64 and (best is None or m > best[0]):
            best = (m, rd)
    return best[1] if best else None


def _band_for_bssid(radios, bssid):
    rd = _radio_for_bssid(radios, bssid)
    return rd.get("band") if rd else None


_CH_SUFFIX = {1: "+", 2: "-"}


def _channel(v):
    """Bản 8.x trả chuỗi ('36E', '149+'); bản 6.5 trả số: 8 bit thấp là kênh, phần trên là cờ ghép kênh
    (vd 405 = 256 + 149 → '149+', đúng như giao diện Aruba hiện)."""
    if isinstance(v, int):
        if v > 255:
            return f"{v & 0xFF}{_CH_SUFFIX.get(v >> 8, '')}"
        return str(v)
    return text(v)


def _cols(s, base, cols):
    rows = []
    for c in cols:
        rows += s.walk(f"{base}.{c}", limit=20000)
    return table(rows, base)


def _common(s):
    scal = s.get([SYS_DESCR, SYS_OBJID, SYS_UPTIME, SYS_NAME])
    return scal


def poll_ap(dev, timeout=2.0):
    now = time.time()
    t0 = time.time()
    did = dev["id"]
    try:
        with SNMP(dev["host"], dev.get("community") or "public", dev.get("port") or 161, timeout=timeout) as s:
            scal = _common(s)
            if not scal:
                return {"ok": False, "ts": now, "error": "AP trả lời nhưng không có số liệu (community chỉ được xem một phần?)"}
            latency = round((time.time() - t0) * 1000)
            ai = s.get(list(AI_INFO.values()))
            if ai:
                out = _aruba(s, ai, did, now)
            elif str(scal.get(SYS_OBJID) or "").lstrip(".").startswith(RUIJIE_OID):
                out = _ruijie(s, did, now)
            else:
                out = _generic(s, did, now)
    except (OSError, SNMPError) as e:
        return {"ok": False, "ts": now, "error": _err_text(e).replace("NAS", "AP")}
    out.update({"ok": True, "ts": now, "latency_ms": latency})
    out["sys_name"] = text(scal.get(SYS_NAME))
    descr = text(scal.get(SYS_DESCR))
    out["descr"] = descr[:200]
    out["sys_oid"] = str(scal.get(SYS_OBJID) or "")
    if out.get("uptime_s") is None and scal.get(SYS_UPTIME) is not None:
        out["uptime_s"] = int(scal[SYS_UPTIME] / 100)
    if not out.get("os"):
        out["os"] = _guess_os(descr)
    if not out.get("model"):
        out["model"] = _guess_model(descr)
    out["vendor_name"] = _vendor_name(out["sys_oid"], descr, out["vendor"])
    return out


# ---------- Aruba Instant ----------
def _aruba(s, ai, did, now):
    info = {k: ai.get(o) for k, o in AI_INFO.items()}
    aps = _cols(s, AI_AP, AP_COLS)
    radios = _cols(s, AI_RADIO, RADIO_COLS)
    wlans = _cols(s, AI_WLAN, WLAN_COLS)
    ssids = table(s.walk(AI_SSID, limit=2000), AI_SSID)
    clients = _cols(s, AI_CLIENT, CLIENT_COLS)

    prev = _prev.get(did) or {}
    dt = now - prev.get("ts", now)
    old_r = prev.get("radio") or {}
    new_r = {}

    conductor = text(info.get("conductor_ip") or info.get("master_ip") or "")
    ap_list = {}
    for idx, r in aps.items():
        mac = _mac(idx)
        total, free = num(r.get(10)), num(r.get(8))
        ap_list[mac] = {
            "mac": mac, "name": text(r.get(2)) or mac, "ip": text(r.get(3)), "serial": text(r.get(4)),
            "model": text(r.get(6)), "cpu": num(r.get(7)),
            "mem_pct": round((total - free) * 100 / total, 1) if total and free is not None and total >= free else None,
            "uptime_s": int(r[9] / 100) if r.get(9) is not None else None,
            "up": r.get(11) in (None, 1), "role": text(r.get(13)), "radios": [], "clients": 0,
            "rx_bps": None, "tx_bps": None,
        }
        if conductor and ap_list[mac]["ip"] == conductor:
            ap_list[mac]["conductor"] = True
        # AP chưa đặt tên (Aruba để tên = MAC): gọi theo model + IP cho dễ nhận ra, MAC vẫn giữ trong "mac"
        a = ap_list[mac]
        if a["name"].replace("-", ":").lower() == mac.lower():
            lbl = " · ".join(x for x in (a["model"], a["ip"]) if x)
            if lbl:
                a["name"] = lbl

    radio_by_mac = {}
    for idx, r in radios.items():
        parts = idx.split(".")
        ap_mac, ridx = _mac(".".join(parts[:6])), int(parts[6]) if len(parts) > 6 else 0
        noise = num(r.get(6))
        if noise is not None and noise > 0:  # một số bản trả số dương (92 nghĩa là -92 dBm)
            noise = -noise
        util = num(r.get(8))
        if util is None:
            util = num(r.get(7))
        tx, rx = r.get(12), r.get(16)
        key = idx
        new_r[key] = (tx, rx)
        o = old_r.get(key)
        ch = _channel(r.get(4))
        rd = {
            "index": ridx, "mac": _mac(r.get(3)) if isinstance(r.get(3), (bytes, bytearray)) else "",
            "channel": ch, "band": band_of(ch), "power": num(r.get(5)), "noise": noise, "util": util,
            # bản 6.5 không có cột số client (21): None = chưa biết, đếm lại từ bảng client bên dưới
            "clients": int(r[21]) if r.get(21) is not None else None, "up": r.get(20) in (None, 1),
            "mode": text(r.get(22)),
            # tx của radio = dữ liệu AP phát xuống client (client tải xuống)
            "rx_bps": _rate32(tx, o[0] if o else None, dt), "tx_bps": _rate32(rx, o[1] if o else None, dt),
        }
        radio_by_mac.setdefault(ap_mac, []).append(rd)
        ap = ap_list.get(ap_mac)
        if ap is None:
            ap = ap_list[ap_mac] = {"mac": ap_mac, "name": ap_mac, "ip": "", "up": True, "radios": [], "clients": 0,
                                    "rx_bps": None, "tx_bps": None}
        ap["radios"].append(rd)
    for ap in ap_list.values():
        ap["radios"].sort(key=lambda x: x["index"])
        rx = [r["rx_bps"] for r in ap["radios"] if r["rx_bps"] is not None]
        tx = [r["tx_bps"] for r in ap["radios"] if r["tx_bps"] is not None]
        ap["rx_bps"] = sum(rx) if rx else None
        ap["tx_bps"] = sum(tx) if tx else None

    # BSSID -> (SSID, AP, băng tần)
    bss = {}
    for idx, w in wlans.items():
        parts = idx.split(".")
        ap_mac = _mac(".".join(parts[:6]))
        bssid = _mac(w.get(4)) if isinstance(w.get(4), (bytes, bytearray)) else ""
        if bssid:
            bss[bssid] = {"ssid": text(w.get(3)), "ap": ap_mac}
    ip2ap = {a["ip"]: a for a in ap_list.values() if a.get("ip")}

    cl = []
    for idx, c in clients.items():
        bssid = _mac(c.get(2)) if isinstance(c.get(2), (bytes, bytearray)) else ""
        b = bss.get(bssid) or {}
        ap = ip2ap.get(text(c.get(4))) or ap_list.get(b.get("ap") or "")
        rd = _radio_for_bssid(ap.get("radios") if ap else None, bssid)
        band = rd["band"] if rd else None
        cl.append({"_ap": ap, "_radio": rd,
            "mac": _mac(idx), "ip": text(c.get(3)), "name": text(c.get(5)), "os": text(c.get(6)),
            "snr": num(c.get(7)), "tx_rate": num(c.get(11)), "rx_rate": num(c.get(15)),
            "uptime_s": int(c[16] / 100) if c.get(16) is not None else None,
            "ap": ap["name"] if ap else text(c.get(4)), "ssid": b.get("ssid") or "", "band": band,
        })
    cl.sort(key=lambda x: (x["ap"] or "", (x["name"] or x["mac"]).lower()))

    # Số client: bảng client là nguồn đúng nhất (bản 6.5 không điền số client của radio/SSID).
    # Cột của radio chỉ dùng khi không đọc được bảng client.
    have_cl = bool(clients)
    for ap in ap_list.values():
        mine = [c for c in cl if c["_ap"] is ap]
        for rd in ap["radios"]:
            if have_cl or rd["clients"] is None:
                rd["clients"] = sum(1 for c in mine if c["_radio"] is rd)
        ap["clients"] = len(mine) if have_cl else sum(rd["clients"] or 0 for rd in ap["radios"])
    for c in cl:
        c.pop("_ap", None)
        c.pop("_radio", None)

    ss = []
    for idx in sorted(ssids, key=lambda k: int(k.split(".")[0])):
        r = ssids[idx]
        name = text(r.get(2))
        if name:
            # aiSSIDStatus: enable(0), disable(1)
            n_cl = sum(1 for c in cl if c["ssid"] == name) if clients or r.get(4) is None else int(r[4])
            ss.append({"name": name, "clients": n_cl, "up": r.get(3) in (None, 0), "hidden": r.get(5) == 1})
    if not ss and bss:  # bản cũ không có aiWlanSSIDTable: đếm từ bảng client
        names = sorted({b["ssid"] for b in bss.values() if b["ssid"]})
        ss = [{"name": n, "clients": sum(1 for c in cl if c["ssid"] == n), "up": True} for n in names]

    ap_items = sorted(ap_list.values(), key=lambda a: _natural(a["name"]))
    up_aps = [a for a in ap_items if a["up"]]
    all_r = [r for a in up_aps for r in a["radios"] if r["up"]]
    cond = next((a for a in ap_items if a.get("conductor")), None)
    rx = [a["rx_bps"] for a in ap_items if a["rx_bps"] is not None]
    tx = [a["tx_bps"] for a in ap_items if a["tx_bps"] is not None]
    cpus = [a["cpu"] for a in up_aps if a.get("cpu") is not None]
    mems = [a["mem_pct"] for a in up_aps if a.get("mem_pct") is not None]
    utils = [r["util"] for r in all_r if r["util"] is not None]
    noises = [r["noise"] for r in all_r if r["noise"] is not None]
    _prev[did] = {"ts": now, "radio": new_r}
    total_clients = len(cl) if clients else sum(a["clients"] or 0 for a in ap_items)
    return {
        "vendor": "aruba-instant", "cluster_name": text(info.get("vc_name")), "os": text(info.get("vc_version")) or None,
        "vc_ip": text(info.get("vc_ip")) or None, "conductor_ip": conductor or None,
        "conductor": cond["name"] if cond else None,
        "model": cond.get("model") if cond else (ap_items[0].get("model") if ap_items else None),
        "uptime_s": cond.get("uptime_s") if cond else None,
        "aps": ap_items, "aps_total": len(ap_items), "aps_up": len(up_aps),
        "not_vc": bool(ai) and not aps,
        "cpu": max(cpus) if cpus else None, "mem_pct": max(mems) if mems else None,
        "clients": total_clients, "util": max(utils) if utils else None, "noise": max(noises) if noises else None,
        "rx_bps": sum(rx) if rx else None, "tx_bps": sum(tx) if tx else None,
        "ssids": ss, "clients_list": cl[:MAX_CLIENTS], "clients_more": max(0, len(cl) - MAX_CLIENTS),
        "radios_count": {b: sum(1 for r in all_r if r["band"] == b) for b in ("2.4G", "5G", "6G")},
    }


# ---------- AP hãng khác: MIB chuẩn ----------
def _generic(s, did, now):
    prev = _prev.get(did) or {}
    dt = now - prev.get("ts", now)
    scal = s.get([*MEM.values(), *CPU_RAW.values()])
    procs = s.walk(HR_PROC_LOAD)
    storage = table(s.walk(HR_STORAGE), HR_STORAGE) if not scal.get(MEM["total"]) else {}
    names = dict(s.walk(IF_NAME)) or {o.replace(IF_DESCR, IF_NAME): v for o, v in s.walk(IF_DESCR)}
    opers = dict(s.walk(IF_OPER))
    ins, outs = dict(s.walk(IF_IN64)), dict(s.walk(IF_OUT64))
    big = bool(ins)
    if not big:
        ins = {o.replace(IF_IN32, IF_IN64): v for o, v in s.walk(IF_IN32)}
        outs = {o.replace(IF_OUT32, IF_OUT64): v for o, v in s.walk(IF_OUT32)}
    rate = _rate64 if big else _rate32

    raw = {k: int(scal[o]) for k, o in CPU_RAW.items() if o in scal}
    cpu = _cpu(raw, prev.get("cpu")) if len(raw) >= 4 else None
    loads = [num(v) for _o, v in procs if num(v) is not None]
    if cpu is None and loads:
        cpu = round(sum(loads) / len(loads), 1)
    mem_pct = None
    mt = num(scal.get(MEM["total"]))
    if mt:
        used = mt - (num(scal.get(MEM["avail"])) or 0) - (num(scal.get(MEM["buffer"])) or 0) \
            - (num(scal.get(MEM["cached"])) or 0)
        mem_pct = round(max(0, used) * 100 / mt, 1)
    else:
        for row in storage.values():
            if str(row.get(2)) == RAM_TYPE and _u32(row.get(5)):
                mem_pct = round(_u32(row.get(6)) * 100 / _u32(row.get(5)), 1)
                break

    counters, ifs = {}, []
    for oid, name in names.items():
        idx = oid.rsplit(".", 1)[1]
        rx, tx = ins.get(f"{IF_IN64}.{idx}"), outs.get(f"{IF_OUT64}.{idx}")
        nm = text(name)
        if rx is None or tx is None or _SKIP_IF.match(nm):
            continue
        counters[idx] = (rx, tx)
        old = (prev.get("if") or {}).get(idx)
        ifs.append({"name": nm, "up": opers.get(f"{IF_OPER}.{idx}") == 1,
                    "rx_bps": rate(rx, old[0] if old else None, dt), "tx_bps": rate(tx, old[1] if old else None, dt)})
    up = [i for i in ifs if i["up"]]
    uplinks = [i for i in up if _UPLINK.match(i["name"]) and "." not in i["name"]] or up
    for i in ifs:
        i["agg"] = i in uplinks
    rxs = [i["rx_bps"] for i in uplinks if i["rx_bps"] is not None]
    txs = [i["tx_bps"] for i in uplinks if i["tx_bps"] is not None]
    _prev[did] = {"ts": now, "if": counters, "cpu": raw}
    return {
        "vendor": "generic", "cpu": cpu, "mem_pct": mem_pct,
        # cổng uplink: dữ liệu đi VÀO AP từ switch là dữ liệu client tải xuống
        "rx_bps": sum(rxs) if rxs else None, "tx_bps": sum(txs) if txs else None,
        "clients": None, "util": None, "noise": None,
        "interfaces": sorted(ifs, key=lambda i: _natural(i["name"])),
    }


# ---------- Ruijie RGOS (AP810-L…): CPU, RAM, model, firmware qua MIB riêng; băng thông từng radio qua IF-MIB.
# Thử với AP810-L, AP_RGOS 11.9(6)W5B9P2: nhánh 4881 không có client/SSID/kênh, cũng không có IEEE802dot11-MIB.
RUIJIE_OID = "1.3.6.1.4.1.4881"
RJ = "1.3.6.1.4.1.4881.1.1.10.2"
RJ_SCAL = {"fw": RJ + ".1.1.2.0", "serial": RJ + ".1.1.24.0", "model": RJ + ".1.1.26.0",
           "cpu5s": RJ + ".36.1.1.1.0", "cpu1m": RJ + ".36.1.1.2.0", "mem_pct": RJ + ".35.1.1.1.3.1",
           "mem_total": RJ + ".35.1.1.1.6.1", "mem_used": RJ + ".35.1.1.1.7.1"}
_RADIO_IF = re.compile(r"^(do|dot11radio)\s*(\d+)/0$", re.I)


def _ruijie(s, did, now):
    out = _generic(s, did, now)
    r = s.get(list(RJ_SCAL.values()))
    v = {k: r.get(o) for k, o in RJ_SCAL.items()}
    cpu = num(v["cpu1m"]) if v["cpu1m"] is not None else num(v["cpu5s"])
    mem = num(v["mem_pct"])
    if mem is None and num(v["mem_total"]):
        mem = round(num(v["mem_used"]) * 100 / num(v["mem_total"]), 1)
    # băng thông Wi-Fi = cộng các radio chính (Do1/0, Do2/0); radio phát (out) là client tải xuống
    radios = []
    for i in out.get("interfaces") or []:
        m = _RADIO_IF.match(i["name"])
        i["agg"] = False
        if m:
            i["agg"] = True
            n = int(m.group(2))
            i["name"] = f"Radio {n} ({'2.4G' if n == 1 else '5G' if n == 2 else 'radio'})"
            radios.append(i)
    # bỏ cổng ảo (BVI, Mobile-Tunnel, Null, radio con .1) cho bảng gọn
    out["interfaces"] = [i for i in out.get("interfaces") or [] if i["agg"] or re.match(r"^(gi|te|fa|eth)", i["name"], re.I)]
    if radios:
        dn = [i["tx_bps"] for i in radios if i["up"] and i["tx_bps"] is not None]
        up = [i["rx_bps"] for i in radios if i["up"] and i["rx_bps"] is not None]
        out["rx_bps"] = sum(dn) if dn else None
        out["tx_bps"] = sum(up) if up else None
    out.update({"vendor": "ruijie", "cpu": cpu if cpu is not None else out.get("cpu"),
                "mem_pct": mem if mem is not None else out.get("mem_pct"),
                "model": text(v["model"]) or None, "os": text(v["fw"]).split(",")[0] or None,
                "serial": text(v["serial"]) or None, "no_clients": True})
    return out


_VENDORS = {"14823": "Aruba", "4881": "Ruijie", "26928": "Aerohive", "41112": "Ubiquiti", "11863": "TP-Link",
            "9": "Cisco", "25053": "Ruckus", "2011": "Huawei", "14988": "MikroTik", "8072": "Linux (Net-SNMP)",
            "17713": "Cambium", "4413": "Ubiquiti (EdgeOS)", "12356": "Fortinet", "29671": "Cisco Meraki",
            "171": "D-Link", "4526": "Netgear", "3902": "ZTE", "10002": "Ubiquiti"}


def _vendor_name(oid, descr, vendor):
    if vendor == "aruba-instant":
        return "Aruba Instant"
    if vendor == "ruijie":
        return "Ruijie"
    m = re.match(r"^\.?1\.3\.6\.1\.4\.1\.(\d+)", oid or "")
    if m and m.group(1) in _VENDORS:
        return _VENDORS[m.group(1)]
    for k in ("Ruijie", "Reyee", "Aerohive", "HiveOS", "UniFi", "TP-Link", "Omada", "Ruckus", "Huawei", "Cisco"):
        if k.lower() in (descr or "").lower():
            return k
    return None


def _guess_os(descr):
    m = re.search(r"(Version|ver\.?|firmware)\s*:?\s*([\w.\-()]+)", descr or "", re.I)
    return m.group(2)[:40] if m else (descr.split(",")[0][:60] if descr else None)


def _guess_model(descr):
    m = re.search(r"\b(RG-[\w\-]+|AP-?\d{3}\w*|AP\d{3}\w*|U\d[\w\-]+|EAP\d+\w*)\b", descr or "", re.I)
    return m.group(1) if m else None


# ---------- xuất dữ liệu thô để thêm hãng mới ----------
def _fmt(v):
    if isinstance(v, (bytes, bytearray)):
        if v and all(32 <= b < 127 or b in (9, 10, 13) for b in v):
            return '"' + v.decode() + '"'
        return "0x" + v.hex(" ")
    return str(v)


def dump(dev, limit=6000, timeout=3.0):
    """Walk system + IF-MIB + nhánh riêng của hãng, trả về text dạng 'OID = giá trị'."""
    lines = []
    with SNMP(dev["host"], dev.get("community") or "public", dev.get("port") or 161, timeout=timeout) as s:
        sysrows = s.walk(SYS, limit=200)
        if not sysrows:
            raise SNMPError("AP không trả lời nhánh system")
        objid = dict(sysrows).get(SYS_OBJID, "")
        m = re.match(r"^\.?(1\.3\.6\.1\.4\.1\.\d+)", str(objid))
        branches = [("system", sysrows), ("ifName", s.walk(IF_NAME, limit=500)),
                    ("ifDescr", s.walk(IF_DESCR, limit=500)), ("hrProcessorLoad", s.walk(HR_PROC_LOAD, limit=200))]
        if m:
            branches.append((f"enterprise {m.group(1)}", s.walk(m.group(1), limit=limit)))
        if not m or not m.group(1).endswith(".14823"):
            ai = s.walk(AI, limit=limit)
            if ai:
                branches.append(("Aruba Instant", ai))
    lines.append(f"# RosPatrol SNMP dump {time.strftime('%Y-%m-%d %H:%M:%S')} host={dev['host']}")
    for title, rows in branches:
        lines.append(f"\n# --- {title}: {len(rows)} dòng ---")
        lines += [f"{o} = {_fmt(v)}" for o, v in rows]
    return "\n".join(lines) + "\n"
