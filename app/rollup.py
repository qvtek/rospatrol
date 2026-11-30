"""Tổng hợp số liệu theo ngày (giờ địa phương) để làm báo cáo tháng, so sánh tháng/năm.

Mẫu chi tiết chỉ giữ RETENTION_DAYS ngày (mặc định 14); bảng `daily` mỗi thiết bị mỗi ngày một dòng,
rất nhẹ nên giữ lâu (DAILY_RETENTION_DAYS, mặc định 1100 ngày ≈ 3 năm).

kind:
- router: bảng samples (online, cpu, mem_pct, temp, rx/tx_bps, latency_ms)
- nas:    bảng nas_samples, gồm cả NAS và AP (thêm clients, util, noise, vol_pct, disk_temp, aps_up)
- target: bảng target_samples (thiết bị/WAN router tự ping: ok, rtt, loss)

Ngày hôm nay được tính lại mỗi giờ; ngày đã qua tính lại lần cuối khi sang ngày mới.
"""
import json
import time
from datetime import datetime, timedelta

DAILY_SCHEMA = """
CREATE TABLE IF NOT EXISTS daily (
    kind TEXT NOT NULL, dev_id INTEGER NOT NULL, day TEXT NOT NULL,
    samples INTEGER, online INTEGER, uptime_pct REAL, outages INTEGER, down_s REAL, longest_down_s REAL,
    cpu_avg REAL, cpu_max REAL, mem_avg REAL, mem_max REAL, temp_avg REAL, temp_max REAL,
    rx_avg REAL, rx_max REAL, tx_avg REAL, tx_max REAL, rx_bytes REAL, tx_bytes REAL,
    extra TEXT, updated REAL,
    PRIMARY KEY (kind, dev_id, day)
);
CREATE INDEX IF NOT EXISTS idx_daily_day ON daily(day);
"""
COLS = ["kind", "dev_id", "day", "samples", "online", "uptime_pct", "outages", "down_s", "longest_down_s",
        "cpu_avg", "cpu_max", "mem_avg", "mem_max", "temp_avg", "temp_max",
        "rx_avg", "rx_max", "tx_avg", "tx_max", "rx_bytes", "tx_bytes", "extra", "updated"]

SOURCES = {
    "router": ("samples", "router_id", "online", ["cpu", "mem_pct", "temp", "rx_bps", "tx_bps", "latency_ms",
                                                   "dhcp", "wifi"]),
    "nas": ("nas_samples", "nas_id", "online", ["cpu", "mem_pct", "temp", "rx_bps", "tx_bps", "vol_pct", "disk_temp",
                                                 "clients", "util", "noise", "aps_up"]),
    "target": ("target_samples", "target_id", "ok", ["rtt", "loss"]),
}


def ensure_schema(store):
    with store.lock:
        store.db.executescript(DAILY_SCHEMA)
        store.db.commit()


def _avg(xs):
    return round(sum(xs) / len(xs), 2) if xs else None


def _max(xs):
    return round(max(xs), 2) if xs else None


def _min(xs):
    return round(min(xs), 2) if xs else None


def summarize(rows, poll_interval, day_end):
    """rows: [(ts, online, {cột: giá trị})] đã sắp theo ts. Trả về dict một dòng daily (chưa có kind/dev_id/day)."""
    if not rows:
        return None
    cap = max(poll_interval * 2.5, 90)  # khoảng trống dài hơn coi như mất số liệu, không cộng dồn
    n = len(rows)
    on = 0
    outages = 0
    down_s = 0.0
    longest = 0.0
    cur_down = 0.0
    rx_bytes = tx_bytes = 0.0
    prev_on = None
    vals = {}
    for i, (ts, ok, v) in enumerate(rows):
        nxt = rows[i + 1][0] if i + 1 < n else min(day_end, ts + poll_interval)
        dur = max(0.0, min(nxt - ts, cap))
        if ok:
            on += 1
            if cur_down:
                longest = max(longest, cur_down)
                cur_down = 0.0
            if v.get("rx_bps") is not None:
                rx_bytes += v["rx_bps"] * dur / 8
            if v.get("tx_bps") is not None:
                tx_bytes += v["tx_bps"] * dur / 8
            for k, x in v.items():
                if x is not None:
                    vals.setdefault(k, []).append(x)
        else:
            down_s += dur
            cur_down += dur
            if prev_on is not False:
                outages += 1
        prev_on = bool(ok)
    longest = max(longest, cur_down)
    g = lambda k: vals.get(k, [])  # noqa: E731
    return {
        "samples": n, "online": on, "uptime_pct": round(on * 100 / n, 3), "outages": outages,
        "down_s": round(down_s), "longest_down_s": round(longest),
        "cpu_avg": _avg(g("cpu")), "cpu_max": _max(g("cpu")),
        "mem_avg": _avg(g("mem_pct")), "mem_max": _max(g("mem_pct")),
        "temp_avg": _avg(g("temp")), "temp_max": _max(g("temp")),
        "rx_avg": _avg(g("rx_bps")), "rx_max": _max(g("rx_bps")),
        "tx_avg": _avg(g("tx_bps")), "tx_max": _max(g("tx_bps")),
        "rx_bytes": round(rx_bytes), "tx_bytes": round(tx_bytes),
        "_vals": vals,
    }


