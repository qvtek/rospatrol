"""Chế độ demo: router giả để xem thử giao diện (ROSPATROL_DEMO=1)."""
import math
import random
import time

DEMO_CUSTOMERS = [
    ("Cà phê Mộc", "Chị Lan", "0909 000 111"),
    ("Công ty An Phát", "Anh Tuấn (IT)", "0912 000 222"),
    ("Shop Hoa Mai", "Chị Mai", "0933 000 333"),
    ("Nhà riêng", "", ""),
]

# tên, địa điểm, model, phiên bản, số nhân, RAM MB, khách (chỉ số trong DEMO_CUSTOMERS)
DEMO_ROUTERS = [
    ("rb5009-nha", "Thủ Đức", "RB5009UG+S+", "7.20.4", 4, 1024, 3),
    ("moc-q9", "Quận 9", "hAP ac2", "7.19.6", 4, 128, 0),
    ("hoamai-q1", "Quận 1", "hAP ax2", "7.20.4", 4, 1024, 2),
    ("anphat-kho", "Kho Bình Dương", "hEX S", "7.16.2", 2, 256, 1),
    ("anphat-vp", "Văn phòng Q7", "CCR2004-16G-2S+", "7.20.4", 4, 4096, 1),
    ("moc-q2", "Quận 2", "hAP ac3", "7.18.2", 4, 256, 0),
    ("nha-ba-ngoai", "Long Thành", "hAP lite", "6.49.18", 1, 32, 3),
    ("hoamai-q3", "Quận 3", "RB760iGS", "7.20.4", 2, 256, 2),
]

DEMO_TARGETS = {
    "moc-q9": [("WAN FPT", "8.8.8.8", "wan", "pppoe-out1"), ("WAN Viettel", "8.8.8.8", "wan", "pppoe-out2"),
               ("Đầu ghi Dahua", "192.168.10.200", "device", ""), ("Cam cổng", "192.168.10.21", "device", ""),
               ("Cam quầy", "192.168.10.22", "device", ""), ("AP tầng 2", "192.168.10.5", "device", "")],
    "anphat-vp": [("WAN VNPT", "8.8.8.8", "wan", "pppoe-out1"), ("Switch core", "10.0.0.2", "device", ""),
                  ("AP sảnh", "10.0.0.11", "device", ""), ("Máy chấm công", "10.0.0.50", "device", "")],
    "hoamai-q1": [("Đầu ghi", "192.168.1.200", "device", ""), ("Cam kho", "192.168.1.23", "device", "")],
}

# tên, model, DSM, số ổ, dung lượng ổ TB, khách
DEMO_NAS = [
    ("DS920+ nhà", "DS920+", "DSM 7.2.2-72806 Update 3", 4, 8, "Nhà riêng"),
    ("DS220+ An Phát", "DS220+", "DSM 7.1.1-42962 Update 6", 2, 4, "Công ty An Phát"),
]

_boot = {}


def seed(store):
    if not store.routers():
        seed_routers(store)
    seed_nas(store)
    seed_ap(store)


def seed_routers(store):
    cids = [store.add_customer({"name": n, "contact": c, "phone": p}) for n, c, p in DEMO_CUSTOMERS]
    for i, (name, site, *_rest, cust) in enumerate(DEMO_ROUTERS):
        rid = store.add_router({"name": name, "host": f"10.11.12.{101 + i}", "site": site,
                                "username": "rospatrol", "password": "demo", "customer_id": cids[cust]})
        for tname, addr, kind, iface in DEMO_TARGETS.get(name, []):
            store.add_target({"router_id": rid, "name": tname, "address": addr, "kind": kind, "interface": iface})
    by_name = {r["name"]: r for r in store.routers()}
    store.set_maintenance([by_name["hoamai-q3"]["id"]], time.time() + 5400)
    # lịch sử giả 24 giờ để biểu đồ có hình
    end = time.time()
    for r in store.routers():
        targets = store.targets(r["id"])
        t = end - 86400
        rows = []
        while t < end:
            res = poll_router(r, {}, now=t, targets=targets)
            if r["name"] == "moc-q9" and end - 30000 < t < end - 28000:
                res = {"ok": False, "ts": t}
            store.add_sample(r["id"], res)
            for tid, tr in (res.get("targets") or {}).items():
                rows.append((tid, t, 1 if tr["ok"] else 0, tr["rtt"], tr["loss"]))
            t += 120
        store.add_target_samples(rows)
    vp, moc = by_name["anphat-vp"]["id"], by_name["moc-q9"]["id"]
    store.add_event(vp, "warn", "cpu", "CPU cao: 96%", end - 5400)
    store.add_event(moc, "down", "down", "Mất kết nối: hết thời gian chờ (router không trả lời)", end - 30000)
    store.add_event(moc, "up", "up", "Đã kết nối lại sau 33 phút. Router đã khởi động lại (có thể mất điện).",
                    end - 28000)


