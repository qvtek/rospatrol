"""Báo cáo tháng cho từng khách: trang HTML khổ A4, bấm In → Lưu PDF trong Chrome.

Đọc số liệu đã tổng hợp sẵn, không đọc mẫu chi tiết:
- bảng `daily` (rollup.py): % online, số lần rớt, thời gian mất, CPU/RAM/nhiệt, băng thông, client...
- bảng `daily_parts` (parts.py): từng cổng, từng AP/radio/SSID, ổ, IP công cộng, firmware, theo giờ
- bảng `events`: sự cố trong tháng (giữ 90 ngày)
"""
import html
import math
import re
import json
import time
from datetime import date, datetime, timedelta

import rollup
import suggest

DOW = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]


# ---------- tiện ích ----------
def esc(s):
    return html.escape(str(s if s is not None else ""))


def month_bounds(month):
    y, m = map(int, month.split("-"))
    d0 = date(y, m, 1)
    d1 = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return d0, d1


def prev_month(month):
    d0, _ = month_bounds(month)
    p = d0 - timedelta(days=1)
    return f"{p.year}-{p.month:02d}"


def days_of(d0, d1):
    out, d = [], d0
    while d <= d1:
        out.append(d.strftime("%Y-%m-%d"))
        d += timedelta(days=1)
    return out


def fmt_bytes(b):
    b = float(b or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1000 or unit == "TB":
            return f"{b:.0f} {unit}" if unit in ("B", "KB") else f"{b:.1f} {unit}".replace(".", ",")
        b /= 1000
    return f"{b:.1f} TB"


def fmt_bps(v):
    if v is None:
        return "–"
    v = float(v)
    if v >= 1e9:
        return f"{v / 1e9:.2f} Gbps".replace(".", ",")
    if v >= 1e6:
        return f"{v / 1e6:.1f} Mbps".replace(".", ",")
    return f"{v / 1e3:.0f} Kbps"


def fmt_dur(sec):
    sec = int(sec or 0)
    if sec <= 0:
        return "0"
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    if d:
        return f"{d} ngày {h} giờ"
    if h:
        return f"{h} giờ {m} phút"
    if m:
        return f"{m} phút"
    return f"{s} giây"


def fmt_pct(v, nd=2):
    if v is None:
        return "–"
    s = f"{v:.{nd}f}"
    if "." in s:  # chỉ bỏ số 0 sau dấu phẩy, không thì 90 thành "9"
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",") + "%"


MIN_PREV_DAYS = 20   # tháng trước có số liệu ít hơn chừng này ngày thì không so dung lượng, client (vd. tháng đầu cài)

BUSY_SINCE = "2026-12-03"   # ngày bắt đầu đếm thời gian nghẽn (busy_s) trong radio: — bản 0.4.11


def fmt_day(s):
    """'2026-12-05' → '05/12'."""
    return "/".join(reversed(str(s).split("-")[1:]))


def fmt_up(v):
    """% online: đúng 100 mới ghi 100%, còn lại cắt (không làm tròn lên) 1 số lẻ: 99,8%."""
    if v is None:
        return "–"
    if v >= 99.99995:
        return "100%"
    return f"{math.floor(v * 10) / 10:.1f}".replace(".0", "").replace(".", ",") + "%"


def num(v, nd=0):
    if v is None:
        return "–"
    s = f"{v:,.{nd}f}".replace(",", " ").replace(".", ",").replace(" ", ".")
    return s


def avg_stat(s):
    return s[0] / s[1] if s and s[1] else None


def merge_stat(acc, s):
    """Gộp thống kê [tổng, số lần, max, min] của nhiều ngày."""
    if not s:
        return acc
    if not acc:
        return list(s)
    return [acc[0] + s[0], acc[1] + s[1], max(acc[2], s[2]), min(acc[3], s[3])]


def wavg(rows, key, wkey="samples"):
    tot = w = 0
    for r in rows:
        v = r.get(key)
        if v is not None:
            tot += v * (r.get(wkey) or 1)
            w += r.get(wkey) or 1
    return tot / w if w else None


def vmax(rows, key):
    vs = [r.get(key) for r in rows if r.get(key) is not None]
    return max(vs) if vs else None


def ex(rows, key):
    return [r["extra"].get(key) for r in rows if (r.get("extra") or {}).get(key) is not None]


# ---------- tổng hợp ----------
def summarize_daily(rows):
    if not rows:
        return None
    samples = sum(r["samples"] or 0 for r in rows)
    online = sum(r["online"] or 0 for r in rows)
    return {
        "days": len(rows), "samples": samples,
        "uptime": online * 100 / samples if samples else None,
        "outages": sum(r["outages"] or 0 for r in rows),
        "down_s": sum(r["down_s"] or 0 for r in rows),
        "longest": max((r["longest_down_s"] or 0) for r in rows),
        "cpu_avg": wavg(rows, "cpu_avg"), "cpu_max": vmax(rows, "cpu_max"),
        "mem_avg": wavg(rows, "mem_avg"), "mem_max": vmax(rows, "mem_max"),
        "temp_avg": wavg(rows, "temp_avg"), "temp_max": vmax(rows, "temp_max"),
        "rx_max": vmax(rows, "rx_max"), "tx_max": vmax(rows, "tx_max"),
        "rx_bytes": sum(r["rx_bytes"] or 0 for r in rows), "tx_bytes": sum(r["tx_bytes"] or 0 for r in rows),
    }


def parts_by(rows):
    """[(day, part, data)] -> {part: [(day, data)]}"""
    out = {}
    for r in rows:
        out.setdefault(r["part"], []).append((r["day"], r["data"]))
    for v in out.values():
        v.sort(key=lambda x: x[0])
    return out


def hours_profile(day_parts, key):
    """Trung bình theo giờ trong ngày, gộp mọi ngày: {giờ: trung bình}."""
    acc = {}
    for _day, d in day_parts:
        for h, m in d.items():
            if key in m:
                acc[int(h)] = merge_stat(acc.get(int(h)), m[key])
    return {h: avg_stat(s) for h, s in acc.items()}


def peak_hours(profile, n=3):
    top = sorted(((v, h) for h, v in profile.items() if v is not None), reverse=True)[:n]
    return sorted(h for _v, h in top)


def hours_text(hs):
    if not hs:
        return "–"
    # gộp giờ liền nhau thành khoảng
    out, start, prev = [], hs[0], hs[0]
    for h in hs[1:] + [None]:
        if h is not None and h == prev + 1:
            prev = h
            continue
        out.append(f"{start}–{prev + 1} giờ" if prev > start else f"{start}–{start + 1} giờ")
        if h is not None:
            start = prev = h
    return ", ".join(out)


def iface_month(day_parts):
    n = up = ld = rxb = txb = 0
    rx = tx = None
    meta = {}
    for _day, d in day_parts:
        n += d.get("n", 0)
        up += d.get("up", 0)
        ld += d.get("link_downs", 0)
        rxb += d.get("rx_bytes", 0)
        txb += d.get("tx_bytes", 0)
        rx = merge_stat(rx, d.get("rx"))
        tx = merge_stat(tx, d.get("tx"))
        for k in ("type", "comment"):
            if d.get(k):
                meta[k] = d[k]
    return {"n": n, "days": len(day_parts), "up_pct": up * 100 / n if n else None, "link_downs": ld,
            "rx_bytes": rxb, "tx_bytes": txb,
            "rx_max": rx[2] if rx else None, "tx_max": tx[2] if tx else None, **meta}


def first_last(day_parts, key):
    first = last = None
    for _day, d in day_parts:
        if first is None and d.get(key + "_first") is not None:
            first = d[key + "_first"]
        if d.get(key) is not None:
            last = d[key]
    return first, last


def peak_of(state_days=None, key=None, hours_days=None, hkey=None, rows=None, rkey=None, extra=False):
    """Giá trị cao nhất trong tháng kèm lúc nào. Gom ứng viên từ cả 3 nguồn rồi lấy số lớn nhất:
    - pk (giờ:phút chính xác, có từ 0.4.2, có thể chỉ phủ một phần ngày),
    - _hours (theo giờ), - bảng daily (theo ngày).
    Bằng nhau thì chọn nguồn có thời điểm chính xác hơn. Trả về (giá trị, (loại, ...)) hoặc None."""
    cands = []  # (giá trị, độ chính xác, thời điểm)
    for day, d in state_days or []:
        pk = (d.get("pk") or {}).get(key)
        if pk:
            cands.append((pk[0], 3, ("ts", pk[1])))
        # thống kê cả ngày của chính phần đó (từng AP, radio, ổ…): bù cho lúc trong ngày chưa có pk
        st = d.get(key)
        if isinstance(st, list) and len(st) >= 3 and st[2] is not None:
            cands.append((st[2], 1, ("day", day)))
    for day, d in hours_days or []:
        for h, m in d.items():
            st = m.get(hkey)
            if st and st[2] is not None:
                cands.append((st[2], 2, ("hour", day, int(h))))
    for r in rows or []:
        v = (r.get("extra") or {}).get(rkey) if extra else r.get(rkey)
        if v is not None:
            cands.append((v, 1, ("day", r["day"])))
    if not cands:
        return None
    top = max(c[0] for c in cands)
    # sai số làm tròn giữa các nguồn (daily làm tròn 2 số lẻ): coi như bằng nhau
    best = max((c for c in cands if c[0] >= top - max(0.01, abs(top) * 1e-4)), key=lambda c: (c[1], c[0]))
    return (top, best[2])


def fmt_when(w, tz):
    if not w:
        return ""
    if w[0] == "ts":
        return datetime.fromtimestamp(w[1], tz).strftime("%H:%M ngày %d/%m")
    if w[0] == "hour":
        return f"khoảng {w[2]} giờ ngày {w[1][8:]}/{w[1][5:7]}"
    return f"ngày {w[1][8:]}/{w[1][5:7]}"


def is_port(i):
    """Cổng vật lý (cắm dây / radio), bỏ cổng ảo như bridge, vlan, pppoe, wireguard."""
    t = str(i.get("type") or "").lower()
    n = str(i.get("name") or "").lower()
    if t:
        return t in ("ether", "sfp", "sfp-sfpplus", "sfpplus", "sfp28", "qsfp", "combo", "wlan", "wifi", "wifiwave2",
                     "wireless", "cap")
    return not n.startswith(("bridge", "br-", "vlan", "pppoe", "wg", "lo", "bond", "docker", "veth", "tun", "eoip",
                             "l2tp", "ovpn", "sstp", "gre", "ipip"))


