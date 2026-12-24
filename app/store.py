"""Lưu trữ SQLite: khách hàng, router, thiết bị cần ping, mẫu số liệu, nhật ký."""
import json
import os
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    contact TEXT DEFAULT '',
    phone TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    tg_chat TEXT DEFAULT '',
    created REAL
);
CREATE TABLE IF NOT EXISTS routers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    host TEXT NOT NULL,
    port INTEGER DEFAULT 8728,
    use_ssl INTEGER DEFAULT 0,
    username TEXT DEFAULT '',
    password TEXT DEFAULT '',
    wan_iface TEXT DEFAULT '',
    site TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    enabled INTEGER DEFAULT 1,
    alerts INTEGER DEFAULT 1,
    created REAL
);
CREATE TABLE IF NOT EXISTS targets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    router_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    address TEXT NOT NULL,
    kind TEXT DEFAULT 'device',
    interface TEXT DEFAULT '',
    routing_table TEXT DEFAULT '',
    enabled INTEGER DEFAULT 1,
    alerts INTEGER DEFAULT 1,
    created REAL
);
CREATE INDEX IF NOT EXISTS idx_targets ON targets(router_id);
CREATE TABLE IF NOT EXISTS samples (
    router_id INTEGER, ts REAL, online INTEGER, cpu REAL, mem_pct REAL, temp REAL,
    rx_bps REAL, tx_bps REAL, latency_ms REAL
);
CREATE INDEX IF NOT EXISTS idx_samples ON samples(router_id, ts);
CREATE TABLE IF NOT EXISTS target_samples (
    target_id INTEGER, ts REAL, ok INTEGER, rtt REAL, loss REAL
);
CREATE INDEX IF NOT EXISTS idx_tsamples ON target_samples(target_id, ts);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL, router_id INTEGER, level TEXT, kind TEXT, message TEXT
);
CREATE INDEX IF NOT EXISTS idx_events ON events(ts);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS nas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    host TEXT NOT NULL,
    port INTEGER DEFAULT 161,
    community TEXT DEFAULT '',
    site TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    customer_id INTEGER,
    enabled INTEGER DEFAULT 1,
    alerts INTEGER DEFAULT 1,
    maint_until REAL DEFAULT 0,
    created REAL
);
CREATE TABLE IF NOT EXISTS nas_samples (
    nas_id INTEGER, ts REAL, online INTEGER, cpu REAL, mem_pct REAL, temp REAL,
    rx_bps REAL, tx_bps REAL, vol_pct REAL, disk_temp REAL
);
CREATE INDEX IF NOT EXISTS idx_nas_samples ON nas_samples(nas_id, ts);
CREATE TABLE IF NOT EXISTS worklog (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    text TEXT NOT NULL,
    created REAL
);
CREATE INDEX IF NOT EXISTS idx_worklog ON worklog(customer_id, day);
CREATE TABLE IF NOT EXISTS cfgsnap (
    router_id INTEGER PRIMARY KEY,
    ts REAL,
    ts_full REAL,
    data TEXT,
    pending TEXT
);
CREATE TABLE IF NOT EXISTS secscan (
    router_id INTEGER NOT NULL,
    month TEXT NOT NULL,
    ts REAL,
    data TEXT,
    PRIMARY KEY (router_id, month)
);
CREATE TABLE IF NOT EXISTS techs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    pw_hash TEXT NOT NULL,
    name TEXT DEFAULT '',
    phone TEXT DEFAULT '',
    enabled INTEGER DEFAULT 1,
    created REAL,
    last_login REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS viewers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    pw_hash TEXT NOT NULL,
    customer_id INTEGER NOT NULL,
    enabled INTEGER DEFAULT 1,
    created REAL,
    last_login REAL DEFAULT 0
);
"""

# cột thêm sau v0.1: (bảng, cột, kiểu)
MIGRATIONS = [
    ("routers", "customer_id", "INTEGER"),
    ("routers", "maint_until", "REAL DEFAULT 0"),
    ("events", "target_id", "INTEGER"),
    ("routers", "conn_type", "TEXT DEFAULT 'direct'"),
    ("routers", "wg_pubkey", "TEXT DEFAULT ''"),
    ("events", "nas_id", "INTEGER"),
    ("routers", "push_token", "TEXT DEFAULT ''"),
    ("nas", "kind", "TEXT DEFAULT 'nas'"),
    ("nas_samples", "clients", "INTEGER"),
    ("nas_samples", "util", "REAL"),
    ("nas_samples", "noise", "REAL"),
    ("nas_samples", "aps_up", "INTEGER"),
    ("samples", "dhcp", "INTEGER"),
    ("samples", "wifi", "INTEGER"),
    ("worklog", "author", "TEXT DEFAULT ''"),
]

ROUTER_FIELDS = ["name", "host", "port", "use_ssl", "username", "password", "wan_iface",
                 "site", "notes", "enabled", "alerts", "customer_id", "conn_type", "wg_pubkey", "push_token"]
CUSTOMER_FIELDS = ["name", "contact", "phone", "notes", "tg_chat"]
NAS_FIELDS = ["name", "host", "port", "community", "site", "notes", "customer_id", "enabled", "alerts", "kind"]
TARGET_FIELDS = ["router_id", "name", "address", "kind", "interface", "routing_table", "enabled", "alerts"]


class _Rows:
    def __init__(self, rows, lastrowid):
        self.rows = rows
        self.lastrowid = lastrowid

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class Store:
    def __init__(self, path, box):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.box = box
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)
            for table, col, typ in MIGRATIONS:
                cols = [r[1] for r in self.db.execute(f"PRAGMA table_info({table})")]
                if col not in cols:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
            # mã hoá mật khẩu còn để dạng chữ thường (DB từ v0.1)
            for r in self.db.execute("SELECT id, password FROM routers").fetchall():
                if r["password"] and not r["password"].startswith("enc1:"):
                    self.db.execute("UPDATE routers SET password=? WHERE id=?",
                                    (box.encrypt(r["password"]), r["id"]))
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('schema', '3')")
            self.db.commit()

    def _q(self, sql, args=(), commit=False):
        # Lấy hết kết quả ngay trong lúc giữ khoá: kết nối SQLite dùng chung cho nhiều luồng,
        # nếu fetch sau khi nhả khoá thì luồng khác chen vào làm kết quả rỗng/sai.
        with self.lock:
            cur = self.db.execute(sql, args)
            rows = cur.fetchall() if cur.description else []
            if commit:
                self.db.commit()
            return _Rows(rows, cur.lastrowid)

    def _insert(self, table, fields, data):
        cols = [f for f in fields if f in data]
        cur = self._q(
            f"INSERT INTO {table} ({','.join(cols)}, created) VALUES ({','.join('?' * len(cols))}, ?)",
            [data[c] for c in cols] + [time.time()], commit=True)
        return cur.lastrowid

    def _update(self, table, fields, rid, data):
        cols = [f for f in fields if f in data]
        if cols:
            self._q(f"UPDATE {table} SET {', '.join(c + '=?' for c in cols)} WHERE id=?",
                    [data[c] for c in cols] + [rid], commit=True)

    # ---------- khách hàng ----------
    def customers(self):
        return [dict(r) for r in self._q(
            """SELECT c.*, (SELECT COUNT(*) FROM routers r WHERE r.customer_id=c.id) AS router_count,
                      (SELECT COUNT(*) FROM nas n WHERE n.customer_id=c.id AND COALESCE(n.kind,'nas')='nas') AS nas_count,
                      (SELECT COUNT(*) FROM nas n WHERE n.customer_id=c.id AND n.kind='ap') AS ap_count
               FROM customers c ORDER BY c.name COLLATE NOCASE""").fetchall()]

    def customer(self, cid):
        r = self._q("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
        return dict(r) if r else None

    def add_customer(self, data):
        return self._insert("customers", CUSTOMER_FIELDS, data)

    def update_customer(self, cid, data):
        self._update("customers", CUSTOMER_FIELDS, cid, data)

    def delete_customer(self, cid):
        with self.lock:
            self.db.execute("UPDATE routers SET customer_id=NULL WHERE customer_id=?", (cid,))
            self.db.execute("UPDATE nas SET customer_id=NULL WHERE customer_id=?", (cid,))
            self.db.execute("DELETE FROM viewers WHERE customer_id=?", (cid,))
            self.db.execute("DELETE FROM worklog WHERE customer_id=?", (cid,))
            self.db.execute("DELETE FROM customers WHERE id=?", (cid,))
            self.db.commit()

    # ---------- việc đã làm ở từng khách (đưa vào báo cáo tháng) ----------
    def worklog(self, cid, day_from=None, day_to=None, limit=200):
        sql, args = "SELECT * FROM worklog WHERE customer_id=?", [cid]
        if day_from:
            sql += " AND day>=?"
            args.append(day_from)
        if day_to:
            sql += " AND day<=?"
            args.append(day_to)
        sql += " ORDER BY day DESC, id DESC LIMIT ?"
        args.append(limit)
        return [dict(r) for r in self._q(sql, args).fetchall()]

    def worklog_item(self, wid):
        r = self._q("SELECT * FROM worklog WHERE id=?", (wid,)).fetchone()
        return dict(r) if r else None

    def add_worklog(self, cid, day, text, author=""):
        return self._insert("worklog", ("customer_id", "day", "text", "author"),
                            {"customer_id": cid, "day": day, "text": text, "author": author})

    def update_worklog(self, wid, data):
        self._update("worklog", ("day", "text"), wid, data)

    def delete_worklog(self, wid):
        self._q("DELETE FROM worklog WHERE id=?", (wid,), commit=True)

    # ---------- router ----------
    def _router_out(self, row):
        r = dict(row)
        try:
            r["password"] = self.box.decrypt(r.get("password") or "")
        except ValueError:
            r["password"] = ""
            r["password_error"] = True
        return r

    def routers(self, only_enabled=False):
        sql = "SELECT * FROM routers" + (" WHERE enabled=1" if only_enabled else "")
        return [self._router_out(r) for r in self._q(sql + " ORDER BY name COLLATE NOCASE").fetchall()]

    def router(self, rid):
        r = self._q("SELECT * FROM routers WHERE id=?", (rid,)).fetchone()
        return self._router_out(r) if r else None

    def add_router(self, data):
        data = dict(data)
        if "password" in data:
            data["password"] = self.box.encrypt(data["password"])
        return self._insert("routers", ROUTER_FIELDS, data)

    def update_router(self, rid, data):
        data = dict(data)
        if "password" in data:
            data["password"] = self.box.encrypt(data["password"])
        self._update("routers", ROUTER_FIELDS, rid, data)

    def set_maintenance(self, router_ids, until):
        with self.lock:
            self.db.executemany("UPDATE routers SET maint_until=? WHERE id=?", [(until, i) for i in router_ids])
            self.db.commit()

    def delete_router(self, rid):
        with self.lock:
            tids = [r[0] for r in self.db.execute("SELECT id FROM targets WHERE router_id=?", (rid,))]
            self.db.executemany("DELETE FROM target_samples WHERE target_id=?", [(t,) for t in tids])
            self.db.execute("DELETE FROM targets WHERE router_id=?", (rid,))
            self.db.execute("DELETE FROM routers WHERE id=?", (rid,))
            self.db.execute("DELETE FROM secscan WHERE router_id=?", (rid,))
            self.db.execute("DELETE FROM cfgsnap WHERE router_id=?", (rid,))
            self.db.execute("DELETE FROM samples WHERE router_id=?", (rid,))
            self.db.execute("DELETE FROM events WHERE router_id=?", (rid,))
            self.db.commit()

    # ---------- thiết bị cần ping ----------
    def targets(self, router_id=None, only_enabled=False):
        sql, args = "SELECT * FROM targets WHERE 1=1", []
        if router_id is not None:
            sql += " AND router_id=?"
            args.append(router_id)
        if only_enabled:
            sql += " AND enabled=1"
        return [dict(r) for r in self._q(sql + " ORDER BY kind DESC, name COLLATE NOCASE", args).fetchall()]

    def target(self, tid):
        r = self._q("SELECT * FROM targets WHERE id=?", (tid,)).fetchone()
        return dict(r) if r else None

    def add_target(self, data):
        return self._insert("targets", TARGET_FIELDS, data)

    def update_target(self, tid, data):
        self._update("targets", TARGET_FIELDS, tid, data)

    def delete_target(self, tid):
        with self.lock:
            self.db.execute("DELETE FROM target_samples WHERE target_id=?", (tid,))
            self.db.execute("DELETE FROM targets WHERE id=?", (tid,))
            self.db.commit()

    def add_target_samples(self, rows):
        with self.lock:
            self.db.executemany("INSERT INTO target_samples VALUES (?,?,?,?,?)", rows)
            self.db.commit()

    def target_history(self, tid, hours, points=200):
        since = time.time() - hours * 3600
        bucket = max(30, int(hours * 3600 / points))
        rows = self._q(
            """SELECT CAST(ts/? AS INTEGER)*? AS t, AVG(ok) AS ok, AVG(rtt) AS rtt, AVG(loss) AS loss
               FROM target_samples WHERE target_id=? AND ts>=? GROUP BY t ORDER BY t""",
            (bucket, bucket, tid, since)).fetchall()
        return [dict(r) for r in rows]

    # ---------- mẫu số liệu ----------
    def add_sample(self, rid, st):
        mem_pct = None
        if st.get("mem_total") and st.get("mem_used") is not None:
            mem_pct = st["mem_used"] * 100 / st["mem_total"]
        # dhcp, wifi: chỉ lưu để làm báo cáo (số máy nhận IP, số client Wi-Fi của router)
        self._q("""INSERT INTO samples (router_id, ts, online, cpu, mem_pct, temp, rx_bps, tx_bps, latency_ms, dhcp, wifi)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (rid, st["ts"], 1 if st["ok"] else 0, st.get("cpu"), mem_pct, st.get("temp"),
                 st.get("rx_bps"), st.get("tx_bps"), st.get("latency_ms"), st.get("dhcp_leases"),
                 st.get("wifi_clients")), commit=True)

    def history(self, rid, hours, points=300):
        since = time.time() - hours * 3600
        bucket = max(30, int(hours * 3600 / points))
        rows = self._q(
            """SELECT CAST(ts/? AS INTEGER)*? AS t, AVG(online) AS online, AVG(cpu) AS cpu,
                      AVG(mem_pct) AS mem, MAX(temp) AS temp, AVG(rx_bps) AS rx, AVG(tx_bps) AS tx,
                      AVG(latency_ms) AS lat
               FROM samples WHERE router_id=? AND ts>=? GROUP BY t ORDER BY t""",
            (bucket, bucket, rid, since)).fetchall()
        return {"bucket": bucket, "rows": [dict(r) for r in rows]}

    def uptime_pct(self, hours=24):
        since = time.time() - hours * 3600
        rows = self._q("SELECT router_id, AVG(online)*100 AS pct FROM samples WHERE ts>=? GROUP BY router_id",
                       (since,)).fetchall()
        return {r["router_id"]: r["pct"] for r in rows}

    def downtime(self, since):
        """Số lần đọc lỗi và tổng số lần đọc của từng router từ mốc since."""
        rows = self._q("""SELECT router_id, SUM(1-online) AS bad, COUNT(*) AS n
                          FROM samples WHERE ts>=? GROUP BY router_id""", (since,)).fetchall()
        return {r["router_id"]: (r["bad"] or 0, r["n"]) for r in rows}

    # ---------- NAS ----------
    def _nas_out(self, row):
        n = dict(row)
        try:
            n["community"] = self.box.decrypt(n.get("community") or "")
        except ValueError:
            n["community"] = ""
            n["password_error"] = True
        return n

    def nas_list(self, only_enabled=False):
        sql = "SELECT * FROM nas" + (" WHERE enabled=1" if only_enabled else "")
        return [self._nas_out(r) for r in self._q(sql + " ORDER BY name COLLATE NOCASE").fetchall()]

    def nas(self, nid):
        r = self._q("SELECT * FROM nas WHERE id=?", (nid,)).fetchone()
        return self._nas_out(r) if r else None

    def add_nas(self, data):
        data = dict(data)
        if "community" in data:
            data["community"] = self.box.encrypt(data["community"])
        return self._insert("nas", NAS_FIELDS, data)

    def update_nas(self, nid, data):
        data = dict(data)
        if "community" in data:
            data["community"] = self.box.encrypt(data["community"])
        self._update("nas", NAS_FIELDS, nid, data)

    def set_nas_maintenance(self, ids, until):
        with self.lock:
            self.db.executemany("UPDATE nas SET maint_until=? WHERE id=?", [(until, i) for i in ids])
            self.db.commit()

    def delete_nas(self, nid):
        with self.lock:
            self.db.execute("DELETE FROM nas WHERE id=?", (nid,))
            self.db.execute("DELETE FROM nas_samples WHERE nas_id=?", (nid,))
            self.db.execute("DELETE FROM events WHERE nas_id=?", (nid,))
            self.db.commit()

    def add_nas_sample(self, nid, st):
        mem_pct = st.get("mem_pct")
        if mem_pct is None and st.get("mem_total") and st.get("mem_used") is not None:
            mem_pct = st["mem_used"] * 100 / st["mem_total"]
        self._q("""INSERT INTO nas_samples (nas_id, ts, online, cpu, mem_pct, temp, rx_bps, tx_bps, vol_pct, disk_temp,
                                            clients, util, noise, aps_up) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (nid, st["ts"], 1 if st["ok"] else 0, st.get("cpu"), mem_pct, st.get("temp"),
                 st.get("rx_bps"), st.get("tx_bps"), st.get("vol_pct"), st.get("disk_temp_max"),
                 st.get("clients"), st.get("util"), st.get("noise"), st.get("aps_up")), commit=True)

    def nas_history(self, nid, hours, points=300):
        since = time.time() - hours * 3600
        bucket = max(30, int(hours * 3600 / points))
        rows = self._q(
            """SELECT CAST(ts/? AS INTEGER)*? AS t, AVG(online) AS online, AVG(cpu) AS cpu, AVG(mem_pct) AS mem,
                      MAX(temp) AS temp, AVG(rx_bps) AS rx, AVG(tx_bps) AS tx, MAX(vol_pct) AS vol,
                      MAX(disk_temp) AS dtemp, AVG(clients) AS clients, MAX(clients) AS clients_max,
                      MAX(util) AS util, MAX(noise) AS noise, MIN(aps_up) AS aps_up
               FROM nas_samples WHERE nas_id=? AND ts>=? GROUP BY t ORDER BY t""",
            (bucket, bucket, nid, since)).fetchall()
        return {"bucket": bucket, "rows": [dict(r) for r in rows]}

    def nas_uptime_pct(self, hours=24):
        since = time.time() - hours * 3600
        rows = self._q("SELECT nas_id, AVG(online)*100 AS pct FROM nas_samples WHERE ts>=? GROUP BY nas_id",
                       (since,)).fetchall()
        return {r["nas_id"]: r["pct"] for r in rows}

    def nas_downtime(self, since):
        rows = self._q("""SELECT nas_id, SUM(1-online) AS bad, COUNT(*) AS n
                          FROM nas_samples WHERE ts>=? GROUP BY nas_id""", (since,)).fetchall()
        return {r["nas_id"]: (r["bad"] or 0, r["n"]) for r in rows}

    # ---------- tài khoản chỉ xem ----------
    def viewers(self, customer_id=None):
        sql = "SELECT id, username, customer_id, enabled, created, last_login FROM viewers"
        args = ()
        if customer_id:
            sql += " WHERE customer_id=?"
            args = (customer_id,)
        return [dict(r) for r in self._q(sql + " ORDER BY username COLLATE NOCASE", args).fetchall()]

    def viewer(self, vid=None, username=None):
        if username is not None:
            r = self._q("SELECT * FROM viewers WHERE username=?", (username,)).fetchone()
        else:
            r = self._q("SELECT * FROM viewers WHERE id=?", (vid,)).fetchone()
        return dict(r) if r else None

    def add_viewer(self, username, pw_hash, customer_id):
        with self.lock:
            cur = self.db.execute("INSERT INTO viewers (username, pw_hash, customer_id, created) VALUES (?,?,?,?)",
                                  (username, pw_hash, customer_id, time.time()))
            self.db.commit()
            return cur.lastrowid

    def update_viewer(self, vid, **kw):
        cols = [k for k in kw if k in ("pw_hash", "enabled", "last_login")]
        if cols:
            self._q(f"UPDATE viewers SET {', '.join(c + '=?' for c in cols)} WHERE id=?",
                    tuple(kw[c] for c in cols) + (vid,), commit=True)

    def delete_viewer(self, vid):
        self._q("DELETE FROM viewers WHERE id=?", (vid,), commit=True)

    # ---------- tài khoản kỹ thuật ----------
    def techs(self):
        return [dict(r) for r in self._q("SELECT id, username, name, phone, enabled, created, last_login FROM techs "
                                         "ORDER BY username COLLATE NOCASE").fetchall()]

    def tech(self, tid=None, username=None):
        if username is not None:
            r = self._q("SELECT * FROM techs WHERE username=?", (username,)).fetchone()
        else:
            r = self._q("SELECT * FROM techs WHERE id=?", (tid,)).fetchone()
        return dict(r) if r else None

    def add_tech(self, username, pw_hash, name="", phone=""):
        with self.lock:
            cur = self.db.execute("INSERT INTO techs (username, pw_hash, name, phone, created) VALUES (?,?,?,?,?)",
                                  (username, pw_hash, name, phone, time.time()))
            self.db.commit()
            return cur.lastrowid

    def update_tech(self, tid, **kw):
        cols = [k for k in kw if k in ("pw_hash", "enabled", "last_login", "name", "phone")]
        if cols:
            self._q(f"UPDATE techs SET {', '.join(c + '=?' for c in cols)} WHERE id=?",
                    tuple(kw[c] for c in cols) + (tid,), commit=True)

    def delete_tech(self, tid):
        self._q("DELETE FROM techs WHERE id=?", (tid,), commit=True)

    # ---------- nhật ký ----------
    def add_event(self, rid, level, kind, message, ts=None, target_id=None, nas_id=None):
        self._q("INSERT INTO events (ts, router_id, level, kind, message, target_id, nas_id) VALUES (?,?,?,?,?,?,?)",
                (ts or time.time(), rid, level, kind, message, target_id, nas_id), commit=True)

    def events(self, limit=200, rid=None, since=None, customer_id=None, nas_id=None):
        sql = """SELECT e.*, COALESCE(r.name, n.name) AS router_name,
                        COALESCE(r.customer_id, n.customer_id) AS customer_id FROM events e
                 LEFT JOIN routers r ON r.id=e.router_id LEFT JOIN nas n ON n.id=e.nas_id WHERE 1=1"""
        args = []
        if rid:
            sql += " AND e.router_id=?"
            args.append(rid)
        if nas_id:
            sql += " AND e.nas_id=?"
            args.append(nas_id)
        if customer_id:
            sql += " AND COALESCE(r.customer_id, n.customer_id)=?"
            args.append(customer_id)
        if since:
            sql += " AND e.ts>=?"
            args.append(since)
        sql += " ORDER BY e.ts DESC LIMIT ?"
        args.append(limit)
        return [dict(r) for r in self._q(sql, args).fetchall()]

    # ---------- quét bảo mật router (mỗi tháng giữ lần quét mới nhất) ----------
    def save_secscan(self, rid, month, ts, data):
        self._q("INSERT OR REPLACE INTO secscan (router_id, month, ts, data) VALUES (?,?,?,?)",
                (rid, month, ts, json.dumps(data, ensure_ascii=False)), commit=True)

    def secscan(self, rid, month=None):
        """Lần quét mới nhất của tháng (month=None: mới nhất mọi tháng). Trả dict hoặc None."""
        if month:
            r = self._q("SELECT data FROM secscan WHERE router_id=? AND month=?", (rid, month)).fetchone()
        else:
            r = self._q("SELECT data FROM secscan WHERE router_id=? ORDER BY ts DESC LIMIT 1", (rid,)).fetchone()
        return json.loads(r["data"]) if r else None

    def secscan_last_ts(self):
        """{router_id: lúc quét cuối}."""
        return {r["router_id"]: r["ts"] for r in
                self._q("SELECT router_id, MAX(ts) AS ts FROM secscan GROUP BY router_id").fetchall()}

    # ---------- ảnh chụp cấu hình router (báo khi cấu hình bị đổi) ----------
    def cfgsnap(self, rid):
        r = self._q("SELECT * FROM cfgsnap WHERE router_id=?", (rid,)).fetchone()
        if not r:
            return None
        return {"ts": r["ts"] or 0, "ts_full": r["ts_full"] or 0, "data": json.loads(r["data"] or "{}"),
                "pending": json.loads(r["pending"] or "[]")}

    def save_cfgsnap(self, rid, ts, ts_full, data, pending):
        self._q("INSERT OR REPLACE INTO cfgsnap (router_id, ts, ts_full, data, pending) VALUES (?,?,?,?,?)",
                (rid, ts, ts_full, json.dumps(data, ensure_ascii=False), json.dumps(pending, ensure_ascii=False)),
                commit=True)

    def cfgsnap_times(self):
        """{router_id: (lúc so nhóm 1, lúc so đủ 2 nhóm)}."""
        return {r["router_id"]: (r["ts"] or 0, r["ts_full"] or 0)
                for r in self._q("SELECT router_id, ts, ts_full FROM cfgsnap").fetchall()}

    def meta(self, key, default=None):
        r = self._q("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def set_meta(self, key, value):
        self._q("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, str(value)), commit=True)

    def cleanup(self, sample_days, event_days=90):
        now = time.time()
        with self.lock:
            self.db.execute("DELETE FROM samples WHERE ts<?", (now - sample_days * 86400,))
            self.db.execute("DELETE FROM target_samples WHERE ts<?", (now - sample_days * 86400,))
            self.db.execute("DELETE FROM nas_samples WHERE ts<?", (now - sample_days * 86400,))
            self.db.execute("DELETE FROM events WHERE ts<?", (now - event_days * 86400,))
            self.db.commit()