def _ping(t, idx, now):
    if t["name"] == "Cam cổng":
        return {"ok": False, "rtt": None, "loss": 100.0, "error": "timeout"}
    base = 18 if t["kind"] == "wan" else 1.5
    rtt = round(base + random.random() * base * 0.6 + (math.sin(now / 3000 + idx) + 1) * base * 0.3, 2)
    loss = 33.3 if random.random() < 0.02 else 0.0
    return {"ok": True, "rtt": rtt, "loss": loss, "error": None}


def poll_router(router, defaults, timeout=6, now=None, targets=None):
    idx = (router["id"] - 1) % len(DEMO_ROUTERS)
    name, site, model, ver, cpus, ram, _c = DEMO_ROUTERS[idx]
    now = now or time.time()
    if name == "nha-ba-ngoai":
        return {"ok": False, "error": "hết thời gian chờ (router không trả lời)", "ts": now}
    if name == "anphat-kho" and int(now / 120) % 4 == 0:
        return {"ok": False, "error": "hết thời gian chờ (router không trả lời)", "ts": now}
    boot = _boot.setdefault(router["id"], now - random.randint(3600, 40 * 86400))
    wave = (math.sin(now / 5000 + idx) + 1) / 2
    cpu = 4 + wave * 30 + random.random() * 8
    if name == "anphat-vp":
        cpu = 70 + wave * 28
    rx = (5 + wave * 80 + random.random() * 10) * 1e6 * (3 if "CCR" in model else 1)
    tx = rx * (0.12 + random.random() * 0.05)
    temp = None if "lite" in model else 38 + wave * 12 + idx
    wan = "pppoe-out1"
    ifaces = [
        {"name": "ether1", "type": "ether", "running": True, "disabled": False, "comment": "WAN modem",
         "rx_bps": rx * 1.02, "tx_bps": tx * 1.02, "link_downs": 1, "last_down": ""},
        {"name": wan, "type": "pppoe-out", "running": True, "disabled": False, "comment": "FPT",
         "rx_bps": rx, "tx_bps": tx, "link_downs": 0, "last_down": ""},
        {"name": "bridge", "type": "bridge", "running": True, "disabled": False, "comment": "LAN",
         "rx_bps": tx * 0.98, "tx_bps": rx * 0.97, "link_downs": 0, "last_down": ""},
        {"name": "ether2", "type": "ether", "running": True, "disabled": False, "comment": "Switch PoE",
         "rx_bps": tx * 0.6, "tx_bps": rx * 0.5, "link_downs": 3, "last_down": "2026-11-20 08:12:44"},
        {"name": "ether3", "type": "ether", "running": idx % 2 == 0, "disabled": False, "comment": "AP tầng 2",
         "rx_bps": tx * 0.3 if idx % 2 == 0 else 0, "tx_bps": rx * 0.4 if idx % 2 == 0 else 0,
         "link_downs": 0, "last_down": ""},
        {"name": "ether5", "type": "ether", "running": False, "disabled": True, "comment": "",
         "rx_bps": 0, "tx_bps": 0, "link_downs": 0, "last_down": ""},
        {"name": "wg-home", "type": "wg", "running": True, "disabled": False, "comment": "tunnel về server",
         "rx_bps": 3200, "tx_bps": 41000, "link_downs": 0, "last_down": ""},
    ]
    return {
        "ok": True, "ts": now, "latency_ms": random.randint(18, 60),
        "identity": name, "board": model, "model": model, "serial": f"HG{9000 + idx}XYZ",
        "firmware": ver, "version": f"{ver} (stable)", "arch": "arm64",
        "uptime_s": int(now - boot), "cpu": round(cpu), "cpu_count": cpus,
        "mem_total": ram * 1024 * 1024, "mem_used": ram * 1024 * 1024 * (0.25 + wave * 0.2),
        "hdd_total": 128 * 1024 * 1024, "hdd_used": 40 * 1024 * 1024,
        "temp": temp, "voltage": 24.1,
        "wan_iface": wan, "wan_running": True, "rx_bps": rx, "tx_bps": tx,
        "public_ip": f"113.177.{idx * 7}.{20 + idx}", "dns_name": f"hf{idx}0903s.sn.mynetname.net",
        "dhcp_leases": 12 + idx * 9, "wifi_clients": None if "CCR" in model or "hEX" in model else 4 + idx * 3,
        "interfaces": ifaces,
        "targets": {t["id"]: _ping(t, idx, now) for t in targets or []},
        "netwatch": [{"host": "192.168.88.250", "status": "up", "since": "2026-11-26 21:04:11",
                      "comment": "Máy in", "type": "simple"}] if name == "moc-q9" else [],
    }