# ---------- biểu đồ SVG (không cần JS, in ra PDF vẫn nét) ----------
def svg_bars(days, series, height=120, unit=fmt_bytes, labels=None):
    """series: [(tên, màu, {day: giá trị})] vẽ cột cạnh nhau theo ngày."""
    W, H, L, B, T = 680, height, 52, 18, 8
    vmax_ = max([v for _n, _c, s in series for v in s.values() if v] or [1])
    n = len(days)
    bw = (W - L) / n
    k = len(series)
    out = [f'<svg viewBox="0 {-T} {W} {H + B + T}" class="chart" xmlns="http://www.w3.org/2000/svg">']
    for i in range(4):
        y = H - H * i / 3
        out.append(f'<line x1="{L}" x2="{W}" y1="{y:.1f}" y2="{y:.1f}" class="grid"/>')
        out.append(f'<text x="{L - 4}" y="{y + 3:.1f}" class="ax" text-anchor="end">{esc(unit(vmax_ * i / 3))}</text>')
    for i, d in enumerate(days):
        x0 = L + i * bw
        for j, (_name, color, s) in enumerate(series):
            v = s.get(d) or 0
            h = H * v / vmax_
            w = max(1.0, (bw - 2) / k)
            out.append(f'<rect x="{x0 + 1 + j * w:.1f}" y="{H - h:.1f}" width="{w - 0.5:.1f}" height="{h:.1f}" '
                       f'fill="{color}" rx="1"/>')
        if n <= 31 and (i % (1 if n <= 16 else 2) == 0):
            out.append(f'<text x="{x0 + bw / 2:.1f}" y="{H + 13}" class="ax" text-anchor="middle">'
                       f'{esc(labels[i] if labels else d[8:])}</text>')
    out.append("</svg>")
    return "".join(out)


def legend(items):
    return '<div class="legend">' + "".join(
        f'<span><i style="background:{c}"></i>{esc(n)}</span>' for n, c in items) + "</div>"


C_RX, C_TX, C_CPU, C_CL = "#2f7de1", "#d0741c", "#6a4ce2", "#2f7de1"


FMT = {"is_port": lambda i: is_port(i), "dur": lambda v: fmt_dur(v), "up": lambda v: fmt_up(v), "pct": lambda v, nd=2: fmt_pct(v, nd), "num": lambda v, nd=0: num(v, nd),
       "when": lambda w, tz: fmt_when(w, tz), "bytes": lambda v: fmt_bytes(v)}


