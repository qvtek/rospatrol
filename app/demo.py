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