def seed_nas(store):
    if store.nas_list():
        return
    cust = {c["name"]: c["id"] for c in store.customers()}
    if not cust:
        cust = {n: store.add_customer({"name": n, "contact": c, "phone": p}) for n, c, p in DEMO_CUSTOMERS}
    for i, (name, *_r, cname) in enumerate(DEMO_NAS):
        store.add_nas({"name": name, "host": f"192.168.{10 + i}.20", "community": "rospatrol",
                       "customer_id": cust.get(cname)})
    end = time.time()
    for n in store.nas_list():
        t = end - 86400
        while t < end:
            res = poll_nas(n, now=t)
            if n["name"].startswith("DS220") and end - 52000 < t < end - 50200:
                res = {"ok": False, "ts": t}
            store.add_nas_sample(n["id"], res)
            t += 120
    ds220 = [n for n in store.nas_list() if n["name"].startswith("DS220")][0]
    store.add_event(None, "down", "down", "NAS mất kết nối: hết thời gian chờ (NAS không trả lời SNMP)", end - 52000,
                    nas_id=ds220["id"])
    store.add_event(None, "up", "up", "NAS kết nối lại sau 30 phút. NAS đã khởi động lại (có thể mất điện).",
                    end - 50200, nas_id=ds220["id"])


_nas_boot = {}