# ---------- dựng báo cáo ----------
def ros_min(store):
    """Mốc RouterOS tối thiểu cho từng dòng anh Quyên nhập ở Cài đặt: {"6": "6.49.23", "7": "7.16"}."""
    try:
        v = json.loads(store.meta("ros_min") or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def build(store, partlog, cid, month, tz, poll_interval, tech, company=None):
    cust = store.customer(cid)
    if not cust:
        raise ValueError("không có khách này")
    d0, d1 = month_bounds(month)
    today = datetime.now(tz).date()
    d1x = min(d1, today)
    days = days_of(d0, d1)
    f0, f1 = d0.strftime("%Y-%m-%d"), d1.strftime("%Y-%m-%d")
    pm = prev_month(month)
    p0, p1 = (x.strftime("%Y-%m-%d") for x in month_bounds(pm))
    partlog.flush(force=True)

    routers = [r for r in store.routers() if r.get("customer_id") == cid and r["enabled"]]
    snmp = [n for n in store.nas_list() if n.get("customer_id") == cid and n["enabled"]]
    nas = [n for n in snmp if (n.get("kind") or "nas") == "nas"]
    aps = [n for n in snmp if n.get("kind") == "ap"]

    def daily(kind, did, a=f0, b=f1):
        return rollup.query(store, kind, did, a, b)

    def parts(kind, did):
        return parts_by(partlog.query(kind, did, f0, f1))

    def prev_ifs(kind, did):
        """Tổng dữ liệu từng cổng tháng trước: {tên cổng: byte nhận + gửi}."""
        out = {}
        for name, dp in parts_by(partlog.query(kind, did, p0, p1)).items():
            if name.startswith("if:"):
                m = iface_month(dp)
                if m["days"] < MIN_PREV_DAYS:
                    continue
                # tính theo trung bình mỗi ngày, để tháng đang chạy dở vẫn so được với tháng trước đủ ngày
                out[name[3:]] = (m["rx_bytes"] + m["tx_bytes"]) / max(1, m["days"])
        return out

    rep = {"cust": cust, "month": month, "d0": d0, "d1": d1, "d1x": d1x, "days": days, "tech": tech, "tz": tz,
           "company": company or {},
           "routers": [], "nas": [], "aps": [], "partial": d1x < d1, "generated": datetime.now(tz),
           "ros_min": ros_min(store)}

    # ----- router -----
    for r in routers:
        rows = daily("router", r["id"])
        s = summarize_daily(rows)
        prev = summarize_daily(daily("router", r["id"], p0, p1))
        pp = parts("router", r["id"])
        state = pp.get("_state", [])
        ver = first_last(state, "version")
        fw = first_last(state, "firmware")
        last_state = state[-1][1] if state else {}
        ifs = []
        for name, dp in pp.items():
            if name.startswith("if:"):
                m = iface_month(dp)
                m["name"] = name[3:]
                ifs.append(m)
        ifs.sort(key=lambda x: -(x["rx_bytes"] + x["tx_bytes"]))
        pv = prev_ifs("router", r["id"])
        for i in ifs:
            i["prev_bytes"] = pv.get(i["name"]) if pv else None
            i["has_prev"] = bool(pv)
        # WAN: mọi cổng PPPoE có dùng (router 2 WAN cộng cả 2), không có PPPoE thì lấy số của bảng daily
        wan_ifs = [i for i in ifs if str(i.get("type", "")).startswith("pppoe") and (i["up_pct"] or 0) > 0]
        hours = pp.get("_hours", [])
        prof = hours_profile(hours, "rx")
        pk = {
            "cpu": peak_of(state, "cpu", hours, "cpu", rows, "cpu_max"),
            "mem": peak_of(state, "mem", hours, "mem", rows, "mem_max"),
            "temp": peak_of(state, "temp", hours, "temp", rows, "temp_max"),
            "dhcp": peak_of(state, "dhcp", hours, "dhcp", rows, "dhcp_max", extra=True),
            "wifi": peak_of(state, "wifi", hours, "wifi", rows, "wifi_max", extra=True),
            "rx": peak_of(state, "rx", hours, "rx", rows, "rx_max"),
            "tx": peak_of(state, "tx", hours, "tx", rows, "tx_max"),
        }
        targets = []
        for t in store.targets(r["id"]):
            trows = daily("target", t["id"])
            ts = summarize_daily(trows)
            if ts:
                targets.append({"t": t, "s": ts, "rtt": _avg(ex(trows, "rtt_avg")), "loss": _avg(ex(trows, "loss_avg"))})
        rep["routers"].append({
            "r": r, "s": s, "prev": prev, "rows": {x["day"]: x for x in rows},
            "dhcp_avg": _avg(ex(rows, "dhcp_avg")), "dhcp_max": _max(ex(rows, "dhcp_max")),
            "wifi_avg": _avg(ex(rows, "wifi_avg")), "wifi_max": _max(ex(rows, "wifi_max")),
            "lat_avg": _avg(ex(rows, "latency_avg")),
            "version": ver, "firmware": fw, "fw_upgrade": last_state.get("fw_upgrade"),
            "model": last_state.get("model") or "", "serial": last_state.get("serial") or "",
            "dns": last_state.get("dns_name") or "", "ip": last_state.get("public_ip") or "",
            "ip_changes": sum(d.get("ip_changes", 0) for _x, d in state),
            "ips": sorted({ip for _x, d in state for ip in d.get("public_ips", [])}),
            "reboots": sum(d.get("reboots", 0) for _x, d in state),
            "ifs": ifs, "wan_ifs": wan_ifs, "peak": peak_hours(prof), "prof": prof, "targets": targets, "pk": pk,
            "secscan": store.secscan(r["id"], month),
        })

    # ----- NAS -----
    for n in nas:
        rows = daily("nas", n["id"])
        pp = parts("nas", n["id"])
        state = pp.get("_state", [])
        last_state = state[-1][1] if state else {}
        disks = []
        for name, dp in pp.items():
            if name.startswith("disk:"):
                t = None
                bad = 0
                dpk = peak_of(dp, "temp")
                for _x, d in dp:
                    t = merge_stat(t, d.get("temp"))
                    bad += d.get("bad", 0)
                bs = first_last(dp, "bad_sectors")
                last = dp[-1][1]
                disks.append({"id": name[5:], "name": last.get("name") or name[5:], "model": last.get("model"),
                              "temp_avg": avg_stat(t), "temp_max": t[2] if t else None,
                              "bad_first": bs[0], "bad_last": bs[1], "health": last.get("health"),
                              "status": last.get("status"), "warn": bad, "pk": dpk})
        disks.sort(key=lambda x: x["name"])
        vols = []
        for name, dp in pp.items():
            if name.startswith("vol:"):
                used = first_last(dp, "used")
                total = dp[-1][1].get("total")
                ndays = max(1, len(dp) - 1)
                grow = (used[1] - used[0]) if None not in used else None
                per_day = grow / ndays if grow and len(dp) > 1 else None
                full_in = (total - used[1]) / per_day if per_day and per_day > 0 and total else None
                vols.append({"name": name[4:], "total": total, "used0": used[0], "used1": used[1], "grow": grow,
                             "full_in": full_in, "prev_grow": None})
        # tháng trước volume tăng bao nhiêu, để so với tháng này
        for name, dp in parts_by(partlog.query("nas", n["id"], p0, p1)).items():
            if name.startswith("vol:"):
                u = first_last(dp, "used")
                for v in vols:
                    if v["name"] == name[4:] and None not in u:
                        v["prev_grow"] = u[1] - u[0]
        raids = []
        for name, dp in pp.items():
            if name.startswith("raid:"):
                st = first_last(dp, "status")
                raids.append({"name": name[5:], "status": st[1], "bad": sum(d.get("bad", 0) for _x, d in dp)})
        rep["nas"].append({
            "n": n, "s": summarize_daily(rows), "prev": summarize_daily(daily("nas", n["id"], p0, p1)),
            "rows": {x["day"]: x for x in rows}, "disks": disks, "vols": vols, "raids": raids,
            "os": first_last(state, "os"), "model": last_state.get("model") or "", "upgrade": last_state.get("upgrade"),
            "power_bad": sum(d.get("power_bad", 0) for _x, d in state),
            "fan_bad": sum(d.get("fan_sys_bad", 0) + d.get("fan_cpu_bad", 0) for _x, d in state),
            "reboots": sum(d.get("reboots", 0) for _x, d in state),
            "pk_cpu": peak_of(state, "cpu", pp.get("_hours", []), "cpu", rows, "cpu_max"),
            "pk_temp": peak_of(state, "temp", None, None, rows, "temp_max"),
        })

    # ----- AP -----
    for a in aps:
        rows = daily("nas", a["id"])
        prev_rows = daily("nas", a["id"], p0, p1)
        pp = parts("nas", a["id"])
        state = pp.get("_state", [])
        last_state = state[-1][1] if state else {}
        # số lần đọc được cụm mỗi ngày: số mẫu của aps_up (mỗi lần đọc được cụm ghi 1 mẫu)
        reads = {day: (d.get("aps_up") or [0, 0])[1] for day, d in state}
        ap_list = []
        for name, dp in pp.items():
            if name.startswith("ap:"):
                # AP rớt thì biến mất khỏi bảng của cụm, không có dòng nào để đếm: lấy số lần đọc cụm làm mẫu số,
                # tính từ ngày đầu tới ngày cuối AP còn có trong bảng
                days_ap = {x for x, _d in dp}
                n_ = sum(max(reads.get(day, 0), 0) for day in reads if dp[0][0] <= day <= dp[-1][0] and day not in days_ap)
                up = 0
                cl = cpu = None
                rxb = txb = reb = 0
                for x, d in dp:
                    n_ += max(d.get("n", 0), reads.get(x, 0))
                    up += d.get("up", 0)
                    cl = merge_stat(cl, d.get("clients"))
                    cpu = merge_stat(cpu, d.get("cpu"))
                    rxb += d.get("rx_bytes", 0)
                    txb += d.get("tx_bytes", 0)
                    reb += d.get("reboots", 0)
                last = dp[-1][1]
                label = last.get("name") or " · ".join(x for x in (last.get("model"), last.get("ip")) if x) or name[3:]
                ap_list.append({"mac": name[3:], "label": label, "up_pct": up * 100 / n_ if n_ else None,
                                "pk": peak_of(dp, "clients"),
                                "cl_avg": avg_stat(cl), "cl_max": cl[2] if cl else None,
                                "cpu_max": cpu[2] if cpu else None, "bytes": rxb + txb, "reboots": reb})
        ap_list.sort(key=lambda x: -(x["cl_avg"] or 0))
        labels = {x["mac"]: x["label"] for x in ap_list}
        radios = []
        for name, dp in pp.items():
            if name.startswith("radio:"):
                mac, _, idx = name[6:].rpartition("/")
                u = nz = cl = None
                chs = []
                busy = 0.0
                for _x, d in dp:
                    busy += d.get("busy_s", 0) or 0
                    u = merge_stat(u, d.get("util"))
                    nz = merge_stat(nz, d.get("noise"))
                    cl = merge_stat(cl, d.get("clients"))
                    for c in d.get("channels", []):
                        if c not in chs:
                            chs.append(c)
                # radio cả kỳ không có máy nào và không bận (vd. 2.4G không phát SSID) thì bỏ, khỏi làm dài bảng
                if (not cl or not cl[2]) and (not u or not u[2]):
                    continue
                # ngày tính thời gian nghẽn: chỉ những ngày đã có bộ đếm busy_s (từ 0.4.11, kể cả ngày đếm ra 0)
                busy_days = sum(1 for day, _d in dp if day >= BUSY_SINCE)
                radios.append({"ap": labels.get(mac, mac), "band": dp[-1][1].get("band"), "util_avg": avg_stat(u),
                               "pk": peak_of(dp, "util"),
                               "util_max": u[2] if u else None, "noise_max": nz[2] if nz else None,
                               "cl_avg": avg_stat(cl), "channels": chs,
                               "busy_s": busy if busy_days else None, "busy_days": busy_days})
        radios.sort(key=lambda x: (-(x["busy_s"] or 0), -(x["util_max"] or 0)))
        ssids = []
        for name, dp in pp.items():
            if name.startswith("ssid:"):
                cl = c24 = c5 = None
                for _x, d in dp:
                    cl = merge_stat(cl, d.get("clients"))
                    c24 = merge_stat(c24, d.get("clients_2.4G"))
                    c5 = merge_stat(c5, d.get("clients_5G"))
                # clients_2.4G/5G chỉ được ghi ở lần đọc có máy, nên phải chia cho số lần đọc của cả SSID,
                # không thì trung bình theo băng tần cao hơn cả trung bình chung (vd. 1,9 so với 1,1)
                n_cl = cl[1] if cl else 0
                ssids.append({"name": name[5:], "cl_avg": avg_stat(cl), "cl_max": cl[2] if cl else None,
                              "pk": peak_of(dp, "clients"),
                              "c24": c24[0] / n_cl if c24 and n_cl else None,
                              "c5": c5[0] / n_cl if c5 and n_cl else None})
        ssids.sort(key=lambda x: -(x["cl_avg"] or 0))
        bands = {}
        for name, dp in pp.items():
            if name.startswith("band:"):
                s_ = None
                for _x, d in dp:
                    s_ = merge_stat(s_, d.get("clients"))
                bands[name[5:]] = avg_stat(s_)
        ifs = []
        for name, dp in pp.items():
            if name.startswith("if:"):
                m = iface_month(dp)
                m["name"] = name[3:]
                if (m["up_pct"] or 0) > 0:
                    ifs.append(m)
        ifs.sort(key=lambda x: -(x["rx_bytes"] + x["tx_bytes"]))
        pv = prev_ifs("nas", a["id"])
        for i in ifs:
            i["prev_bytes"] = pv.get(i["name"]) if pv else None
            i["has_prev"] = bool(pv)
        hours = pp.get("_hours", [])
        prof = hours_profile(hours, "clients")
        uniq = [d.get("unique_clients") for _x, d in state if d.get("unique_clients")]
        rep["aps"].append({
            "a": a, "s": summarize_daily(rows), "prev": summarize_daily(prev_rows),
            "cl_prev": _avg(ex(prev_rows, "clients_avg")) if len(prev_rows) >= MIN_PREV_DAYS else None,
            "rows": {x["day"]: x for x in rows}, "cl_avg": _avg(ex(rows, "clients_avg")),
            "cl_max": _max(ex(rows, "clients_max")), "util_max": _max(ex(rows, "util_max")),
            "aps": ap_list, "radios": radios, "ssids": ssids, "bands": bands, "prof": prof, "ifs": ifs[:10],
            "peak": peak_hours(prof), "uniq_avg": _avg(uniq), "uniq_max": _max(uniq),
            "os": first_last(state, "os"), "model": last_state.get("model") or "",
            "vendor": last_state.get("vendor_name") or "", "aps_total": last_state.get("aps_total"),
            "no_clients": (last_state.get("vendor") == "ruijie"),
            "pk_cl": peak_of(state, "clients", hours, "clients", rows, "clients_max", extra=True),
        })

    # ----- sự cố -----
    t0 = datetime(d0.year, d0.month, d0.day, tzinfo=tz).timestamp()
    t1 = datetime(d1.year, d1.month, d1.day, tzinfo=tz).timestamp() + 86400
    rids = {r["id"]: r for r in routers}
    nids = {n["id"]: n for n in snmp}
    tnames = {t["id"]: t["name"] for r in routers for t in store.targets(r["id"])}
    all_evs = [e for e in store.events(20000, since=t0 - 3600) if e["ts"] < t1]
    mon = monitor_outages(store, all_evs)
    evs = [e for e in all_evs if e["ts"] >= t0 and (e.get("router_id") in rids or e.get("nas_id") in nids)]
    mac_label = {}
    for d in rep["aps"]:
        mac_label.update({x["mac"].lower(): x["label"] for x in d["aps"]})
    evs.sort(key=lambda x: x["ts"])
    inc = []
    raw = []
    for e in evs:
        if e["level"] not in ("down", "warn"):
            continue
        dev = rids.get(e.get("router_id")) or nids.get(e.get("nas_id")) or {}
        who = dev.get("name", "")
        if e.get("target_id") in tnames:
            who += f" → {tnames[e['target_id']]}"
        msg = e["message"]
        # nhật ký trước 0.4.8 ghi AP bằng MAC: đổi sang model · IP như bảng AP
        msg = re.sub(r"\bAP ((?:[0-9a-f]{2}:){5}[0-9a-f]{2})\b", lambda m: "AP " + mac_label.get(m.group(1).lower(), m.group(1)), msg)
        maint = "(đang bảo trì" in msg
        is_mon = e["level"] == "down" and not e.get("target_id") and any(a <= e["ts"] <= b for a, b in mon)
        msg = msg.replace(" (đang bảo trì, không gửi cảnh báo)", "")
        # thời gian mất: lấy từ dòng "có lại sau ..." kế tiếp của cùng thiết bị
        dur = ""
        dur_s = None
        if e["level"] == "down":
            for f in evs:
                if f["ts"] > e["ts"] and f["level"] == "up" and f["kind"] in (e["kind"], "up") and \
                        f.get("router_id") == e.get("router_id") and f.get("nas_id") == e.get("nas_id") and \
                        f.get("target_id") == e.get("target_id"):
                    dur_s = f["ts"] - e["ts"]
                    dur = fmt_dur(dur_s)
                    break
            else:
                dur = "chưa có lại"
                dur_s = min(time.time(), t1) - e["ts"]
        inc.append({"ts": datetime.fromtimestamp(e["ts"], tz), "who": who, "msg": msg, "dur": dur, "maint": maint,
                    "level": e["level"], "mon": is_mon})
        raw.append({"ts": e["ts"], "dur_s": dur_s, "rid": e.get("router_id"), "nid": e.get("nas_id"),
                    "tid": e.get("target_id"), "level": e["level"], "maint": maint, "who_dev": dev.get("name", ""),
                    "mon": is_mon})
    rep["incidents"] = _group_util(inc)
    rep["raw_incidents"] = raw
    rep["note"] = store.meta(f"report_note:{cid}:{month}") or ""
    rep["work"] = sorted(store.worklog(cid, f0, f1, limit=500), key=lambda w: (w["day"], w["id"]))
    # đề xuất: đã lưu (anh Quyên đã Giữ/Sửa/Xoá) thì dùng bản lưu, chưa thì tự soạn từ số liệu
    try:
        saved = json.loads(store.meta(f"report_sugg:{cid}:{month}") or "null")
    except ValueError:
        saved = None
    gen = suggest.build(rep, FMT)
    if saved and isinstance(saved.get("items"), list):
        rep["sugg"] = saved["items"]
        known = {x.get("id") for x in saved["items"]}
        # số liệu mới phát sinh thêm đề xuất (vd. tháng chưa hết) thì nối vào cuối, đánh dấu chưa duyệt
        rep["sugg"] += [dict(x, st="new") for x in gen if x["id"] not in known]
    else:
        rep["sugg"] = [dict(x, st="new") for x in gen]
    return rep


_UTIL_RE = re.compile(r"^AP (.+?) sóng (\S+) nghẽn: kênh (\S+) bận (\d+)%\.$")


def _group_util(inc):
    """Dòng "kênh nghẽn" lặp lại nhiều lần (khách đông máy có thể lấp gần hết 60 dòng) gom mỗi AP + băng tần một dòng,
    đặt ở lần đầu, để sự cố thật không bị đẩy xuống "… và N sự việc khác"."""
    groups, out = {}, []
    for e in inc:
        m = _UTIL_RE.match(e["msg"]) if e["level"] == "warn" else None
        if not m:
            out.append(e)
            continue
        key = (e["who"], m.group(1), m.group(2))
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"e": dict(e), "n": 0, "max": 0, "chs": [], "last": e["ts"], "ap": m.group(1),
                               "band": m.group(2)}
            out.append(g["e"])
        g["n"] += 1
        g["max"] = max(g["max"], int(m.group(4)))
        g["last"] = e["ts"]
        if m.group(3) not in g["chs"]:
            g["chs"].append(m.group(3))
    for g in groups.values():
        if g["n"] > 1:
            span = g["e"]["ts"].strftime("%d/%m") + ("–" + g["last"].strftime("%d/%m")
                                                     if g["last"].date() != g["e"]["ts"].date() else "")
            g["e"]["msg"] = (f"AP {g['ap']} sóng {g['band']} nghẽn {g['n']} lần ({span}), kênh {', '.join(g['chs'])}, "
                             f"lúc báo cao nhất {g['max']}%.")
    return out


