"""Đọc số liệu NAS qua SNMP v2c.

Phần chung (HOST-RESOURCES, UCD-SNMP, IF-MIB) chạy được với mọi NAS Linux:
Synology DSM, TrueNAS, OpenMediaVault, ZimaOS... Phần riêng Synology
(SYNOLOGY-SYSTEM/DISK/RAID-MIB, nhánh 1.3.6.1.4.1.6574) cho thêm nhiệt độ,
tình trạng từng ổ, RAID, quạt, nguồn và bản DSM."""
import re
import socket
import time

from snmp import SNMP, SNMPError, num, table, text

# ---------- OID ----------
SYS_DESCR = "1.3.6.1.2.1.1.1.0"
SYS_UPTIME = "1.3.6.1.2.1.1.3.0"
SYS_NAME = "1.3.6.1.2.1.1.5.0"
HR_UPTIME = "1.3.6.1.2.1.25.1.1.0"
HR_STORAGE = "1.3.6.1.2.1.25.2.3.1"
HR_PROC_LOAD = "1.3.6.1.2.1.25.3.3.1.2"
UCD = "1.3.6.1.4.1.2021"
MEM = {"total": UCD + ".4.5.0", "avail": UCD + ".4.6.0", "buffer": UCD + ".4.14.0", "cached": UCD + ".4.15.0"}
LOAD = [UCD + ".10.1.3.1", UCD + ".10.1.3.2", UCD + ".10.1.3.3"]
CPU_RAW = {k: f"{UCD}.11.{n}.0" for k, n in
           (("user", 50), ("nice", 51), ("system", 52), ("idle", 53), ("wait", 54), ("kernel", 55),
            ("irq", 56), ("softirq", 61))}
IF_NAME = "1.3.6.1.2.1.31.1.1.1.1"
IF_IN = "1.3.6.1.2.1.31.1.1.1.6"
IF_OUT = "1.3.6.1.2.1.31.1.1.1.10"
IF_OPER = "1.3.6.1.2.1.2.2.1.8"

SYNO = "1.3.6.1.4.1.6574"
SYNO_SYS = {
    "sys_status": SYNO + ".1.1.0", "temp": SYNO + ".1.2.0", "power": SYNO + ".1.3.1.0",
    "fan_sys": SYNO + ".1.4.1.0", "fan_cpu": SYNO + ".1.4.2.0", "model": SYNO + ".1.5.1.0",
    "serial": SYNO + ".1.5.2.0", "dsm": SYNO + ".1.5.3.0", "upgrade": SYNO + ".1.5.4.0",
}
SYNO_DISK = SYNO + ".2.1.1"
SYNO_RAID = SYNO + ".3.1.1"

DISK_STATUS = {1: "Bình thường", 2: "Đã khởi tạo", 3: "Chưa khởi tạo", 4: "Hỏng phân vùng hệ thống", 5: "Hỏng"}
DISK_HEALTH = {1: "Tốt", 2: "Cảnh báo", 3: "Nghiêm trọng", 4: "Sắp hỏng"}
RAID_STATUS = {
    1: "Bình thường", 2: "Đang sửa", 3: "Đang chuyển đổi", 4: "Đang mở rộng", 5: "Đang xoá", 6: "Đang tạo",
    7: "Đang đồng bộ", 8: "Đang kiểm tra parity", 9: "Đang ráp", 10: "Đang huỷ", 11: "Suy giảm (degraded)",
    12: "Hỏng (crashed)", 13: "Đang data scrubbing", 14: "Đang triển khai", 15: "Đang gỡ triển khai",
    16: "Gắn cache", 17: "Gỡ cache", 18: "Mở rộng dở (SHR)", 19: "Chuyển SHR sang pool", 20: "Chuyển SHR1 sang SHR2",
    21: "Không rõ",
}
RAID_BAD = (11, 12)
RAID_BUSY = (2, 3, 4, 6, 7, 8, 9, 13, 18, 19, 20)

FIXED_DISK = "1.3.6.1.2.1.25.2.1.4"
RAM_TYPE = "1.3.6.1.2.1.25.2.1.2"
_SKIP_MOUNT = re.compile(r"^/(dev|sys|proc|run|boot|snap|var/lib/docker|tmp)(/|$)|@|/docker/|overlay")
_SKIP_IF = re.compile(r"^(lo|docker|veth|br-|tun|tap|sit|tailscale|wg|ip6|gre|dummy|virbr|vnet|zt)", re.I)

# bộ đệm cho số đếm lần đọc trước (tính tốc độ mạng và CPU)
_prev = {}


def forget(nid):
    _prev.pop(nid, None)


def _u32(v):
    v = int(v or 0)
    return v + (1 << 32) if v < 0 else v