def poll_nas(nas, timeout=2, now=None):
    idx = (nas["id"] - 1) % len(DEMO_NAS)
    name, model, dsm, ndisk, tb, _c = DEMO_NAS[idx]
    now = now or time.time()
    boot = _nas_boot.setdefault(nas["id"], now - (23 * 86400 if idx == 0 else 50000))
    wave = (math.sin(now / 4000 + idx * 2) + 1) / 2
    burst = 1 if int(now / 900) % 7 == 0 else 0
    rx = (2 + wave * 30 + burst * 380 + random.random() * 4) * 1e6
    tx = (1 + wave * 12 + random.random() * 3 + (90 if int(now / 600) % 9 == 1 else 0)) * 1e6
    disks = []
    for d in range(ndisk):
        health, status, bad = 1, 1, 0
        if idx == 1 and d == 1:
            health, bad = 2, 24
        disks.append({"id": f"Disk {d + 1}", "name": f"sata{d + 1}", "model": "WD80EFZZ" if tb == 8 else "ST4000VN008",
                      "type": "SATA", "status": status, "status_text": "Bình thường", "health": health,
                      "health_text": {1: "Tốt", 2: "Cảnh báo"}[health], "role": "data",
                      "temp": round(33 + wave * 6 + d), "bad_sectors": bad, "remain_life": None})
    raw = ndisk * tb * 1e12 * (0.75 if ndisk > 2 else 0.5)
    used_pct = 0.73 if idx == 0 else 0.91
    vol = {"name": "volume1", "total": raw, "used": raw * used_pct}
    raids = [{"name": "Storage Pool 1", "status": 1 if idx == 0 else 11,
              "status_text": "Bình thường" if idx == 0 else "Suy giảm (degraded)", "total": None, "free": None},
             {"name": "Volume 1", "status": 1 if idx == 0 else 11,
              "status_text": "Bình thường" if idx == 0 else "Suy giảm (degraded)", "total": raw, "free": raw - vol["used"]}]
    ifs = [{"name": "eth0", "up": True, "rx_bps": rx * 0.6, "tx_bps": tx * 0.55, "agg": False},
           {"name": "eth1", "up": True, "rx_bps": rx * 0.4, "tx_bps": tx * 0.45, "agg": False},
           {"name": "bond0", "up": True, "rx_bps": rx, "tx_bps": tx, "agg": True}] if idx == 0 else \
          [{"name": "eth0", "up": True, "rx_bps": rx, "tx_bps": tx, "agg": True},
           {"name": "eth1", "up": False, "rx_bps": None, "tx_bps": None, "agg": False}]
    return {
        "ok": True, "ts": now, "latency_ms": random.randint(2, 9), "vendor": "synology",
        "sys_name": name.split()[0].lower(), "descr": "Linux " + name, "model": model, "serial": f"20A0PDN{idx}2345",
        "os": dsm, "uptime_s": int(now - boot), "cpu": round(3 + wave * 18 + burst * 35 + random.random() * 4, 1),
        "cpu_count": 4 if idx == 0 else 2, "load": [0.4 + wave, 0.5 + wave * 0.8, 0.6 + wave * 0.5],
        "mem_total": (8 if idx == 0 else 2) * 1024 ** 3, "mem_used": (8 if idx == 0 else 2) * 1024 ** 3 * (0.32 + wave * 0.1),
        "temp": round(41 + wave * 7 + idx * 3), "sys_status": 1, "power_ok": True, "fan_sys_ok": True,
        "fan_cpu_ok": True, "upgrade": idx == 1, "volumes": [vol], "vol_pct": used_pct * 100, "raids": raids,
        "disks": disks, "disk_temp_max": max(d["temp"] for d in disks), "rx_bps": rx, "tx_bps": tx, "interfaces": ifs,
    }


# ---------- AP Wi-Fi ----------
# tên, kiểu, khách
DEMO_AP = [
    ("Wi-Fi quán Q9", "aruba", "Cà phê Mộc"),
    ("AP sảnh An Phát", "generic", "Công ty An Phát"),
]
_AP_NAMES = ["AP-Tang1", "AP-Tang2", "AP-SanVuon"]
_ap_boot = {}


def seed_ap(store):
    if any(n.get("kind") == "ap" for n in store.nas_list()):
        return
    cust = {c["name"]: c["id"] for c in store.customers()}
    for i, (name, _k, cname) in enumerate(DEMO_AP):
        store.add_nas({"name": name, "host": f"192.168.{20 + i}.5", "community": "rospatrol", "kind": "ap",
                       "customer_id": cust.get(cname)})
    end = time.time()
    for n in store.nas_list():
        if n.get("kind") != "ap":
            continue
        t = end - 86400
        while t < end:
            store.add_nas_sample(n["id"], poll_ap(n, now=t))
            t += 120


def _demo_idx(dev):
    aps = [n for n in DEMO_AP]
    for i, (name, *_r) in enumerate(aps):
        if dev.get("name") == name:
            return i
    return dev["id"] % len(aps)