def monitor_outages(store, evs, window=180):
    """Những lúc phía máy giám sát mất mạng: từ nửa số thiết bị trở lên (ít nhất 3, của mọi khách) cùng báo
    mất kết nối trong vòng 3 phút. Lúc đó lỗi không nằm ở chỗ khách. Trả về [(từ, đến)]."""
    total = sum(1 for r in store.routers() if r["enabled"]) + sum(1 for n in store.nas_list() if n["enabled"])
    need = max(3, math.ceil(total * 0.5))
    downs = sorted((e for e in evs if e["level"] == "down" and not e.get("target_id")
                    and (e.get("router_id") or e.get("nas_id"))), key=lambda e: e["ts"])
    out, i = [], 0
    while i < len(downs):
        j, devs = i, set()
        while j < len(downs) and downs[j]["ts"] - downs[i]["ts"] <= window:
            devs.add((downs[j].get("router_id"), downs[j].get("nas_id")))
            j += 1
        if len(devs) >= need:
            out.append((downs[i]["ts"] - 60, downs[j - 1]["ts"] + 60))
            i = j
        else:
            i += 1
    return out


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _max(xs):
    xs = [x for x in xs if x is not None]
    return max(xs) if xs else None


# ---------- HTML ----------
def traffic_cmp(i):
    """Cột so với tháng trước của một cổng: '▲ 30%', '▼ 12%', 'như cũ', 'mới cắm'."""
    if not i.get("has_prev"):
        return ""
    cur, prev = (i["rx_bytes"] + i["tx_bytes"]) / max(1, i.get("days") or 1), i.get("prev_bytes")
    if not prev or prev < 2e6:             # tháng trước gần như không chạy (dưới 2 MB mỗi ngày)
        return "mới dùng" if cur >= 2e6 else "–"
    pct = (cur - prev) * 100 / prev
    if abs(pct) < 5:
        return "như cũ"
    return f'{"▲" if pct > 0 else "▼"} {pct_txt(abs(pct))}'


def pct_txt(v):
    return (f"{v:.0f}" if v >= 10 else f"{v:.1f}".replace(".0", "").replace(".", ",")) + "%"


def grow_txt(v):
    if v is None:
        return "–"
    if abs(v) < 1e6:
        return "0"
    return ("+" if v > 0 else "−") + fmt_bytes(abs(v))


def arrow(cur, prev, better_up=True, fmt=None, unit=""):
    if cur is None or prev is None:
        return ""
    diff = cur - prev
    if abs(diff) < 1e-9:
        return '<span class="cmp">= tháng trước</span>'
    good = (diff > 0) == better_up
    sign = "▲" if diff > 0 else "▼"
    txt = fmt(abs(diff)) if fmt else num(abs(diff), 1)
    if not re.search(r"[1-9]", txt):  # chênh lệch làm tròn ra 0 (vd. "0%") thì coi như bằng
        return '<span class="cmp">= tháng trước</span>'
    return f'<span class="cmp {"good" if good else "bad"}">{sign} {txt}{unit} so với tháng trước</span>'