def _extra(kind, vals):
    g = lambda k: vals.get(k, [])  # noqa: E731
    if kind == "router":
        e = {"latency_avg": _avg(g("latency_ms")), "latency_max": _max(g("latency_ms")),
             "dhcp_avg": _avg(g("dhcp")), "dhcp_max": _max(g("dhcp")),
             "wifi_avg": _avg(g("wifi")), "wifi_max": _max(g("wifi"))}
    elif kind == "nas":
        e = {"vol_pct_max": _max(g("vol_pct")), "vol_pct_last": g("vol_pct")[-1] if g("vol_pct") else None,
             "disk_temp_max": _max(g("disk_temp")), "clients_avg": _avg(g("clients")),
             "clients_max": _max(g("clients")), "util_avg": _avg(g("util")), "util_max": _max(g("util")),
             "noise_max": _max(g("noise")), "aps_up_min": _min(g("aps_up"))}
    else:
        e = {"rtt_avg": _avg(g("rtt")), "rtt_max": _max(g("rtt")), "loss_avg": _avg(g("loss"))}
    return json.dumps({k: v for k, v in e.items() if v is not None}, separators=(",", ":"))


def day_bounds(day, tz):
    d = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=tz)
    return d.timestamp(), (d + timedelta(days=1)).timestamp()


def day_of(ts, tz):
    return datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d")


def rollup_day(store, day, tz, poll_interval):
    """Tính lại mọi thiết bị cho một ngày. Trả về số dòng ghi."""
    t0, t1 = day_bounds(day, tz)
    now = time.time()
    out = []
    for kind, (table, idcol, okcol, cols) in SOURCES.items():
        with store.lock:
            existing = {r[1] for r in store.db.execute(f"PRAGMA table_info({table})")}
            use = [c for c in cols if c in existing]
            cur = store.db.execute(
                f"SELECT {idcol}, ts, {okcol}{''.join(', ' + c for c in use)} FROM {table} "
                f"WHERE ts>=? AND ts<? ORDER BY {idcol}, ts", (t0, t1))
            data = cur.fetchall()
        by_dev = {}
        for row in data:
            by_dev.setdefault(row[0], []).append((row[1], row[2], dict(zip(use, row[3:]))))
        for dev, rows in by_dev.items():
            s = summarize(rows, poll_interval, t1)
            if not s:
                continue
            vals = s.pop("_vals")
            s.update({"kind": kind, "dev_id": dev, "day": day, "extra": _extra(kind, vals), "updated": now})
            out.append(tuple(s.get(c) for c in COLS))
    if out:
        with store.lock:
            store.db.executemany(f"INSERT OR REPLACE INTO daily ({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))})",
                                 out)
            store.db.commit()
    return len(out)


def backfill(store, tz, poll_interval):
    """Lần đầu chạy: tổng hợp mọi ngày còn mẫu chi tiết mà bảng daily chưa có."""
    with store.lock:
        firsts = [store.db.execute(f"SELECT MIN(ts) FROM {t}").fetchone()[0] for t, *_ in SOURCES.values()]
        have = {r[0] for r in store.db.execute("SELECT DISTINCT day FROM daily")}
    firsts = [f for f in firsts if f]
    if not firsts:
        return 0
    d = datetime.fromtimestamp(min(firsts), tz).date()
    today = datetime.now(tz).date()
    n = 0
    while d <= today:
        day = d.strftime("%Y-%m-%d")
        if day not in have or d >= today - timedelta(days=1):
            n += rollup_day(store, day, tz, poll_interval)
        d += timedelta(days=1)
    return n


def cleanup(store, keep_days):
    if keep_days <= 0:
        return
    cutoff = (datetime.now() - timedelta(days=keep_days)).strftime("%Y-%m-%d")
    store._q("DELETE FROM daily WHERE day<?", (cutoff,), commit=True)


def forget(store, kind, dev_id):
    store._q("DELETE FROM daily WHERE kind=? AND dev_id=?", (kind, dev_id), commit=True)


def query(store, kind=None, dev_id=None, day_from=None, day_to=None):
    sql, args = "SELECT * FROM daily WHERE 1=1", []
    for col, val, op in (("kind", kind, "="), ("dev_id", dev_id, "="), ("day", day_from, ">="), ("day", day_to, "<=")):
        if val is not None:
            sql += f" AND {col}{op}?"
            args.append(val)
    sql += " ORDER BY kind, dev_id, day"
    rows = []
    for r in store._q(sql, args).fetchall():
        d = dict(r)
        try:
            d["extra"] = json.loads(d.get("extra") or "{}")
        except ValueError:
            d["extra"] = {}
        rows.append(d)
    return rows


class Roller:
    """Gọi tick() trong vòng poll: mỗi giờ tính lại hôm nay; sang ngày mới thì chốt hôm qua."""

    def __init__(self, store, tz, poll_interval, keep_days=1100):
        self.store, self.tz, self.poll, self.keep = store, tz, poll_interval, keep_days
        self.last = time.time()  # start() (backfill) đã tính hôm nay; tick đầu tiên đợi 1 giờ
        self.last_day = day_of(self.last, tz)
        ensure_schema(store)

    def start(self):
        try:
            n = backfill(self.store, self.tz, self.poll)
            if n:
                print(f"[rollup] tổng hợp sẵn {n} dòng theo ngày từ lịch sử có sẵn", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[rollup] backfill lỗi: {e!r}", flush=True)
        self.last = time.time()
        self.last_day = day_of(self.last, self.tz)

    def tick(self, now=None):
        now = now or time.time()
        today = day_of(now, self.tz)
        if now - self.last < 3600 and today == self.last_day:
            return
        try:
            if self.last_day and self.last_day != today:
                rollup_day(self.store, self.last_day, self.tz, self.poll)  # chốt ngày vừa qua
            rollup_day(self.store, today, self.tz, self.poll)
            cleanup(self.store, self.keep)
        except Exception as e:  # noqa: BLE001
            print(f"[rollup] lỗi: {e!r}", flush=True)
        self.last, self.last_day = now, today