def poll_ap(dev, timeout=2, now=None):
    idx = _demo_idx(dev)
    now = now or time.time()
    hour = time.localtime(now).tm_hour + time.localtime(now).tm_min / 60
    busy = max(0.05, math.exp(-((hour - 12) ** 2) / 8) + 0.8 * math.exp(-((hour - 19.5) ** 2) / 3))
    boot = _ap_boot.setdefault(dev["id"], now - 9 * 86400)
    if DEMO_AP[idx][1] == "generic":
        rx = (3 + busy * 60 + random.random() * 5) * 1e6
        tx = (1 + busy * 15 + random.random() * 2) * 1e6
        return {"ok": True, "ts": now, "latency_ms": random.randint(2, 6), "vendor": "generic", "vendor_name": "Ruijie",
                "sys_name": "Ruijie", "descr": "Ruijie Reyee RG-RAP2260(G) ReyeeOS 2.320", "model": "RG-RAP2260(G)",
                "os": "ReyeeOS 2.320", "uptime_s": int(now - boot), "cpu": round(5 + busy * 20, 1),
                "mem_pct": round(48 + busy * 6, 1), "rx_bps": rx, "tx_bps": tx, "clients": None, "util": None,
                "noise": None, "interfaces": [{"name": "eth0", "up": True, "rx_bps": rx, "tx_bps": tx, "agg": True},
                                              {"name": "br-lan", "up": True, "rx_bps": rx, "tx_bps": tx, "agg": False}]}
    aps, cl = [], []
    for a, nm in enumerate(_AP_NAMES):
        up = not (a == 2 and int(now / 3600) % 24 == 3)
        radios = []
        for r, (band, ch) in enumerate((("2.4G", ["1", "6", "11"][a]), ("5G", ["36E", "52E", "149E"][a]))):
            n_cl = int(busy * (14 if band == "5G" else 6) * (1.3 if a == 0 else 1) + random.random() * 3) if up else 0
            util = min(99, round(busy * (55 if band == "2.4G" else 30) + random.random() * 8 + (30 if a == 0 and band == "2.4G" else 0)))
            radios.append({"index": r, "mac": f"20:4c:03:0{a}:a{r}:10", "channel": ch, "band": band,
                           "power": 15 if band == "2.4G" else 18, "noise": -95 + random.randint(0, 4) + (6 if band == "2.4G" else 0),
                           "util": util if up else None, "clients": n_cl, "up": up, "mode": "access",
                           "rx_bps": (busy * 25 + random.random()) * 1e6 * n_cl / 8 if up else None,
                           "tx_bps": (busy * 5 + random.random()) * 1e6 * n_cl / 8 if up else None})
        ncl = sum(r["clients"] for r in radios)
        rxs = [r["rx_bps"] for r in radios if r["rx_bps"] is not None]
        txs = [r["tx_bps"] for r in radios if r["tx_bps"] is not None]
        aps.append({"mac": f"20:4c:03:0{a}:00:00", "name": nm, "ip": f"192.168.20.{11 + a}", "serial": f"CNF7J0{a}ABC",
                    "model": "325" if a < 2 else "AP-303", "cpu": round(4 + busy * 25 + random.random() * 4) if up else None,
                    "mem_pct": round(55 + busy * 8, 1) if up else None, "uptime_s": int(now - boot) if up else None,
                    "up": up, "role": "conductor" if a == 0 else "member", "conductor": a == 0, "radios": radios,
                    "clients": ncl, "rx_bps": sum(rxs) if rxs else None, "tx_bps": sum(txs) if txs else None})
        names = ["iPhone-Lan", "Galaxy-S23", "MacBook-Air", "android-7f2a", "DESKTOP-K3", "iPad", "Redmi-Note"]
        oses = ["iOS", "Android", "Mac OS X", "Android", "Win 10", "iOS", "Android"]
        for k in range(min(ncl, 12)):
            r = radios[1] if k % 3 else radios[0]
            cl.append({"mac": f"a4:83:e7:{a:02x}:{k:02x}:1{k % 10}", "ip": f"192.168.20.{100 + a * 20 + k}",
                       "name": names[k % 7] + (f"-{k}" if k >= 7 else ""), "os": oses[k % 7], "snr": 18 + (k * 7) % 30,
                       "tx_rate": [144, 866, 433, 72, 1200][k % 5], "rx_rate": [130, 780, 390, 65, 960][k % 5],
                       "uptime_s": 300 + k * 911, "ap": nm, "ssid": "Moc Cafe" if k % 4 else "Moc Staff", "band": r["band"]})
    up_aps = [a for a in aps if a["up"]]
    all_r = [r for a in up_aps for r in a["radios"]]
    total = sum(a["clients"] for a in aps)
    return {"ok": True, "ts": now, "latency_ms": random.randint(3, 12), "vendor": "aruba-instant",
            "vendor_name": "Aruba Instant", "sys_name": "Moc-Q9", "cluster_name": "Moc-Q9", "os": "8.10.0.12_89456",
            "vc_ip": "192.168.20.10", "conductor_ip": "192.168.20.11", "conductor": "AP-Tang1", "model": "325",
            "uptime_s": int(now - boot), "aps": aps, "aps_total": len(aps), "aps_up": len(up_aps), "not_vc": False,
            "cpu": max(a["cpu"] for a in up_aps), "mem_pct": max(a["mem_pct"] for a in up_aps), "clients": total,
            "util": max(r["util"] for r in all_r), "noise": max(r["noise"] for r in all_r),
            "rx_bps": sum(a["rx_bps"] or 0 for a in aps), "tx_bps": sum(a["tx_bps"] or 0 for a in aps),
            "ssids": [{"name": "Moc Cafe", "clients": round(total * 0.75), "up": True, "hidden": False},
                      {"name": "Moc Staff", "clients": total - round(total * 0.75), "up": True, "hidden": True}],
            "clients_list": cl, "clients_more": 0,
            "radios_count": {"2.4G": sum(1 for r in all_r if r["band"] == "2.4G"),
                             "5G": sum(1 for r in all_r if r["band"] == "5G"), "6G": 0}}