def render(rep):
    c = rep["cust"]
    tech = rep["tech"] or {}
    m_lbl = f"Tháng {rep['d0'].month}/{rep['d0'].year}"
    addr = ", ".join(dict.fromkeys(x.get("site") for x in [d["r"] for d in rep["routers"]] +
                                   [d["n"] for d in rep["nas"]] + [d["a"] for d in rep["aps"]] if x.get("site")))
    # tóm tắt một dòng
    allrows = [d for d in rep["routers"] + rep["nas"] + rep["aps"] if d["s"]]
    samples = sum(d["s"]["samples"] for d in allrows)
    online = sum(d["s"]["uptime"] * d["s"]["samples"] / 100 for d in allrows)
    up = online * 100 / samples if samples else None
    outs = sum(d["s"]["outages"] for d in allrows)
    down = sum(d["s"]["down_s"] for d in allrows)
    total_bytes = sum(d["s"]["rx_bytes"] + d["s"]["tx_bytes"] for d in rep["routers"] if d["s"])
    if up is None:
        summary = "Chưa có số liệu cho tháng này."
    elif outs == 0:
        summary = f"Mạng chạy ổn định cả tháng: online {fmt_up(up)}, không có lần rớt nào."
    else:
        summary = (f"Mạng online {fmt_up(up)}, rớt {outs} lần, tổng thời gian mất {fmt_dur(down)}.")
    dead = [t["t"]["name"] for d in rep["routers"] for t in d["targets"] if (t["s"]["uptime"] or 0) < 50]
    if dead:
        summary += f" Thiết bị không phản hồi phần lớn tháng: {', '.join(dead)}."

    h = []
    h.append(f"""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Báo cáo {esc(m_lbl)} · {esc(c['name'])}</title><style>{CSS}</style></head><body>
<div class="toolbar no-print">
  <a href="/" class="tb-btn">← RosPatrol</a>
  <form method="get" action="/report" class="tb-form">
    <input type="hidden" name="customer" value="{c['id']}">
    <input type="month" name="month" value="{esc(rep['month'])}" onchange="this.form.submit()">
  </form>
  <span class="grow"></span>
  <span class="tb-hint">{'' if rep.get('viewer') else 'Gõ phần Đề xuất ở cuối rồi bấm In → Lưu dưới dạng PDF'}</span>
  <button class="tb-btn primary" onclick="window.print()">In / Lưu PDF</button>
</div>
<main class="doc">
<section class="page cover">
  {company_block(rep)}
  <h1>Báo cáo hoạt động hệ thống mạng</h1>
  <div class="kv">
    <div><span>Khách hàng</span><b>{esc(c['name'])}</b></div>
    {f'<div><span>Địa chỉ</span><b>{esc(addr)}</b></div>' if addr else ''}
    <div><span>Kỳ báo cáo</span><b>{rep['d0'].strftime('%d/%m/%Y')} – {rep['d1'].strftime('%d/%m/%Y')}</b></div>
    <div><span>Thiết bị theo dõi</span><b>{_dev_count(rep)}</b></div>
  </div>
  {'<div class="partial">Tháng chưa hết: số liệu tính tới ngày ' + rep['d1x'].strftime('%d/%m') + '.</div>' if rep['partial'] else ''}
  <div class="summary">{esc(summary)}</div>
  <div class="tiles">
    <div class="tile"><span>Online</span><b>{fmt_up(up)}</b></div>
    <div class="tile"><span>Số lần rớt</span><b>{outs}</b></div>
    <div class="tile"><span>Tổng thời gian mất</span><b>{fmt_dur(down)}</b></div>
    <div class="tile"><span>Dung lượng Internet</span><b>{fmt_bytes(total_bytes)}</b></div>
  </div>
""")

    # ----- độ ổn định -----
    h.append('<h2 class="mt">1. Độ ổn định</h2><table><thead><tr><th>Thiết bị</th><th>Loại</th>'
             '<th class="r">Online</th><th class="r">Số lần rớt</th><th class="r">Tổng thời gian mất</th>'
             '<th class="r">Lần lâu nhất</th></tr></thead><tbody>')
    for kind, lst, key in (("Router", rep["routers"], "r"), ("NAS", rep["nas"], "n"), ("AP Wi-Fi", rep["aps"], "a")):
        for d in lst:
            s = d["s"]
            if not s:
                h.append(f'<tr><td>{esc(d[key]["name"])}</td><td>{kind}</td><td colspan="4" class="muted">'
                         'chưa có số liệu</td></tr>')
                continue
            cls = "ok" if s["uptime"] >= 99.9 else "warn" if s["uptime"] >= 99 else "bad"
            h.append(f'<tr><td>{esc(d[key]["name"])}</td><td>{kind}</td>'
                     f'<td class="r"><span class="dot {cls}"></span>{fmt_up(s["uptime"])}'
                     f'{arrow(s["uptime"], d["prev"]["uptime"] if d["prev"] else None, True, lambda v: fmt_up(v), "")}</td>'
                     f'<td class="r">{s["outages"]}</td><td class="r">{fmt_dur(s["down_s"])}</td>'
                     f'<td class="r">{fmt_dur(s["longest"])}</td></tr>')
    h.append("</tbody></table>")
    tg = [(d["r"]["name"], t) for d in rep["routers"] for t in d["targets"]]
    if tg:
        h.append('<h3>Đường Internet và thiết bị được ping</h3><table><thead><tr><th>Router</th><th>Thiết bị / đường</th>'
                 '<th class="r">Phản hồi</th><th class="r">Số lần mất</th><th class="r">Tổng mất</th>'
                 '<th class="r">Độ trễ TB</th><th class="r">Mất gói TB</th></tr></thead><tbody>')
        for rn, t in tg:
            s = t["s"]
            kind = "WAN" if t["t"].get("kind") == "wan" else ""
            h.append(f'<tr><td>{esc(rn)}</td><td>{esc(t["t"]["name"])}{" <span class=tag>WAN</span>" if kind else ""}</td>'
                     f'<td class="r">{fmt_up(s["uptime"])}</td><td class="r">{s["outages"]}</td>'
                     f'<td class="r">{fmt_dur(s["down_s"])}</td>'
                     f'<td class="r">{num(t["rtt"], 1) + " ms" if t["rtt"] is not None else "–"}</td>'
                     f'<td class="r">{fmt_pct(t["loss"], 1) if t["loss"] is not None else "–"}</td></tr>')
        h.append("</tbody></table>")

    # ----- mức cao nhất trong tháng -----
    tz = rep["tz"]
    pks = []
    def add_pk(label, pk, dev, fmt):
        if pk and pk[0] is not None:
            pks.append((label, pk, dev, fmt))
    def best(lst):
        lst = [x for x in lst if x[0]]
        return max(lst, key=lambda x: x[0][0]) if lst else (None, None)
    for key, label, fmt in (("cpu", "CPU router", lambda v: fmt_pct(v, 0)), ("mem", "RAM router", lambda v: fmt_pct(v, 0)),
                            ("temp", "Nhiệt độ router", lambda v: f"{num(v)}°C"),
                            ("rx", "Tốc độ tải xuống", fmt_bps), ("tx", "Tốc độ tải lên", fmt_bps),
                            ("dhcp", "Số máy nhận IP", lambda v: num(v)),
                            ("wifi", "Client Wi-Fi của router", lambda v: num(v))):
        pk, dev = best([(d["pk"][key], d["r"]["name"]) for d in rep["routers"]])
        add_pk(label, pk, dev, fmt)
    pk, dev = best([(d["pk_cl"], d["a"]["name"]) for d in rep["aps"] if not d["no_clients"]])
    add_pk("Client Wi-Fi cùng lúc", pk, dev, lambda v: num(v))
    pk, dev = best([(x["pk"], x["label"]) for d in rep["aps"] for x in d["aps"]])
    add_pk("AP đông nhất", pk, dev, lambda v: num(v) + " client")
    pk, dev = best([(x["pk"], f'{x["ap"]} · {x["band"] or ""}') for d in rep["aps"] for x in d["radios"]])
    add_pk("Kênh Wi-Fi nghẽn nhất", pk, dev, lambda v: fmt_pct(v, 0))
    pk, dev = best([(x["pk"], f'{d["n"]["name"]} · {x["name"]}') for d in rep["nas"] for x in d["disks"]])
    add_pk("Nhiệt độ ổ cứng", pk, dev, lambda v: f"{num(v)}°C")
    if pks:
        h.append('<h3>Mức cao nhất trong tháng</h3><table><thead><tr><th>Chỉ số</th><th class="r">Cao nhất</th>'
                 '<th>Thiết bị</th><th>Lúc</th></tr></thead><tbody>')
        for label, pk, dev, fmt in pks:
            h.append(f'<tr><td>{esc(label)}</td><td class="r"><b>{esc(fmt(pk[0]))}</b></td><td>{esc(dev)}</td>'
                     f'<td class="nw">{esc(fmt_when(pk[1], tz))}</td></tr>')
        h.append("</tbody></table>")

    # ----- sự cố -----
    h.append('<h2>2. Sự cố trong tháng</h2>')
    inc = rep["incidents"]
    if not inc:
        h.append('<p class="muted">Không ghi nhận sự cố nào trong tháng.</p>')
    else:
        if any(e.get("mon") for e in inc):
            h.append('<p class="muted small">Dòng có nhãn "phía giám sát": lúc đó đường mạng phía bên em (máy giám sát) bị mất, '
                     'nhiều khách cùng báo mất kết nối một lúc, không phải lỗi tại chỗ anh.</p>')
        if any(e["maint"] for e in inc):
            h.append('<p class="muted small">Dòng có nhãn "bảo trì" xảy ra trong giờ bảo trì đã báo trước.</p>')
        h.append('<table><thead><tr><th>Thời điểm</th><th>Thiết bị</th><th>Sự việc</th><th class="r">Thời gian mất</th>'
                 '</tr></thead><tbody>')
        for e in inc[:60]:
            h.append(f'<tr class="{"maint" if e["maint"] else ""}"><td class="nw">{e["ts"].strftime("%d/%m %H:%M")}</td>'
                     f'<td>{esc(e["who"])}</td><td>{esc(e["msg"])}{" <span class=tag>bảo trì</span>" if e["maint"] else ""}{" <span class=tag>phía giám sát</span>" if e.get("mon") else ""}'
                     f'</td><td class="r nw">{esc(e["dur"])}</td></tr>')
        h.append("</tbody></table>")
        if len(inc) > 60:
            h.append(f'<p class="muted small">… và {len(inc) - 60} sự việc khác (xem tab Nhật ký).</p>')

    h.append("</section>")

    # ----- router -----
    for d in rep["routers"]:
        h.append(_router_html(rep, d))
    for d in rep["aps"]:
        h.append(_ap_html(rep, d))
    for d in rep["nas"]:
        h.append(_nas_html(rep, d))

    # ----- đề xuất -----
    ro = bool(rep.get("viewer"))
    items = [x for x in rep.get("sugg", []) if not (ro and x.get("st") == "del")]
    lis = []
    for x in items:
        st = x.get("st") or "new"
        btns = "" if ro else (
            '<span class="sg-btns no-print">'
            '<button type="button" data-a="ok">Giữ</button>'
            '<button type="button" data-a="edit">Sửa</button>'
            '<button type="button" data-a="del">Xoá</button>'
            '<button type="button" data-a="undo">Lấy lại</button></span>')
        lis.append(f'<li class="sg st-{esc(st)}" data-id="{esc(x.get("id"))}"><div class="sg-text">{esc(x.get("text"))}</div>{btns}</li>')
    n_new = sum(1 for x in items if (x.get("st") or "new") == "new")
    # chỉ 1 ý thì viết thành đoạn, không đánh số; từ 2 ý trở lên mới đánh số
    n_shown = sum(1 for x in items if x.get("st") != "del")
    tools = "" if ro else (
        f'<div class="sg-bar no-print"><span id="sgCount" class="muted small">'
        f'{n_new} đề xuất chưa duyệt. Dòng nào bấm Xoá sẽ không in ra.</span>'
        '<span class="grow"></span><button type="button" class="tb-btn" id="sgAdd">+ Thêm ý</button>'
        '<button type="button" class="tb-btn" id="sgReset">Soạn lại từ số liệu</button></div>')
    work = ""
    if rep.get("work"):
        rows = "".join(f'<tr><td class="nw">{esc(fmt_day(w["day"]))}</td><td class="wk">{esc(w["text"])}</td></tr>'
                       for w in rep["work"])
        work = (f'<h2>Công việc đã thực hiện</h2><table class="work"><tr><th class="nw">Ngày</th><th>Nội dung</th></tr>'
                f'{rows}</table>')
    h.append(f"""<section class="page last" id="sgSec">{work}<h2 class="sg-h">Đề xuất</h2>
{tools}
<ol class="sugg{' one' if n_shown == 1 else ''}" id="sugg">{''.join(lis)}</ol>
<div id="note" class="note{' ro' if ro else ''}"{'' if ro else ' contenteditable="true"'} data-ph="Ghi chú thêm (không bắt buộc, tự lưu).">{esc(rep['note'])}</div>
<div class="contact">
  <div class="c-title">Liên hệ hỗ trợ kỹ thuật</div>
  {company_block(rep, "letterhead small")}
  {f'<div class="muted">{esc(tech.get("note"))}</div>' if tech.get('note') else ''}
</div>
<div class="foot">Báo cáo tạo lúc {rep['generated'].strftime('%H:%M %d/%m/%Y')} bởi RosPatrol.</div>
</section></main>
<script>
(function(){{
  var CID={c['id']}, MONTH={json.dumps(rep['month'])};
  function post(url, body){{
    return fetch(url,{{method:'POST',headers:{{'Content-Type':'application/json','X-RosPatrol':'1'}},
      body:JSON.stringify(Object.assign({{customer:CID,month:MONTH}},body))}});
  }}
  var el=document.getElementById('note'), t=null;
  if(!el.isContentEditable) return;
  el.addEventListener('input',function(){{
    clearTimeout(t);
    t=setTimeout(function(){{ post('/api/report/note',{{note:el.innerText}}); }},800);
  }});
  var list=document.getElementById('sugg');
  function items(){{
    return Array.prototype.map.call(list.querySelectorAll('li.sg'),function(li){{
      return {{id:li.dataset.id, text:li.querySelector('.sg-text').innerText.trim(),
               st:(li.className.match(/st-(\\w+)/)||[])[1]||'new'}};
    }});
  }}
  function count(){{
    var it=items(), n=it.filter(function(x){{return x.st==='new';}}).length;
    document.getElementById('sgCount').textContent = n ? (n+' đề xuất chưa duyệt. Dòng nào bấm Xoá sẽ không in ra.')
      : 'Đã duyệt hết. Dòng bị xoá sẽ không in ra.';
    var shown=it.filter(function(x){{return x.st!=='del';}}).length;
    document.getElementById('sgSec').classList.toggle('sg-empty', !shown && !el.innerText.trim());
    list.classList.toggle('one', shown===1);
  }}
  function save(){{ count(); post('/api/report/sugg',{{items:items()}}); }}
  function setSt(li,st){{ li.className=li.className.replace(/st-\\w+/,'st-'+st); }}
  list.addEventListener('click',function(e){{
    var b=e.target.closest('button'); if(!b) return;
    var li=b.closest('li'), tx=li.querySelector('.sg-text'), a=b.dataset.a;
    if(a==='edit'){{
      if(tx.isContentEditable){{ tx.contentEditable='false'; b.textContent='Sửa'; setSt(li,'edit'); save(); return; }}
      tx.contentEditable='true'; tx.focus(); b.textContent='Xong';
      var r=document.createRange(); r.selectNodeContents(tx); r.collapse(false);
      var sel=window.getSelection(); sel.removeAllRanges(); sel.addRange(r);
      return;
    }}
    if(a==='ok') setSt(li, li.className.indexOf('st-edit')>=0 ? 'edit' : 'ok');
    if(a==='del') setSt(li,'del');
    if(a==='undo') setSt(li,'ok');
    tx.contentEditable='false';
    save();
  }});
  document.getElementById('sgAdd').onclick=function(){{
    var li=document.createElement('li'); li.className='sg st-edit'; li.dataset.id='u'+Date.now();
    li.innerHTML='<div class="sg-text" contenteditable="true"></div><span class="sg-btns no-print">'+
      '<button type="button" data-a="ok">Giữ</button><button type="button" data-a="edit">Xong</button>'+
      '<button type="button" data-a="del">Xoá</button><button type="button" data-a="undo">Lấy lại</button></span>';
    list.appendChild(li); li.querySelector('.sg-text').focus();
  }};
  document.getElementById('sgReset').onclick=function(){{
    if(!confirm('Soạn lại toàn bộ đề xuất từ số liệu? Các chỗ đã sửa sẽ mất.')) return;
    post('/api/report/sugg',{{reset:true}}).then(function(){{ location.reload(); }});
  }};
  count();
}})();
</script></body></html>""")
    return "".join(h)


