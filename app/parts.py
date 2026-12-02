"""Số liệu theo ngày của từng phần trong thiết bị, để làm báo cáo tháng.

Bảng `daily` (rollup.py) tính lại được từ mẫu chi tiết. Còn mấy thứ dưới đây không lưu mẫu chi tiết
(từng cổng, từng AP/radio/SSID, từng ổ, IP công cộng, firmware, giờ cao điểm), nên phải cộng dồn
ngay lúc đọc: mỗi lần đọc xong gọi feed_*(), cứ khoảng 1 phút ghi xuống bảng `daily_parts` một lần.
Khởi động lại thì nạp số đã ghi của hôm nay lên rồi cộng tiếp (mất tối đa khoảng 1 phút số liệu).

Mỗi dòng: (kind, dev_id, day, part) -> data JSON. kind: router | nas (gồm cả AP, giống bảng daily).
part:
- "_state":  thông tin chung trong ngày (phiên bản, firmware, IP công cộng, số lần đổi IP, khởi động lại...)
- "_hours":  theo từng giờ trong ngày {"0".."23": {chỉ số: thống kê}} để tìm giờ cao điểm
- "if:<tên>":    từng cổng mạng (router, NAS, AP hãng khác)
- "disk:<id>", "raid:<tên>", "vol:<tên>": NAS
- "ap:<MAC>", "radio:<MAC AP>/<số>", "ssid:<tên>", "band:<2.4G|5G|6G>": AP Wi-Fi (tên AP lưu trong "name")

Thống kê một chỉ số là mảng [tổng, số lần, lớn nhất, nhỏ nhất]; trung bình = tổng / số lần.
"pk": {chỉ số: [giá trị cao nhất trong ngày, ts lúc đó]} để báo cáo ghi được cao nhất lúc nào.
"""
import hashlib
import json
import threading
import time
from datetime import datetime, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_parts (
    kind TEXT NOT NULL, dev_id INTEGER NOT NULL, day TEXT NOT NULL, part TEXT NOT NULL,
    data TEXT, updated REAL,
    PRIMARY KEY (kind, dev_id, day, part)
);
CREATE INDEX IF NOT EXISTS idx_daily_parts_day ON daily_parts(day);
"""

MAX_IPS = 20          # số IP công cộng khác nhau giữ lại trong một ngày
MAX_CLIENT_IDS = 3000  # số client Wi-Fi khác nhau đếm trong một ngày


def stat(d, key, v):
    """Cộng một giá trị vào thống kê [tổng, số lần, lớn nhất, nhỏ nhất]."""
    if v is None:
        return
    try:
        v = round(float(v), 2)
    except (TypeError, ValueError):
        return
    s = d.get(key)
    if not s:
        d[key] = [round(v, 3), 1, v, v]
        return
    s[0] = round(s[0] + v, 3)
    s[1] += 1
    s[2] = v if s[2] is None else max(s[2], v)
    s[3] = v if s[3] is None else min(s[3], v)


def peak(d, key, v, ts):
    """Giữ giá trị cao nhất trong ngày kèm thời điểm: d["pk"][key] = [giá trị, ts]."""
    if v is None or ts is None:
        return
    try:
        v = round(float(v), 2)
    except (TypeError, ValueError):
        return
    pk = d.setdefault("pk", {})
    if key not in pk or v > pk[key][0]:
        pk[key] = [v, int(ts)]


def avg(s):
    return round(s[0] / s[1], 2) if s and s[1] else None


def add(d, key, v):
    if v:
        d[key] = round(d.get(key, 0) + v)


def first_last(d, key, v):
    """Giữ giá trị đầu ngày (key_first) và giá trị mới nhất (key)."""
    if v in (None, ""):
        return
    d.setdefault(key + "_first", v)
    d[key] = v


def counter(d, key, raw):
    """Bộ đếm tăng dần của thiết bị (vd. link-downs): cộng phần tăng; bộ đếm về 0 (khởi động lại) thì cộng cả số mới."""
    if raw is None:
        return
    last = d.get("_" + key)
    if last is not None:
        inc = raw - last if raw >= last else raw
        if inc:
            d[key] = d.get(key, 0) + inc
    d["_" + key] = raw


BUSY_UTIL = 50  # % bận kênh từ ngưỡng này trở lên thì tính là nghẽn (busy_s trong radio:)

class PartLog:
    def __init__(self, store, tz, poll_interval):
        self.store, self.tz, self.poll = store, tz, poll_interval
        self.cap = max(poll_interval * 2.5, 90)  # khoảng trống dài hơn coi như mất số liệu
        self.lock = threading.Lock()
        self.acc = {}        # (kind, dev, day) -> {part: data}
        self.dirty = set()   # (kind, dev, day, part)
        self.last_ts = {}    # (kind, dev) -> ts lần đọc trước (tính dung lượng = tốc độ x thời gian)
        self.last_flush = time.time()
        with store.lock:
            store.db.executescript(SCHEMA)
            store.db.commit()

    # ---------- nội bộ ----------
    def _day_hour(self, ts):
        d = datetime.fromtimestamp(ts, self.tz)
        return d.strftime("%Y-%m-%d"), str(d.hour)

    def _dev(self, kind, dev, day):
        key = (kind, dev, day)
        parts = self.acc.get(key)
        if parts is None:
            parts = {}
            for r in self.store._q("SELECT part, data FROM daily_parts WHERE kind=? AND dev_id=? AND day=?",
                                   (kind, dev, day)).fetchall():
                try:
                    parts[r["part"]] = json.loads(r["data"] or "{}")
                except ValueError:
                    pass
            self.acc[key] = parts
        return parts

    def _part(self, kind, dev, day, part):
        self.dirty.add((kind, dev, day, part))
        return self._dev(kind, dev, day).setdefault(part, {})

    def _dt(self, kind, dev, ts):
        last = self.last_ts.get((kind, dev))
        self.last_ts[(kind, dev)] = ts
        if last is None or ts <= last:
            return float(self.poll)
        return min(ts - last, self.cap)

    def _iface(self, p, i, dt):
        """Một cổng mạng: tỉ lệ thời gian lên (running/up), dung lượng, tốc độ TB/cao nhất, số lần rớt link."""
        p["n"] = p.get("n", 0) + 1
        up = i.get("running") if "running" in i else i.get("up")
        if up:
            p["up"] = p.get("up", 0) + 1
        for k in ("type", "comment"):
            if i.get(k):
                p[k] = i[k]
        for k in ("rx_bps", "tx_bps"):
            v = i.get(k)
            if v is not None:
                stat(p, k[:2], v)
                add(p, k[:2] + "_bytes", v * dt / 8)
        counter(p, "link_downs", i.get("link_downs"))

    def _hours(self, kind, dev, day, hour, **vals):
        h = self._part(kind, dev, day, "_hours").setdefault(hour, {})
        for k, v in vals.items():
            stat(h, k, v)

    # ---------- router ----------
    def feed_router(self, rid, res):
        if not res or not res.get("ok"):
            self.last_ts.pop(("router", rid), None)
            return
        ts = res.get("ts") or time.time()
        day, hour = self._day_hour(ts)
        with self.lock:
            dt = self._dt("router", rid, ts)
            st = self._part("router", rid, day, "_state")
            for k in ("identity", "model", "model_code", "serial", "arch", "wan_iface", "dns_name"):
                if res.get(k):
                    st[k] = res[k]
            first_last(st, "version", res.get("version"))
            first_last(st, "firmware", res.get("firmware"))
            st["fw_upgrade"] = res.get("fw_upgrade")
            ip = res.get("public_ip")
            if ip:
                ips = st.setdefault("public_ips", [])
                if st.get("public_ip") and ip != st["public_ip"]:
                    st["ip_changes"] = st.get("ip_changes", 0) + 1
                if ip not in ips and len(ips) < MAX_IPS:
                    ips.append(ip)
                st["public_ip"] = ip
            up = res.get("uptime_s")
            if up is not None:
                if st.get("_uptime") is not None and up + self.poll < st["_uptime"]:
                    st["reboots"] = st.get("reboots", 0) + 1
                st["_uptime"] = up
            mem = res.get("mem_used") * 100 / res["mem_total"] if res.get("mem_total") and res.get("mem_used") is not None else None
            self._hours("router", rid, day, hour, cpu=res.get("cpu"), rx=res.get("rx_bps"), tx=res.get("tx_bps"),
                        dhcp=res.get("dhcp_leases"), wifi=res.get("wifi_clients"), mem=mem, temp=res.get("temp"))
            for k, v in (("cpu", res.get("cpu")), ("mem", mem), ("temp", res.get("temp")), ("dhcp", res.get("dhcp_leases")),
                         ("wifi", res.get("wifi_clients")), ("rx", res.get("rx_bps")), ("tx", res.get("tx_bps"))):
                peak(st, k, v, ts)
            for i in res.get("interfaces") or []:
                if i.get("disabled") or not i.get("name"):
                    continue
                self._iface(self._part("router", rid, day, "if:" + i["name"]), i, dt)

    # ---------- NAS / AP ----------
    def feed_snmp(self, dev, res):
        did = dev["id"]
        if not res or not res.get("ok"):
            self.last_ts.pop(("nas", did), None)
            return
        ts = res.get("ts") or time.time()
        day, hour = self._day_hour(ts)
        with self.lock:
            dt = self._dt("nas", did, ts)
            st = self._part("nas", did, day, "_state")
            st["dev_kind"] = dev.get("kind") or "nas"
            for k in ("model", "serial", "vendor", "vendor_name", "cluster_name", "vc_ip", "conductor"):
                if res.get(k):
                    st[k] = res[k]
            first_last(st, "os", res.get("os"))
            up = res.get("uptime_s")
            if up is not None:
                if st.get("_uptime") is not None and up + self.poll < st["_uptime"]:
                    st["reboots"] = st.get("reboots", 0) + 1
                st["_uptime"] = up
            for k in ("cpu", "temp", "clients", "util", "rx_bps", "tx_bps", "mem_pct"):
                peak(st, k.replace("_bps", "").replace("_pct", ""), res.get(k), ts)
            if (dev.get("kind") or "nas") == "ap":
                self._ap(did, day, hour, st, res, dt, ts)
            else:
                self._nas(did, day, hour, st, res, ts)
            for i in res.get("interfaces") or []:
                if i.get("name"):
                    self._iface(self._part("nas", did, day, "if:" + i["name"]), i, dt)

    def _nas(self, did, day, hour, st, res, ts):
        st["n"] = st.get("n", 0) + 1
        if res.get("upgrade") is not None:
            st["upgrade"] = res["upgrade"]
        if res.get("sys_status") not in (None, 1):
            st["sys_bad"] = st.get("sys_bad", 0) + 1
        for k in ("power_ok", "fan_sys_ok", "fan_cpu_ok"):
            if res.get(k) is False:
                st[k.replace("_ok", "_bad")] = st.get(k.replace("_ok", "_bad"), 0) + 1
        stat(st, "temp", res.get("temp"))
        self._hours("nas", did, day, hour, cpu=res.get("cpu"), rx=res.get("rx_bps"), tx=res.get("tx_bps"))
        for d in res.get("disks") or []:
            p = self._part("nas", did, day, "disk:" + str(d.get("id")))
            p["n"] = p.get("n", 0) + 1
            for k in ("name", "model", "type", "role"):
                if d.get(k):
                    p[k] = d[k]
            stat(p, "temp", d.get("temp"))
            peak(p, "temp", d.get("temp"), ts)
            first_last(p, "bad_sectors", d.get("bad_sectors"))
            first_last(p, "remain_life", d.get("remain_life"))
            first_last(p, "status", d.get("status_text"))
            first_last(p, "health", d.get("health_text"))
            if d.get("status") not in (None, 1) or (d.get("health") or 1) > 1:
                p["bad"] = p.get("bad", 0) + 1
        for r in res.get("raids") or []:
            p = self._part("nas", did, day, "raid:" + str(r.get("name")))
            p["n"] = p.get("n", 0) + 1
            first_last(p, "status", r.get("status_text"))
            if r.get("status") not in (None, 1):
                p["bad"] = p.get("bad", 0) + 1
            if r.get("total"):
                p["total"] = r["total"]
        for v in res.get("volumes") or []:
            p = self._part("nas", did, day, "vol:" + str(v.get("name")))
            p["total"] = v.get("total")
            first_last(p, "used", v.get("used"))
            if v.get("total"):
                stat(p, "pct", v["used"] * 100 / v["total"])

    def _ap(self, did, day, hour, st, res, dt, ts):
        stat(st, "aps_up", res.get("aps_up"))
        if res.get("aps_total"):
            st["aps_total"] = res["aps_total"]
        stat(st, "clients", res.get("clients"))
        self._hours("nas", did, day, hour, clients=res.get("clients"), util=res.get("util"),
                    rx=res.get("rx_bps"), tx=res.get("tx_bps"), cpu=res.get("cpu"))
        bands = {}
        for ap in res.get("aps") or []:
            # khoá theo MAC: đổi tên AP giữa tháng không bị tách thành 2 dòng; tên mới nhất lưu ở "name"
            key = ap.get("mac") or ap.get("name")
            p = self._part("nas", did, day, "ap:" + str(key))
            p["n"] = p.get("n", 0) + 1
            if ap.get("name") and ap.get("name") != ap.get("mac"):
                p["name"] = ap["name"]
            if ap.get("up"):
                p["up"] = p.get("up", 0) + 1
            for k in ("mac", "model", "ip", "serial"):
                if ap.get(k):
                    p[k] = ap[k]
            stat(p, "clients", ap.get("clients"))
            peak(p, "clients", ap.get("clients"), ts)
            stat(p, "cpu", ap.get("cpu"))
            stat(p, "mem", ap.get("mem_pct"))
            for k in ("rx_bps", "tx_bps"):
                if ap.get(k) is not None:
                    stat(p, k[:2], ap[k])
                    add(p, k[:2] + "_bytes", ap[k] * dt / 8)
            if ap.get("uptime_s") is not None:
                if p.get("_uptime") is not None and ap["uptime_s"] + self.poll < p["_uptime"]:
                    p["reboots"] = p.get("reboots", 0) + 1
                p["_uptime"] = ap["uptime_s"]
            for rd in ap.get("radios") or []:
                r = self._part("nas", did, day, f"radio:{key}/{rd.get('index')}")
                r["n"] = r.get("n", 0) + 1
                r["band"] = rd.get("band")
                if rd.get("up"):
                    r["up"] = r.get("up", 0) + 1
                ch = rd.get("channel")
                if ch not in (None, ""):
                    chs = r.setdefault("channels", [])
                    if str(ch) not in chs and len(chs) < 20:
                        chs.append(str(ch))
                stat(r, "util", rd.get("util"))
                peak(r, "util", rd.get("util"), ts)
                # thời gian nghẽn: trung bình cả ngày tính luôn ban đêm nên luôn thấp, phải đếm số giây kênh bận >= 50%
                if (rd.get("util") or 0) >= BUSY_UTIL:
                    r["busy_s"] = round(r.get("busy_s", 0) + (dt or self.poll), 1)
                stat(r, "noise", rd.get("noise"))
                stat(r, "clients", rd.get("clients"))
                stat(r, "power", rd.get("power"))
                if ap.get("up") and rd.get("up") and rd.get("band"):
                    bands[rd["band"]] = bands.get(rd["band"], 0) + (rd.get("clients") or 0)
        for b, n in bands.items():
            stat(self._part("nas", did, day, "band:" + b), "clients", n)
        cl = res.get("clients_list") or []
        for s in res.get("ssids") or []:
            p = self._part("nas", did, day, "ssid:" + str(s.get("name")))
            p["n"] = p.get("n", 0) + 1
            if s.get("up"):
                p["up"] = p.get("up", 0) + 1
            stat(p, "clients", s.get("clients"))
            peak(p, "clients", s.get("clients"), ts)
            for b in ("2.4G", "5G", "6G"):
                nb = sum(1 for c in cl if c.get("ssid") == s.get("name") and c.get("band") == b)
                if nb:
                    stat(p, "clients_" + b, nb)
        if cl:
            # số máy khác nhau trong ngày: giữ mã băm ngắn của MAC, không giữ MAC thật
            ids = st.setdefault("client_ids", [])
            seen = set(ids)
            for c in cl:
                if c.get("mac") and len(ids) < MAX_CLIENT_IDS:
                    h = hashlib.sha1(c["mac"].encode()).hexdigest()[:8]
                    if h not in seen:
                        seen.add(h)
                        ids.append(h)
            st["unique_clients"] = len(ids)

    # ---------- ghi xuống DB ----------
    def flush(self, force=False):
        now = time.time()
        if not force and now - self.last_flush < 60:
            return
        today = datetime.fromtimestamp(now, self.tz).strftime("%Y-%m-%d")
        with self.lock:
            rows = []
            for kind, dev, day, part in self.dirty:
                data = self.acc.get((kind, dev, day), {}).get(part)
                if data is not None:
                    rows.append((kind, dev, day, part, json.dumps(data, separators=(",", ":"), ensure_ascii=False), now))
            self.dirty.clear()
            # ngày đã qua ghi xong thì bỏ khỏi bộ nhớ
            for key in [k for k in self.acc if k[2] < today]:
                del self.acc[key]
            self.last_flush = now
        if rows:
            with self.store.lock:
                self.store.db.executemany(
                    "INSERT OR REPLACE INTO daily_parts (kind, dev_id, day, part, data, updated) VALUES (?,?,?,?,?,?)",
                    rows)
                self.store.db.commit()

    def forget(self, kind, dev_id):
        with self.lock:
            for key in [k for k in self.acc if k[0] == kind and k[1] == dev_id]:
                del self.acc[key]
            self.dirty = {k for k in self.dirty if not (k[0] == kind and k[1] == dev_id)}
            self.last_ts.pop((kind, dev_id), None)
        self.store._q("DELETE FROM daily_parts WHERE kind=? AND dev_id=?", (kind, dev_id), commit=True)

    def cleanup(self, keep_days):
        if keep_days <= 0:
            return
        cutoff = (datetime.now(self.tz) - timedelta(days=keep_days)).strftime("%Y-%m-%d")
        self.store._q("DELETE FROM daily_parts WHERE day<?", (cutoff,), commit=True)

    def query(self, kind=None, dev_id=None, day_from=None, day_to=None, part=None):
        self.flush(force=True)
        sql, args = "SELECT kind, dev_id, day, part, data FROM daily_parts WHERE 1=1", []
        for col, val, op in (("kind", kind, "="), ("dev_id", dev_id, "="), ("day", day_from, ">="),
                             ("day", day_to, "<=")):
            if val is not None:
                sql += f" AND {col}{op}?"
                args.append(val)
        if part:
            sql += " AND part LIKE ?"
            args.append(part.replace("%", "") + "%")
        sql += " ORDER BY kind, dev_id, day, part"
        out = []
        for r in self.store._q(sql, args).fetchall():
            d = dict(r)
            try:
                data = json.loads(d.pop("data") or "{}")
            except ValueError:
                data = {}
            # bỏ trường nội bộ (_uptime, _link_downs...) và danh sách mã client
            d["data"] = {k: v for k, v in data.items() if not k.startswith("_") and k != "client_ids"}
            out.append(d)
        return out