# ---------- quét bảo mật (dữ liệu giả cho secscan) ----------

def _fw(chain, action, **kw):
    d = {"chain": chain, "action": action, "disabled": "false"}
    d.update({k.replace("_", "-"): v for k, v in kw.items()})
    return d


def secscan_inputs(router):
    """Cấu hình giả từng router demo, đủ kiểu: chuẩn defconf, 2 WAN hở 1 cổng, v6 cũ mở hết…"""
    name = router["name"]
    defconf_fw = [
        _fw("input", "accept", connection_state="established,related,untracked"),
        _fw("input", "drop", connection_state="invalid"),
        _fw("input", "accept", protocol="icmp"),
        _fw("input", "drop", in_interface_list="!LAN"),
        _fw("forward", "accept", connection_state="established,related,untracked"),
        _fw("forward", "drop", connection_state="invalid"),
        _fw("forward", "drop", connection_state="new", connection_nat_state="!dstnat", in_interface_list="WAN"),
    ]
    inp = {
        "/ip/service": [{"name": n, "port": p, "disabled": d} for n, p, d in
                        [("telnet", "23", "true"), ("ftp", "21", "true"), ("www", "80", "true"), ("ssh", "22", "false"),
                         ("winbox", "8291", "false"), ("api", "8728", "true"), ("api-ssl", "8729", "false")]],
        "/ip/firewall/filter": defconf_fw,
        "/ip/dns": [{"allow-remote-requests": "true"}],
        "/ip/route": [{"dst-address": "0.0.0.0/0", "gateway": "pppoe-out1", "immediate-gw": "pppoe-out1",
                       "active": "true"}],
        "/interface/pppoe-client": [{"name": "pppoe-out1", "running": "true", "disabled": "false"}],
        "/interface/list/member": [{"interface": "bridge", "list": "LAN"}, {"interface": "pppoe-out1", "list": "WAN"}],
        "/user": [{"name": "quantri", "group": "full", "disabled": "false"}],
        "/snmp": [{"enabled": "false"}],
        "/ip/neighbor/discovery-settings": [{"discover-interface-list": "LAN"}],
        "/tool/mac-server": [{"allowed-interface-list": "LAN"}],
        "/tool/mac-server/mac-winbox": [{"allowed-interface-list": "LAN"}],
        "/ip/upnp": [{"enabled": "false"}],
        "/certificate": [{"name": "rospatrol-api", "invalid-after": "2035-12-01 10:00:00", "private-key": "true"}],
    }
    if name == "moc-q9":  # 2 WAN, rule drop chỉ gắn pppoe-out1, còn user admin, www bật
        inp["/interface/pppoe-client"].append({"name": "pppoe-out2", "running": "true", "disabled": "false"})
        inp["/ip/firewall/filter"] = [
            _fw("input", "accept", connection_state="established,related"),
            _fw("input", "accept", src_address_list="RosPatrol", protocol="tcp", dst_port="8729"),
            _fw("input", "drop", in_interface="pppoe-out1"),
            _fw("forward", "drop", connection_state="new", connection_nat_state="!dstnat", in_interface="pppoe-out1"),
        ]
        inp["/user"].append({"name": "admin", "group": "full", "disabled": "false"})
        inp["/ip/service"][2]["disabled"] = "false"
    elif name == "nha-ba-ngoai":  # RouterOS v6 cũ, không firewall, Wi-Fi WPA, UPnP, SNMP public
        inp["/ip/firewall/filter"] = []
        inp["/ip/service"] = [{"name": n, "port": p, "disabled": "false"} for n, p in
                              [("telnet", "23"), ("ftp", "21"), ("www", "80"), ("ssh", "22"), ("winbox", "8291"),
                               ("api", "8728"), ("api-ssl", "8729")]]
        inp["/user"] = [{"name": "admin", "group": "full", "disabled": "false"}]
        inp["/ip/upnp"] = [{"enabled": "true"}]
        inp["/snmp"] = [{"enabled": "true"}]
        inp["/snmp/community"] = [{"name": "public", "addresses": "0.0.0.0/0", "write-access": "false",
                                   "disabled": "false"}]
        inp["/interface/wireless"] = [{"name": "wlan1", "disabled": "false", "security-profile": "default"}]
        inp["/interface/wireless/security-profiles"] = [
            {"name": "default", "mode": "dynamic-keys", "authentication-types": "wpa-psk,wpa2-psk",
             "unicast-ciphers": "tkip,aes-ccm"}]
        inp["/tool/mac-server"] = [{"allowed-interface-list": "all"}]
        inp["/ip/neighbor/discovery-settings"] = [{"discover-interface-list": "all"}]
        inp.pop("/certificate")
    elif name == "anphat-kho":  # chứng chỉ API-SSL sắp hết hạn, bật bandwidth-test
        inp["/certificate"] = [{"name": "api-cert", "invalid-after": time.strftime(
            "%Y-%m-%d %H:%M:%S", time.localtime(time.time() + 12 * 86400)), "private-key": "true"}]
        inp["/tool/bandwidth-server"] = [{"enabled": "true", "authenticate": "false"}]
    return inp