def company_block(rep, cls="letterhead"):
    co = rep.get("company") or {}
    tech = rep.get("tech") or {}
    name = co.get("legal_name") or tech.get("company") or ""
    if not name and not co.get("logo"):
        return ""
    lines = []
    if co.get("tax"):
        lines.append(f"<div><b>MST:</b> {esc(co['tax'])}</div>")
    if co.get("address"):
        lines.append(f"<div><b>Địa chỉ:</b> {esc(co['address'])}</div>")
    if co.get("phone"):
        lines.append(f"<div><b>Điện thoại:</b> {esc(co['phone'])}</div>")
    if co.get("email"):
        lines.append(f"<div><b>Email:</b> {esc(co['email'])}</div>")
    if co.get("website"):
        lines.append(f"<div><b>Website:</b> {esc(co['website'])}</div>")
    logo = co.get("logo") or ""
    img = f'<img src="{esc(logo)}" alt="">' if logo.startswith("data:image/") else ""
    return f'<div class="{cls}">{img}<div class="lh-text"><div class="lh-name">{esc(name)}</div>{"".join(lines)}</div></div>'


def _dev_count(rep):
    parts = []
    if rep["routers"]:
        parts.append(f"{len(rep['routers'])} router")
    if rep["nas"]:
        parts.append(f"{len(rep['nas'])} NAS")
    if rep["aps"]:
        n = sum(d.get("aps_total") or 1 for d in rep["aps"])
        parts.append(f"{n} AP Wi-Fi")
    return ", ".join(parts) or "–"


def _router_html(rep, d):
    r, s = d["r"], d["s"]
    days = rep["days"]
    out = [f'<section class="page"><h2>Router {esc(r["name"])}</h2>',
           f'<div class="sub">{esc(" · ".join(x for x in (d["model"], "RouterOS " + d["version"][1] if d["version"][1] else "", r.get("site")) if x))}</div>']
    if not s:
        out.append('<p class="muted">Chưa có số liệu trong tháng.</p></section>')
        return "".join(out)
    rx = {k: v["rx_bytes"] for k, v in d["rows"].items()}
    tx = {k: v["tx_bytes"] for k, v in d["rows"].items()}
    # so theo trung bình mỗi ngày, và chỉ khi tháng trước đủ ngày (tháng đầu cài, tháng đang chạy dở không so tổng được)
    per = lambda x: (x["rx_bytes"] + x["tx_bytes"]) / max(1, x["days"])  # noqa: E731
    pv = d["prev"] if d["prev"] and d["prev"]["days"] >= MIN_PREV_DAYS else None
    cmp_line = f"Dung lượng mỗi ngày {arrow(per(s), per(pv), True, fmt_bytes)}" if pv else ""
    out.append(f"""<div class="tiles">
  <div class="tile"><span>Tải xuống</span><b>{fmt_bytes(s['rx_bytes'])}</b></div>
  <div class="tile"><span>Tải lên</span><b>{fmt_bytes(s['tx_bytes'])}</b></div>
  <div class="tile"><span>Tốc độ cao nhất</span><b>{fmt_bps(s['rx_max'])}</b></div>
  <div class="tile"><span>Giờ cao điểm</span><b>{hours_text(d['peak'])}</b></div>
</div>
<div class="cmpline">{cmp_line}</div>
<div class="blk"><h3>Dung lượng Internet theo ngày</h3>{legend([('Tải xuống', C_RX), ('Tải lên', C_TX)])}
{svg_bars(days, [('Tải xuống', C_RX, rx), ('Tải lên', C_TX, tx)])}</div>""")
    if d["prof"]:
        hrs = [str(i) for i in range(24)]
        prof = {str(k): v for k, v in d["prof"].items()}
        out.append('<div class="blk"><h3>Tốc độ tải xuống trung bình theo giờ</h3>' +
                   svg_bars(hrs, [("rx", C_RX, prof)], height=90, unit=fmt_bps, labels=[f"{i}h" for i in range(24)]) + "</div>")
    tz = rep["tz"]
    pk = d["pk"]
    out.append('<h3>Tài nguyên router</h3><table><thead><tr><th>Chỉ số</th><th class="r">Trung bình</th>'
               '<th class="r">Cao nhất</th><th>Lúc</th></tr></thead><tbody>')
    res_rows = [("CPU", fmt_pct(s["cpu_avg"], 0), pk["cpu"], lambda v: fmt_pct(v, 0)),
                ("RAM", fmt_pct(s["mem_avg"], 0), pk["mem"], lambda v: fmt_pct(v, 0))]
    if s["temp_max"] is not None:
        res_rows.append(("Nhiệt độ", f"{num(s['temp_avg'])}°C", pk["temp"], lambda v: f"{num(v)}°C"))
    if d["dhcp_avg"] is not None:
        res_rows.append(("Máy nhận IP (DHCP)", num(d["dhcp_avg"]), pk["dhcp"], lambda v: num(v)))
    if d["wifi_avg"] is not None:
        res_rows.append(("Client Wi-Fi của router", num(d["wifi_avg"]), pk["wifi"], lambda v: num(v)))
    res_rows.append(("Tốc độ tải xuống", fmt_bps(d["rows"] and wavg(list(d["rows"].values()), "rx_avg")), pk["rx"], fmt_bps))
    res_rows.append(("Tốc độ tải lên", fmt_bps(d["rows"] and wavg(list(d["rows"].values()), "tx_avg")), pk["tx"], fmt_bps))
    for label, av, p_, f_ in res_rows:
        out.append(f'<tr><td>{esc(label)}</td><td class="r">{esc(av)}</td>'
                   f'<td class="r"><b>{esc(f_(p_[0])) if p_ else "–"}</b></td>'
                   f'<td class="nw">{esc(fmt_when(p_[1], tz)) if p_ else ""}</td></tr>')
    out.append("</tbody></table>")
    out.append('<h3>Thông tin router</h3><table class="kvt"><tbody>')
    rows = []
    if d["lat_avg"] is not None:
        rows.append(("Thời gian phản hồi API", f"TB {num(d['lat_avg'])} ms"))
    rows.append(("Khởi động lại", f"{d['reboots']} lần"))
    ipline = d["ip"] or "–"
    if d["ip_changes"]:
        ipline += f" · đổi {d['ip_changes']} lần trong tháng"
    rows.append(("IP công cộng", ipline))
    if d["dns"]:
        rows.append(("Tên miền DDNS", d["dns"]))
    v0, v1 = d["version"]
    rows.append(("RouterOS", (f"{v1} (đầu tháng {v0})" if v0 and v0 != v1 else v1) or "–"))
    f0, f1 = d["firmware"]
    fwl = f1 or "–"
    if d["fw_upgrade"]:
        fwl += f" · có bản {d['fw_upgrade']} chưa nâng"
    rows.append(("Firmware", fwl))
    out += [f"<tr><th>{esc(k)}</th><td>{esc(v)}</td></tr>" for k, v in rows]
    out.append("</tbody></table>")
    ifs = sorted([i for i in d["ifs"] if is_port(i) and (i["up_pct"] or 0) > 0], key=lambda i: _natural(i["name"]))
    if ifs:
        out.append('<h3>Từng cổng mạng (cổng có cắm thiết bị)</h3><table><thead><tr><th>Cổng</th><th>Ghi chú</th><th class="r">Lên</th>'
                   '<th class="r">Nhận</th><th class="r">Gửi</th><th class="r">Cao nhất</th>'
                   + ('<th class="r" title="Tính theo trung bình mỗi ngày">So với tháng trước</th>' if any(i.get("has_prev") for i in ifs) else '') +
                   '<th class="r">Rớt link</th></tr></thead><tbody>')
        cmp_col = any(i.get("has_prev") for i in ifs)
        for i in ifs:
            out.append(f'<tr><td>{esc(i["name"])}</td><td class="muted">{esc(i.get("comment") or "")}</td>'
                       f'<td class="r">{fmt_up(i["up_pct"])}</td><td class="r">{fmt_bytes(i["rx_bytes"])}</td>'
                       f'<td class="r">{fmt_bytes(i["tx_bytes"])}</td>'
                       f'<td class="r">{fmt_bps(max(i["rx_max"] or 0, i["tx_max"] or 0))}</td>'
                       + (f'<td class="r nw">{traffic_cmp(i)}</td>' if cmp_col else '') +
                       f'<td class="r">{i["link_downs"] or ""}</td></tr>')
        out.append("</tbody></table>")
    elif not d["ifs"]:
        out.append('<p class="muted small">Chưa có số liệu từng cổng (bắt đầu lưu từ bản 0.4.0).</p>')
    out.append("</section>")
    return "".join(out)