def _cpu(raw, prev):
    if not raw or not prev:
        return None
    d = {k: raw[k] - prev.get(k, raw[k]) for k in raw}
    if any(v < 0 for v in d.values()):  # bộ đếm quay vòng / NAS khởi động lại
        return None
    total = sum(d.values())
    if total <= 0:
        return None
    return round(100 * (total - d.get("idle", 0) - d.get("wait", 0)) / total, 1)


def _rate(cur, old, dt):
    if old is None or dt <= 0 or cur < old:
        return None
    return (cur - old) * 8 / dt


def _pick_agg(ifs):
    """Chọn cổng để cộng băng thông tổng, tránh đếm 2 lần cổng con của bond/bridge OVS."""
    up = [i for i in ifs if i["up"] and not _SKIP_IF.match(i["name"])]
    bonds = [i for i in up if i["name"].startswith(("bond", "ovs_bond"))]
    if bonds:
        return bonds
    ovs = [i for i in up if i["name"].startswith("ovs_eth")]
    if ovs:
        return ovs
    return [i for i in up if not i["name"].startswith(("br", "ovs_system"))]


def poll_nas(nas, timeout=2.0):
    now = time.time()
    t0 = time.time()
    nid = nas["id"]
    try:
        with SNMP(nas["host"], nas.get("community") or "public", nas.get("port") or 161, timeout=timeout) as s:
            scal = s.get([SYS_DESCR, SYS_NAME, SYS_UPTIME, HR_UPTIME, *MEM.values(), *LOAD, *CPU_RAW.values()])
            if not scal:
                return {"ok": False, "ts": now, "error": "NAS trả lời nhưng không có số liệu (community chỉ được xem một phần?)"}
            latency = round((time.time() - t0) * 1000)
            syno = s.get(list(SYNO_SYS.values()))
            procs = s.walk(HR_PROC_LOAD)
            storage = table(s.walk(HR_STORAGE), HR_STORAGE)
            names = dict(s.walk(IF_NAME))
            ins = dict(s.walk(IF_IN))
            outs = dict(s.walk(IF_OUT))
            opers = dict(s.walk(IF_OPER))
            disks = table(s.walk(SYNO_DISK), SYNO_DISK) if syno else {}
            raids = table(s.walk(SYNO_RAID), SYNO_RAID) if syno else {}
    except (OSError, SNMPError) as e:
        return {"ok": False, "ts": now, "error": _err_text(e)}

    out = {"ok": True, "ts": now, "latency_ms": latency, "vendor": "synology" if syno else "generic"}
    out["sys_name"] = text(scal.get(SYS_NAME))
    descr = text(scal.get(SYS_DESCR))
    out["descr"] = descr[:160]
    up = scal.get(HR_UPTIME) or scal.get(SYS_UPTIME)
    out["uptime_s"] = int(up / 100) if up is not None else None

    # CPU: ưu tiên bộ đếm thô của UCD (chính xác theo chu kỳ đọc), lần đầu thì lấy hrProcessorLoad
    raw = {k: int(scal[o]) for k, o in CPU_RAW.items() if o in scal}
    prev = _prev.get(nid) or {}
    cpu = _cpu(raw, prev.get("cpu")) if len(raw) >= 4 else None
    loads = [num(v) for _o, v in procs if num(v) is not None]
    if cpu is None and loads:
        cpu = round(sum(loads) / len(loads), 1)
    out["cpu"] = cpu
    out["cpu_count"] = len(loads) or None
    la = [num(scal.get(o)) for o in LOAD]
    out["load"] = la if any(v is not None for v in la) else None

    # RAM: như Synology tính (trừ buffer + cache)
    mt = num(scal.get(MEM["total"]))
    if mt:
        avail = num(scal.get(MEM["avail"])) or 0
        used = mt - avail - (num(scal.get(MEM["buffer"])) or 0) - (num(scal.get(MEM["cached"])) or 0)
        out["mem_total"], out["mem_used"] = mt * 1024, max(0, used) * 1024
    else:
        for row in storage.values():
            if str(row.get(2)) == RAM_TYPE:
                unit = _u32(row.get(4)) or 1
                out["mem_total"], out["mem_used"] = _u32(row.get(5)) * unit, _u32(row.get(6)) * unit
                break

    # dung lượng
    vols = []
    for row in storage.values():
        if str(row.get(2)) != FIXED_DISK:
            continue
        path = text(row.get(3))
        if syno and not re.match(r"^/volume\d+$", path):
            continue
        if not syno and (not path.startswith("/") or _SKIP_MOUNT.search(path)):
            continue
        unit = _u32(row.get(4)) or 1
        total, used = _u32(row.get(5)) * unit, _u32(row.get(6)) * unit
        if total <= 0:
            continue
        vols.append({"name": path.strip("/") if syno else path, "total": total, "used": min(used, total)})

    raid_list = []
    for idx in sorted(raids, key=lambda k: int(k.split(".")[0])):
        r = raids[idx]
        st = int(r.get(3) or 0)
        total = int(r.get(5) or 0)
        free = int(r.get(4) or 0)
        raid_list.append({"name": text(r.get(2)), "status": st, "status_text": RAID_STATUS.get(st, str(st)),
                          "total": total or None, "free": free if total else None})
    # Synology: dung lượng "Volume N" trong bảng RAID là Counter64, chính xác hơn hrStorage (Integer32 dễ tràn)
    syno_vols = [r for r in raid_list if r["name"].lower().startswith("volume") and r["total"]]
    if syno_vols:
        vols = [{"name": r["name"].lower().replace(" ", ""), "total": r["total"],
                 "used": max(0, r["total"] - r["free"])} for r in syno_vols]
    vols.sort(key=lambda v: _natural(v["name"]))
    out["volumes"] = vols
    out["vol_pct"] = max((v["used"] * 100 / v["total"] for v in vols), default=None)
    out["raids"] = raid_list

    disk_list = []
    for idx in sorted(disks, key=lambda k: int(k.split(".")[0])):
        d = disks[idx]
        disk_list.append({
            "id": text(d.get(2)) or f"Disk {idx}", "name": text(d.get(12)), "model": text(d.get(3)),
            "type": text(d.get(4)), "status": int(d.get(5) or 0), "temp": num(d.get(6)), "role": text(d.get(7)),
            "bad_sectors": int(d[9]) if d.get(9) is not None else None,
            "remain_life": int(d[11]) if d.get(11) not in (None, -1) else None,
            "health": int(d[13]) if d.get(13) is not None else None,
        })
    for d in disk_list:
        d["status_text"] = DISK_STATUS.get(d["status"], str(d["status"]))
        d["health_text"] = DISK_HEALTH.get(d["health"]) if d["health"] else None
    out["disks"] = disk_list
    temps = [d["temp"] for d in disk_list if d["temp"]]
    out["disk_temp_max"] = max(temps) if temps else None

    if syno:
        g = {k: syno.get(o) for k, o in SYNO_SYS.items()}
        out["model"] = text(g["model"]) or None
        out["serial"] = text(g["serial"]) or None
        out["os"] = text(g["dsm"]) or None
        out["temp"] = num(g["temp"])
        out["sys_status"] = int(g["sys_status"]) if g["sys_status"] is not None else None
        out["power_ok"] = None if g["power"] is None else int(g["power"]) == 1
        out["fan_sys_ok"] = None if g["fan_sys"] is None else int(g["fan_sys"]) == 1
        out["fan_cpu_ok"] = None if g["fan_cpu"] is None else int(g["fan_cpu"]) == 1
        out["upgrade"] = None if g["upgrade"] is None else int(g["upgrade"]) == 1
    else:
        out["model"] = None
        out["os"] = descr.split(" #")[0][:60] or None
        out["temp"] = None

    # mạng
    dt = now - prev.get("ts", now)
    counters = {}
    ifs = []
    for oid, name in names.items():
        idx = oid.rsplit(".", 1)[1]
        rx, tx = ins.get(f"{IF_IN}.{idx}"), outs.get(f"{IF_OUT}.{idx}")
        if rx is None or tx is None:
            continue
        counters[idx] = (rx, tx)
        old = (prev.get("if") or {}).get(idx)
        ifs.append({"name": text(name), "up": opers.get(f"{IF_OPER}.{idx}") == 1,
                    "rx_bps": _rate(rx, old[0] if old else None, dt), "tx_bps": _rate(tx, old[1] if old else None, dt)})
    agg = _pick_agg(ifs)
    rxs = [i["rx_bps"] for i in agg if i["rx_bps"] is not None]
    txs = [i["tx_bps"] for i in agg if i["tx_bps"] is not None]
    out["rx_bps"] = sum(rxs) if rxs else None
    out["tx_bps"] = sum(txs) if txs else None
    for i in ifs:
        i["agg"] = i in agg
    out["interfaces"] = sorted([i for i in ifs if not _SKIP_IF.match(i["name"])], key=lambda i: _natural(i["name"]))
    _prev[nid] = {"ts": now, "if": counters, "cpu": raw}
    return out


def _natural(s):
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", s.lower())]


def _err_text(e):
    if isinstance(e, TimeoutError) or isinstance(e, OSError) and "timed out" in str(e):
        return str(e) if "SNMP" in str(e) else "hết thời gian chờ (NAS không trả lời SNMP)"
    if isinstance(e, socket.gaierror):
        return "không phân giải được tên NAS"
    if isinstance(e, ConnectionRefusedError):
        return "NAS từ chối UDP 161 (chưa bật SNMP)"
    return str(e)