def config_rows(router, group=1):
    """Cấu hình giả cho báo đổi cấu hình (configwatch). Lấy từ cấu hình quét bảo mật, thêm vài bảng."""
    inp = secscan_inputs(router)
    raw = {k: inp[k] for k in ("/ip/firewall/filter", "/ip/service", "/user", "/ip/upnp", "/snmp") if k in inp}
    raw["/ip/firewall/nat"] = [_fw("srcnat", "masquerade", out_interface="pppoe-out1"),
                               _fw("dstnat", "dst-nat", protocol="tcp", dst_port="8000", to_addresses="192.168.1.200",
                                   to_ports="8000", in_interface="pppoe-out1")]
    raw["/system/scheduler"] = [{"name": "ddns-update", "on-event": "/ip cloud force-update", "interval": "1h",
                                 "disabled": "false"}]
    raw["/user/group"] = [{"name": "full", "policy": "local,telnet,ssh,ftp,reboot,read,write,policy,test,winbox"},
                          {"name": "rospatrol", "policy": "api,read,test"}]
    if group >= 2:
        raw["/ip/address"] = [{"address": "192.168.1.1/24", "interface": "bridge", "disabled": "false"}]
        raw["/ip/dns"] = [{"servers": "8.8.8.8,1.1.1.1", "allow-remote-requests": "true"}]
        raw["/system/identity"] = [{"name": router["name"]}]
        raw["/interface"] = [{"name": n, "type": t, "disabled": "false"} for n, t in
                             (("ether1", "ether"), ("bridge", "bridge"), ("pppoe-out1", "pppoe-out"))]
    return raw