def _natural(s):
    import re
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", str(s).lower())]


def _ap_html(rep, d):
    a, s = d["a"], d["s"]
    title = a["name"] if any(w in a["name"].lower() for w in ("wi-fi", "wifi", "ap ")) else "Wi-Fi " + a["name"]
    out = [f'<section class="page"><h2>{esc(title)}</h2>',
           f'<div class="sub">{esc(" · ".join(x for x in (d["vendor"], (str(d["aps_total"]) + " AP") if d["aps_total"] else d["model"], ("bản " + d["os"][1]) if d["os"][1] else "") if x))}</div>']
    if not s:
        out.append('<p class="muted">Chưa có số liệu trong tháng.</p></section>')
        return "".join(out)
    if d["no_clients"] or d["cl_avg"] is None:
        out.append(f"""<div class="tiles">
  <div class="tile"><span>Online</span><b>{fmt_up(s['uptime'])}</b></div>
  <div class="tile"><span>CPU TB</span><b>{fmt_pct(s['cpu_avg'], 0)}</b></div>
  <div class="tile"><span>Tốc độ cao nhất</span><b>{fmt_bps(s['rx_max'])}</b></div>
  <div class="tile"><span>Dữ liệu qua AP</span><b>{fmt_bytes(s['rx_bytes'] + s['tx_bytes'])}</b></div>
</div>
<p class="muted small">AP này không cho đọc số máy kết nối qua SNMP (xem trên trang quản lý của hãng).</p>""")
    else:
        out.append(f"""<div class="tiles">
  <div class="tile"><span>Client trung bình</span><b>{num(d['cl_avg'])}</b></div>
  <div class="tile"><span>Đông nhất</span><b>{num(d['cl_max'])}</b>{('<em>' + esc(fmt_when(d['pk_cl'][1], rep['tz'])) + '</em>') if d['pk_cl'] else ''}</div>
  <div class="tile"><span>Giờ đông</span><b>{hours_text(d['peak'])}</b></div>
  <div class="tile"><span>Máy khác nhau / ngày</span><b>{num(d['uniq_avg'])}</b></div>
</div>
<div class="cmpline">{arrow(d['cl_avg'], d['cl_prev'], True, lambda v: num(v, 1), " client")}</div>""")
        cl = {k: (v.get("extra") or {}).get("clients_avg") for k, v in d["rows"].items()}
        clm = {k: (v.get("extra") or {}).get("clients_max") for k, v in d["rows"].items()}
        out.append('<div class="blk"><h3>Số client theo ngày</h3>' + legend([("Trung bình", C_CL), ("Đông nhất", "#9cc1f0")]) +
                   svg_bars(rep["days"], [("TB", C_CL, cl), ("Max", "#9cc1f0", clm)], unit=lambda v: num(v)) + "</div>")
        if d["prof"]:
            prof = {str(k): v for k, v in d["prof"].items()}
            out.append('<div class="blk"><h3>Client trung bình theo giờ</h3>' +
                       svg_bars([str(i) for i in range(24)], [("cl", C_CL, prof)], height=90, unit=lambda v: num(v),
                                labels=[f"{i}h" for i in range(24)]) + "</div>")
    if d["aps"]:
        out.append('<h3>Từng AP</h3><table><thead><tr><th>AP</th><th class="r">Online</th><th class="r">Client TB</th>'
                   '<th class="r">Đông nhất</th><th>Lúc</th><th class="r">Dung lượng</th><th class="r">CPU max</th>'
                   '<th class="r">Khởi động lại</th></tr></thead><tbody>')
        for x in d["aps"]:
            out.append(f'<tr><td>{esc(x["label"])}</td><td class="r">{fmt_up(x["up_pct"])}</td>'
                       f'<td class="r">{num(x["cl_avg"], 1)}</td><td class="r">{num(x["cl_max"])}</td>'
                       f'<td class="nw small">{esc(fmt_when(x["pk"][1], rep["tz"])) if x["pk"] else ""}</td>'
                       f'<td class="r">{fmt_bytes(x["bytes"])}</td><td class="r">{fmt_pct(x["cpu_max"], 0)}</td>'
                       f'<td class="r">{x["reboots"] or ""}</td></tr>')
        out.append("</tbody></table>")
    if d["radios"]:
        out.append('<h3>Radio nghẽn nhất</h3><table><thead><tr><th>AP</th><th>Băng tần</th><th>Kênh</th>'
                   '<th class="r">Nghẽn trên 50%</th><th class="r">Nghẽn max</th><th>Lúc</th><th class="r">Client TB</th>'
                   '<th class="r">Nhiễu max</th></tr></thead><tbody>')
        for x in d["radios"][:8]:
            per = x["busy_s"] / x["busy_days"] if x.get("busy_s") is not None and x["busy_days"] else None
            cls = "" if per is None else "bad" if per >= 7200 else "warn" if per >= 1800 else ""
            busy = "–" if per is None else "0" if per < 60 else fmt_dur(per) + "/ngày"
            out.append(f'<tr><td>{esc(x["ap"])}</td><td>{esc(x["band"] or "")}</td><td>{esc(", ".join(x["channels"]))}</td>'
                       f'<td class="r nw {cls}">{busy}</td><td class="r">{fmt_pct(x["util_max"], 0)}</td>'
                       f'<td class="nw small">{esc(fmt_when(x["pk"][1], rep["tz"])) if x["pk"] else ""}</td>'
                       f'<td class="r">{num(x["cl_avg"], 1)}</td>'
                       f'<td class="r">{num(x["noise_max"]) + " dBm" if x["noise_max"] is not None else "–"}</td></tr>')
        out.append("</tbody></table>")
    if d["ssids"]:
        out.append('<h3>Theo tên Wi-Fi (SSID)</h3><table><thead><tr><th>SSID</th><th class="r">Client TB</th>'
                   '<th class="r">Đông nhất</th><th>Lúc</th><th class="r">2.4G TB</th><th class="r">5G TB</th></tr></thead><tbody>')
        for x in d["ssids"]:
            out.append(f'<tr><td>{esc(x["name"])}</td><td class="r">{num(x["cl_avg"], 1)}</td>'
                       f'<td class="r">{num(x["cl_max"])}</td>'
                       f'<td class="nw small">{esc(fmt_when(x["pk"][1], rep["tz"])) if x["pk"] else ""}</td>'
                       f'<td class="r">{num(x["c24"], 1)}</td>'
                       f'<td class="r">{num(x["c5"], 1)}</td></tr>')
        out.append("</tbody></table>")
    if d["ifs"]:
        cmp_col = any(i.get("has_prev") for i in d["ifs"])
        out.append('<h3>Từng cổng / radio</h3><table><thead><tr><th>Cổng</th><th class="r">Lên</th><th class="r">Nhận</th>'
                   '<th class="r">Gửi</th><th class="r">Cao nhất</th>'
                   + ('<th class="r" title="Tính theo trung bình mỗi ngày">So với tháng trước</th>' if cmp_col else '') + '</tr></thead><tbody>')
        for i in d["ifs"]:
            out.append(f'<tr><td>{esc(i["name"])}</td><td class="r">{fmt_up(i["up_pct"])}</td>'
                       f'<td class="r">{fmt_bytes(i["rx_bytes"])}</td><td class="r">{fmt_bytes(i["tx_bytes"])}</td>'
                       f'<td class="r">{fmt_bps(max(i["rx_max"] or 0, i["tx_max"] or 0))}</td>'
                       + (f'<td class="r nw">{traffic_cmp(i)}</td>' if cmp_col else '') + '</tr>')
        out.append("</tbody></table>")
    if d["bands"]:
        tot = sum(v or 0 for v in d["bands"].values()) or 1
        out.append('<p class="small">Chia theo băng tần: ' + " · ".join(
            f"{esc(b)} {num(v, 1)} client ({fmt_pct((v or 0) * 100 / tot, 0)})" for b, v in sorted(d["bands"].items())) + "</p>")
    out.append("</section>")
    return "".join(out)


def _nas_html(rep, d):
    n, s = d["n"], d["s"]
    out = [f'<section class="page"><h2>NAS {esc(n["name"])}</h2>',
           f'<div class="sub">{esc(" · ".join(x for x in (d["model"], d["os"][1]) if x))}</div>']
    if not s:
        out.append('<p class="muted">Chưa có số liệu trong tháng.</p></section>')
        return "".join(out)
    out.append(f"""<div class="tiles">
  <div class="tile"><span>Online</span><b>{fmt_up(s['uptime'])}</b></div>
  <div class="tile"><span>CPU TB</span><b>{fmt_pct(s['cpu_avg'], 0)}</b></div>
  <div class="tile"><span>Nhiệt độ cao nhất</span><b>{num(s['temp_max'])}°C</b></div>
  <div class="tile"><span>Dữ liệu qua mạng</span><b>{fmt_bytes(s['rx_bytes'] + s['tx_bytes'])}</b></div>
</div>""")
    pv = d.get("prev")
    if pv:
        per = lambda x: (x["rx_bytes"] + x["tx_bytes"]) / max(1, x["days"])
        out.append(f'<div class="cmpline">Online {arrow(s["uptime"], pv["uptime"], True, lambda v: fmt_up(v), "")}'
                   + (f' · Dữ liệu qua mạng mỗi ngày {arrow(per(s), per(pv), True, fmt_bytes)}'
                      if pv["days"] >= MIN_PREV_DAYS else '') + '</div>')
    if d["vols"]:
        vcmp = any(v.get("prev_grow") is not None for v in d["vols"])
        out.append('<h3>Dung lượng</h3><table><thead><tr><th>Volume</th><th class="r">Tổng</th><th class="r">Đã dùng</th>'
                   '<th class="r">Tăng trong tháng</th>' + ('<th class="r">Tháng trước tăng</th>' if vcmp else '') +
                   '<th class="r">Dự báo đầy</th></tr></thead><tbody>')
        for v in d["vols"]:
            pct = v["used1"] * 100 / v["total"] if v["total"] and v["used1"] is not None else None
            full = "–"
            if v["full_in"]:
                full = "trên 2 năm" if v["full_in"] > 730 else f"khoảng {int(v['full_in'])} ngày nữa"
            out.append(f'<tr><td>{esc(v["name"])}</td><td class="r">{fmt_bytes(v["total"])}</td>'
                       f'<td class="r">{fmt_bytes(v["used1"])} ({fmt_pct(pct, 0)})</td>'
                       f'<td class="r">{grow_txt(v["grow"])}</td>'
                       + (f'<td class="r muted">{grow_txt(v.get("prev_grow"))}</td>' if vcmp else '') +
                       f'<td class="r">{full}</td></tr>')
        out.append("</tbody></table>")
    if d["disks"]:
        out.append('<h3>Ổ cứng</h3><table><thead><tr><th>Ổ</th><th>Model</th><th class="r">Nhiệt TB</th>'
                   '<th class="r">Nhiệt max</th><th>Lúc</th><th class="r">Bad sector</th><th>Sức khoẻ</th></tr></thead><tbody>')
        for x in d["disks"]:
            bs = "–"
            if x["bad_last"] is not None:
                bs = str(x["bad_last"])
                if x["bad_first"] is not None and x["bad_last"] != x["bad_first"]:
                    bs = f"{x['bad_first']} → {x['bad_last']}"
            hot = "warn" if (x["temp_max"] or 0) >= 55 else ""
            out.append(f'<tr><td>{esc(x["name"])}</td><td class="muted">{esc(x["model"] or "")}</td>'
                       f'<td class="r">{num(x["temp_avg"])}°C</td><td class="r {hot}">{num(x["temp_max"])}°C</td>'
                       f'<td class="nw small">{esc(fmt_when(x["pk"][1], rep["tz"])) if x["pk"] else ""}</td>'
                       f'<td class="r {"warn" if x["bad_last"] else ""}">{bs}</td><td>{esc(x["health"] or x["status"] or "")}</td></tr>')
        out.append("</tbody></table>")
    lines = []
    for r in d["raids"]:
        lines.append(f"RAID {r['name']}: {r['status'] or '–'}" + (" (có lúc bất thường)" if r["bad"] else ""))
    lines.append("Nguồn: " + ("có lúc báo lỗi" if d["power_bad"] else "bình thường"))
    lines.append("Quạt: " + ("có lúc báo lỗi" if d["fan_bad"] else "bình thường"))
    if d["upgrade"]:
        lines.append("Có bản cập nhật DSM mới")
    if d["reboots"]:
        lines.append(f"Khởi động lại {d['reboots']} lần")
    out.append('<p class="small">' + " · ".join(esc(x) for x in lines) + "</p></section>")
    return "".join(out)


CSS = """
*{box-sizing:border-box}
:root{--text:#16181d;--muted:#687080;--line:#e3e6ea;--ok:#1a9e5c;--warn:#c27a00;--bad:#d93036;--rx:#2f7de1}
body{margin:0;background:#e9ecf0;color:var(--text);font:13px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}
.toolbar{position:sticky;top:0;z-index:5;display:flex;gap:10px;align-items:center;padding:8px 14px;background:#fff;
  border-bottom:1px solid var(--line)}
.toolbar .grow{flex:1}.tb-hint{color:var(--muted);font-size:12px}
.tb-btn{border:1px solid var(--line);background:#fff;border-radius:8px;padding:6px 12px;font:inherit;cursor:pointer;
  color:inherit;text-decoration:none}
.tb-btn.primary{background:#16181d;color:#fff;border-color:#16181d}
.tb-form input{font:inherit;padding:5px 8px;border:1px solid var(--line);border-radius:8px}
.doc{max-width:210mm;margin:16px auto}
.page{background:#fff;padding:14mm 14mm 12mm;margin:0 0 14px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
h1{font-size:22px;margin:26px 0 18px;text-align:center;text-transform:uppercase;letter-spacing:.02em}
h2{font-size:17px;margin:0 0 4px;padding-bottom:6px;border-bottom:2px solid var(--text)}
section h2:not(:first-child),h2.mt{margin-top:22px}
h3{font-size:13px;margin:16px 0 6px;color:#333}
.sub{color:var(--muted);margin:2px 0 10px}
.letterhead{display:flex;gap:16px;align-items:center;padding-bottom:12px;border-bottom:1px solid #d5d9df}
.letterhead img{height:78px;width:auto;flex:none}
.lh-text{font-size:12.5px;line-height:1.55}.lh-text b{font-weight:600}
.lh-name{font-weight:800;font-size:15px;text-transform:uppercase;letter-spacing:.01em;margin-bottom:2px}
.letterhead.small{border:none;padding:0;margin-top:6px}.letterhead.small img{height:52px}
.letterhead.small .lh-name{font-size:13px}
.tile em{display:block;font-style:normal;font-size:10.5px;color:var(--muted)}
.cover .kv{display:grid;gap:6px;margin-bottom:16px}
.cover .kv div{display:flex;gap:10px}.cover .kv span{width:130px;color:var(--muted)}
.summary{font-size:15px;padding:12px 14px;background:#f4f6f9;border-left:4px solid var(--text);margin:10px 0 14px}
.partial{color:var(--warn);margin-bottom:8px}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:8px 0}
.tile{border:1px solid var(--line);border-radius:8px;padding:8px 10px}
.tile span{display:block;color:var(--muted);font-size:11px}.tile b{font-size:16px}
table{width:100%;border-collapse:collapse;margin:4px 0 6px;font-size:12px}
th,td{text-align:left;padding:5px 6px;border-bottom:1px solid var(--line);vertical-align:top}
thead th{font-size:11px;color:var(--muted);font-weight:600;border-bottom:1px solid #c9ced6}
.r{text-align:right}.nw{white-space:nowrap}.muted{color:var(--muted)}.small{font-size:11.5px}
td.warn{color:var(--warn);font-weight:600}td.bad{color:var(--bad);font-weight:600}
tr.maint td{color:var(--muted)}
.kvt th{width:200px;color:var(--muted);font-weight:500;font-size:12px}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px}
.dot.ok{background:var(--ok)}.dot.warn{background:var(--warn)}.dot.bad{background:var(--bad)}
.cmp{display:block;font-size:10.5px;color:var(--muted)}.cmp.good{color:var(--ok)}.cmp.bad{color:var(--bad)}
.cmpline .cmp{display:inline}
.tag{display:inline-block;font-size:10px;padding:0 5px;border-radius:4px;background:#eef0f3;color:var(--muted);margin-left:4px}
.legend{display:flex;gap:14px;font-size:11px;color:var(--muted);margin-bottom:2px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:-1px}
.chart{width:100%;height:auto;display:block}
.chart .grid{stroke:#eceef1;stroke-width:1}.chart .ax{font-size:9px;fill:#8b93a1}
.note{min-height:16mm;border:1px dashed #c9ced6;border-radius:8px;padding:10px 12px;white-space:pre-wrap;outline:none}
.note:empty:before{content:attr(data-ph);color:var(--muted)}
.note.ro{border:none;padding:0;min-height:0}.note.ro:empty{display:none}
.sugg{margin:8px 0 12px;padding-left:20px}
.sugg.one{list-style:none;padding-left:0}
.work td.wk{white-space:pre-wrap}.work .nw{width:52px;white-space:nowrap}
.work+h2{margin-top:18px}
.sg{margin:0 0 8px;padding:6px 8px;border-radius:8px;border:1px solid transparent}
.sg-text{white-space:pre-wrap;outline:none}
.sg-text[contenteditable="true"]{background:#fff;border:1px dashed #9aa3b0;border-radius:6px;padding:4px 6px}
.sg.st-new{background:#fff8e6;border-color:#f0dfb0}
.sg.st-del .sg-text{text-decoration:line-through;color:var(--muted)}
.sg-btns{display:flex;gap:6px;margin-top:4px}
.sg-btns button{font:inherit;font-size:11.5px;padding:2px 10px;border:1px solid var(--line);border-radius:6px;background:#fff;cursor:pointer}
.sg-btns [data-a="undo"]{display:none}.sg.st-del .sg-btns button{display:none}.sg.st-del .sg-btns [data-a="undo"]{display:inline-block}
.sg.st-ok [data-a="ok"],.sg.st-edit [data-a="ok"]{display:none}
.sg-bar{display:flex;gap:8px;align-items:center;margin:6px 0}
.contact{margin-top:18px;padding-top:10px;border-top:1px solid var(--line)}
.c-title{font-weight:700;margin-bottom:4px}
.foot{margin-top:24px;color:var(--muted);font-size:10.5px}
@page{size:A4;margin:12mm}
@media print{
  body{background:#fff}.no-print{display:none!important}.doc{margin:0;max-width:none}
  .page{box-shadow:none;padding:0;margin:0 0 8mm}.page.last{break-before:page}
  table,tr,.tiles,.chart,.blk{break-inside:avoid}h2,h3{break-after:avoid}
  .note{border:none;padding:0}.note:empty{display:none}
  .sg{background:none!important;border:none!important;padding:0;margin-bottom:6px}.sg.st-del{display:none}
  .sg-empty h2.sg-h,.sg-empty .sugg{display:none}
}
@media (max-width:700px){.tiles{grid-template-columns:repeat(2,1fr)}.page{padding:16px}.tb-hint{display:none}}
"""
