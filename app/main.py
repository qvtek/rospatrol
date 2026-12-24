"""RosPatrol - giám sát router MikroTik (RouterOS). Chạy: python main.py"""
import hashlib
import hmac
import secrets
import ipaddress
import json
import mimetypes
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import collector
import evtrans
import apcollector
import nascollector
import pushmode
import sslsetup
import wireguard
from alerts import Monitor, Notifier, fmt_duration
from digest import DigestScheduler, build_digest, local_tz
import parts
import report
import rollup
import configwatch
import netcheck
import secscan
from routeros import RouterOS, RouterOSError
from secretbox import SecretBox
from snmp import SNMPError
from store import CUSTOMER_FIELDS, NAS_FIELDS, ROUTER_FIELDS, TARGET_FIELDS, Store

APP_NAME = "RosPatrol"
VERSION = "0.5.0"

CFG = dict(os.environ)


def env(name, default=""):
    """Đọc ROSPATROL_<name>, vẫn nhận tên cũ MIKMON_<name> cho bản cài từ trước khi đổi tên."""
    return CFG.get("ROSPATROL_" + name) or CFG.get("MIKMON_" + name) or default


DATA_DIR = CFG.get("DATA_DIR", "/data")
PORT = int(CFG.get("PORT", 8080))
POLL_INTERVAL = max(10, int(CFG.get("POLL_INTERVAL", 30)))
RETENTION_DAYS = int(CFG.get("RETENTION_DAYS", 14))
UI_PASSWORD = env("PASSWORD")
WIDGET_TOKEN = env("WIDGET_TOKEN")  # khoá cho widget Homepage (/api/widget); trống thì tắt
DEMO = env("DEMO") in ("1", "true", "yes")
DEFAULTS = {"user": CFG.get("ROUTER_USER", ""), "password": CFG.get("ROUTER_PASS", "")}
DIGEST_TIME = CFG.get("DIGEST_TIME", "08:00")
TZ_NAME = CFG.get("TZ", "Asia/Ho_Chi_Minh")
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

os.makedirs(DATA_DIR, exist_ok=True)
box = SecretBox(DATA_DIR, env("SECRET"))
DB_PATH = os.path.join(DATA_DIR, "rospatrol.db")
_old_db = os.path.join(DATA_DIR, "mikmon.db")
if not os.path.exists(DB_PATH) and os.path.exists(_old_db):  # bản cài từ thời tên MikMon
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(_old_db + suffix):
            os.rename(_old_db + suffix, DB_PATH + suffix)
store = Store(DB_PATH, box)
notifier = Notifier(CFG)
monitor = Monitor(store, notifier, CFG)
PUBLIC_URL = (env("PUBLIC_URL") or "").rstrip("/")  # địa chỉ web của RosPatrol, để gắn link vào tin nhắn
_origin_cache = {"v": None}


def public_url():
    """Địa chỉ web để gắn link: ROSPATROL_PUBLIC_URL, không có thì lấy địa chỉ admin mở RosPatrol gần nhất."""
    if PUBLIC_URL:
        return PUBLIC_URL
    if _origin_cache["v"] is None:
        _origin_cache["v"] = store.meta("public_url") or ""
    return _origin_cache["v"]


digest = DigestScheduler(store, monitor, notifier, POLL_INTERVAL, DIGEST_TIME, TZ_NAME, base_url=public_url)
# tổng hợp theo ngày, giữ lâu hơn mẫu chi tiết, để làm báo cáo tháng
DAILY_RETENTION_DAYS = int(CFG.get("DAILY_RETENTION_DAYS", 1100))
roller = rollup.Roller(store, local_tz(TZ_NAME), POLL_INTERVAL, DAILY_RETENTION_DAYS)
# số liệu theo ngày của từng cổng, AP, SSID, ổ, IP công cộng, firmware, giờ cao điểm (cho báo cáo tháng)
partlog = parts.PartLog(store, local_tz(TZ_NAME), POLL_INTERVAL)

if DEMO:
    import demo
    demo.seed(store)
    POLL = demo.poll_router
    POLL_NAS = demo.poll_nas
    POLL_AP = demo.poll_ap
    SCAN_READ = demo.secscan_inputs
    CFG_READ = demo.config_rows
else:
    POLL = collector.poll_router
    SCAN_READ = None
    CFG_READ = None
    POLL_NAS = nascollector.poll_nas
    POLL_AP = apcollector.poll_ap


def poll_snmp(dev, **kw):
    """NAS và AP Wi-Fi dùng chung bảng `nas` (cột kind), mỗi loại một bộ đọc riêng."""
    return (POLL_AP if dev.get("kind") == "ap" else POLL_NAS)(dev, **kw)


def forget_snmp(did):
    nascollector.forget(did)
    apcollector.forget(did)

pool = ThreadPoolExecutor(max_workers=int(CFG.get("WORKERS", 8)))
_poll_locks = {}


_push_last = {}  # router id -> lúc nhận gói cuối
_started = time.time()
# Nhịp sống cho /healthz: "loop" = vòng chia việc chạy xong lần cuối, "done" = có thiết bị đọc xong lần cuối.
# Trước 0.4.17 /healthz chỉ cho biết web còn chạy; vòng đọc chết hay treo thì vẫn báo ổn mà không ai nhận cảnh báo.
_beat = {"loop": _started, "done": _started}
STALE_S = max(90, POLL_INTERVAL * 3)


def health():
    """(ok, chi tiết). Quá STALE_S giây không có vòng đọc nào chạy xong / không thiết bị nào đọc xong thì báo lỗi."""
    now = time.time()
    loop_s, done_s = round(now - _beat["loop"]), round(now - _beat["done"])
    info = {"version": VERSION, "loop_s": loop_s, "poll_s": done_s}
    if loop_s > STALE_S:
        return False, {**info, "error": f"vòng đọc thiết bị không chạy đã {loop_s} giây"}
    if done_s > STALE_S:
        return False, {**info, "error": f"không thiết bị nào đọc xong đã {done_s} giây"}
    return True, info


def _net_change(up, since):
    """Máy chạy RosPatrol mất / có lại Internet: ghi Nhật ký và báo một tin (Gotify trong LAN vẫn nhận được)."""
    if not up:
        print("[netcheck] máy giám sát mất Internet: tạm không báo rớt thiết bị", flush=True)
        store.add_event(None, "warn", "self", "Máy chạy RosPatrol mất Internet: tạm không báo rớt thiết bị, "
                                              "chờ có mạng lại.", ts=since)
        notifier.send("⚠️ RosPatrol mất Internet",
                      "Mạng chỗ đặt RosPatrol đang mất, các điểm ở xa không đọc được. "
                      "Tạm không báo rớt cho tới khi có mạng lại.", 4)
    else:
        dur = fmt_duration(time.time() - since)
        print(f"[netcheck] có Internet lại sau {dur}", flush=True)
        store.add_event(None, "up", "self", f"Máy chạy RosPatrol có Internet lại sau {dur}.")
        notifier.send("✅ RosPatrol có Internet lại", f"Mạng chỗ đặt RosPatrol có lại sau {dur}. Đọc thiết bị như thường.", 4)


# Demo không có thiết bị thật nên tắt; NETCHECK_HOSTS=off để tắt hẳn
NET = netcheck.NetCheck(netcheck.parse_hosts("off" if DEMO else (env("NETCHECK_HOSTS") or CFG.get("NETCHECK_HOSTS")
                                                                 or netcheck.DEFAULT_HOSTS)),
                        on_change=_net_change)


def _net_down(dev_name):
    """Lần đọc vừa lỗi: nếu do mạng phía máy giám sát thì trả True để bỏ qua (không báo rớt, không ghi mẫu lỗi)."""
    if NET.online():
        return False
    print(f"[netcheck] bỏ qua lần đọc lỗi của {dev_name}: máy giám sát đang mất Internet", flush=True)
    return True


def check_push(router):
    """Router tự gửi về: quá 2,5 chu kỳ không nhận được gói nào thì tính là một lần đọc lỗi."""
    last = _push_last.get(router["id"], _started)
    if time.time() - last > POLL_INTERVAL * 2.5 and not _net_down(router["name"]):
        res = {"ok": False, "ts": time.time(),
               "error": f"không nhận được số liệu router gửi về ({int(time.time() - last)} giây)"}
        store.add_sample(router["id"], res)
        monitor.process(router, res)
    _beat["done"] = time.time()


def poll_one(router):
    if router.get("conn_type") == "push":
        return
    lock = _poll_locks.setdefault(router["id"], threading.Lock())
    if not lock.acquire(blocking=False):
        return
    try:
        targets = store.targets(router["id"], only_enabled=True)
        res = POLL(router, DEFAULTS, targets=targets)
        router = store.router(router["id"])  # lấy bản mới (có thể vừa bật bảo trì)
        if not router:
            return
        if not res["ok"] and _net_down(router["name"]):
            return
        store.add_sample(router["id"], res)
        monitor.process(router, res)
        _feed_parts(partlog.feed_router, router["id"], res)
        if res["ok"] and res.get("targets"):
            monitor.process_targets(router, targets, res["targets"], res["ts"])
            store.add_target_samples([(tid, res["ts"], 1 if r["ok"] else 0, r["rtt"], r["loss"])
                                      for tid, r in res["targets"].items()])
    except Exception as e:  # noqa: BLE001
        print(f"[poll] {router['name']}: {e!r}", flush=True)
    finally:
        _beat["done"] = time.time()
        lock.release()


SECSCAN_EVERY = 86400   # quét bảo mật + so cấu hình nhóm 2: mỗi ngày
CFG_EVERY = 900         # so cấu hình nhóm 1 (user, scheduler, firewall, VPN…): 15 phút (log router có nơi chỉ giữ ~30 phút)
_audit_check = {"t": 0}


def audit_one(router):
    """Kiểm tra 1 router: so cấu hình (nhóm 1 mỗi 15 phút, nhóm 2 mỗi ngày) và quét bảo mật (mỗi ngày), chung 1 kết nối.
    Dùng chung khoá với vòng đọc: router đang được đọc thì chờ lần đọc đó xong (tối đa một chu kỳ). Trước đây bỏ luôn,
    mà audit_tick chạy đúng lúc vòng đọc vừa giao việc nên router ping nhiều đích (đọc lâu) có khi 3 giờ chưa được so.
    Lỗi chỉ ghi log, không đụng tới cảnh báo."""
    lock = _poll_locks.setdefault(router["id"], threading.Lock())
    if not lock.acquire(timeout=max(POLL_INTERVAL, 30)):
        return
    try:
        now = time.time()
        snap = store.cfgsnap(router["id"])
        do_sec = now - store.secscan_last_ts().get(router["id"], 0) >= SECSCAN_EVERY
        full = do_sec or not snap or now - snap["ts_full"] >= SECSCAN_EVERY
        hint = router.get("wan_iface") or None
        sec = logs = None
        if CFG_READ:
            cfg = configwatch.normalize(CFG_READ(router, 2 if full else 1))
            if do_sec:
                inp = SCAN_READ(router)
                sec = {"ts": now, "findings": secscan.evaluate(inp, hint), "wans": secscan.wan_ifaces(inp, hint),
                       "menus": len(inp)}
            logs = []
        else:
            api = RouterOS(router["host"], router.get("port") or 8728,
                           router.get("username") or DEFAULTS["user"], router.get("password") or DEFAULTS["password"],
                           timeout=15, use_ssl=bool(router.get("use_ssl")))
            try:
                cfg = configwatch.read(api, 2 if full else 1)
                if do_sec:
                    sec = secscan.scan(api, hint)
                if snap and configwatch.diff(snap["data"], cfg):
                    logs = configwatch.read_log(api)  # chỉ đọc log khi có đổi, để biết ai đổi lúc nào
            finally:
                api.close()
        if sec:
            month = datetime.fromtimestamp(sec["ts"], digest.tz).strftime("%Y-%m")
            store.save_secscan(router["id"], month, sec["ts"], sec)
            print(f"[secscan] {router['name']}: {len(sec['findings'])} mục cần xem, đọc được {sec['menus']} bảng",
                  flush=True)
        _cfg_compare(router, snap, cfg, full, logs or [], now)
    except Exception as e:  # noqa: BLE001
        print(f"[audit] {router['name']}: {e!r}", flush=True)
    finally:
        lock.release()


def _cfg_compare(router, snap, cfg, full, logs, now):
    """So ảnh chụp, ghi Nhật ký, gửi tin kênh admin. Lần đầu chỉ lưu. Đang bảo trì thì để dành, hết bảo trì gửi 1 tin."""
    name = router["name"]
    if not snap:
        store.save_cfgsnap(router["id"], now, now, cfg, [])
        print(f"[config] {name}: lưu ảnh chụp cấu hình đầu tiên ({len(cfg)} bảng)", flush=True)
        return
    changes = configwatch.diff(snap["data"], cfg)
    data = dict(snap["data"])
    data.update(cfg)  # bảng lần này không đọc được thì giữ bản cũ, khỏi báo nhầm lần sau
    pending = list(snap["pending"])
    maint_until = router.get("maint_until") or 0
    in_maint = maint_until > now
    had_maint = maint_until > snap["ts"]  # có bảo trì trong khoảng từ lần so trước tới giờ
    if changes:
        lines = configwatch.summary(changes)
        who = configwatch.who_text(configwatch.who_when(logs, snap["ts"], now), digest.tz)
        store.add_event(router["id"], "info", "config",
                        ("Đổi cấu hình" + (f" ({who})" if who else "") + (" lúc bảo trì" if in_maint else "")
                         + ": " + "; ".join(lines))[:900])
        print(f"[config] {name}: {len(changes)} thay đổi", flush=True)
        pending += [ln + (f" ({who})" if who else "") for ln in lines] if (in_maint or had_maint) else []
        if not (in_maint or had_maint):
            notifier.send(f"🔧 {name} đổi cấu hình" + (f" ({who})" if who else ""),
                          "\n".join("• " + ln for ln in lines), 5)
    if pending and not in_maint:
        notifier.send(f"🔧 {name} đổi cấu hình trong lúc bảo trì", "\n".join("• " + ln for ln in pending[:15])
                      + (f"\n• và {len(pending) - 15} thay đổi khác" if len(pending) > 15 else ""), 5)
        pending = []
    store.save_cfgsnap(router["id"], now, now if full else snap["ts_full"], data, pending)


def audit_tick(now, routers):
    """Gọi trong vòng đọc, 1 phút xét 1 lần, mỗi lần giao tối đa 2 router đến hạn (tự rải đều theo thời gian).
    Router vừa hết bảo trì được kiểm tra ngay để gửi tin tóm tắt."""
    if now - _audit_check["t"] < 60 or now - _started < 120:
        return
    _audit_check["t"] = now
    times = store.cfgsnap_times()
    due = []
    for r in routers:
        if r.get("conn_type") == "push":
            continue
        ts = times.get(r["id"], (0, 0))[0]
        mu = r.get("maint_until") or 0
        if ts < mu <= now:
            due.append((-1, r))  # vừa hết bảo trì: ưu tiên
        elif now - ts >= CFG_EVERY:
            due.append((ts, r))
    due.sort(key=lambda x: x[0])
    for _ts, r in due[:2]:
        pool.submit(audit_one, r)


def _feed_parts(fn, dev, res):
    """Số liệu cho báo cáo tháng: lỗi ở đây chỉ ghi log, không được chặn cảnh báo."""
    try:
        fn(dev, res)
    except Exception as e:  # noqa: BLE001
        print(f"[parts] {e!r}", flush=True)


_nas_locks = {}


def poll_nas_one(nas):
    lock = _nas_locks.setdefault(nas["id"], threading.Lock())
    if not lock.acquire(blocking=False):
        return
    try:
        res = poll_snmp(nas)
        nas = store.nas(nas["id"])
        if not nas:
            return
        if not res.get("ok") and _net_down(nas["name"]):
            return
        store.add_nas_sample(nas["id"], res)
        monitor.process_nas(nas, res)
        _feed_parts(partlog.feed_snmp, nas, res)
    except Exception as e:  # noqa: BLE001
        print(f"[poll] {nas.get('kind') or 'nas'} {nas['name']}: {e!r}", flush=True)
    finally:
        _beat["done"] = time.time()
        lock.release()


def poller():
    last_cleanup = 0
    while True:
        start = time.time()
        # Lỗi ở một vòng (DB bận, ổ đầy…) chỉ ghi log rồi chạy vòng sau. Trước đây lỗi ở đây làm luồng đọc chết hẳn,
        # web vẫn mở được nhưng không còn đọc thiết bị, không còn cảnh báo.
        try:
            routers = store.routers(only_enabled=True)
            nas_list = store.nas_list(only_enabled=True)
            if NET.enabled and (not NET.seen_ok or NET.down_since is not None):
                # lúc mới chạy: thử 1 lần cho biết máy có ra Internet được không (không được thì không bật);
                # đang mất mạng: mỗi vòng thử lại, để biết lúc có lại mà báo. Lúc bình thường chỉ thử khi có lần đọc lỗi.
                NET.online()
            for r in routers:
                if r.get("conn_type") == "push":
                    check_push(r)
                else:
                    pool.submit(poll_one, r)
            for n in nas_list:
                pool.submit(poll_nas_one, n)
            if not routers and not nas_list:
                _beat["done"] = start  # chưa có thiết bị nào thì không có gì để đọc, không tính là treo
            if start - last_cleanup > 3600:
                store.cleanup(RETENTION_DAYS)
                partlog.cleanup(DAILY_RETENTION_DAYS)
                last_cleanup = start
            roller.tick(start)
            partlog.flush()
            audit_tick(start, routers)
            monitor.save()
            _beat["loop"] = time.time()
        except Exception as e:  # noqa: BLE001
            print(f"[poller] {e!r}", flush=True)
        time.sleep(max(1, POLL_INTERVAL - (time.time() - start)))


def widget_summary():
    """3 số giống ô tóm tắt trên Tổng quan, cho widget Homepage (gethomepage)."""
    up = down = warn = targets_down = total = 0
    for r in store.routers():
        if not r.get("enabled"):
            continue
        o = public_router(r)
        st = o["state"]
        total += 1
        s = st.get("status")
        if s == "online":
            up += 1
            targets_down += o.get("targets_down") or 0
        if s == "down":
            down += 1
        elif (s == "warn" or st.get("cpu_alerted") or st.get("temp_alerted")
              or st.get("wan_ok") is False or o.get("targets_down")):
            warn += 1
    for n in store.nas_list():
        if not n.get("enabled"):
            continue
        st = public_nas(n)["state"]
        total += 1
        s = st.get("status")
        if s == "online":
            up += 1
        if s == "down":
            down += 1
        elif s == "warn" or (s == "online" and st.get("flags")):
            warn += 1
    return {"total": total, "online": up, "down": down, "warning": warn, "targets_down": targets_down}


# ---------------- đăng nhập ----------------
def _token():
    return hmac.new(UI_PASSWORD.encode(), b"rospatrol-session-v1", hashlib.sha256).hexdigest()


_login_fails = {}  # ip -> (số lần sai, khoá tới lúc)


def _session_secret():
    sec = store.meta("session_secret")
    if not sec:
        sec = secrets.token_hex(32)
        store.set_meta("session_secret", sec)
    return sec.encode()


def hash_pw(pw, salt=None, n=200_000):
    salt = salt or secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), n).hex()
    return f"pbkdf2${n}${salt}${h}"


def check_pw(pw, stored):
    try:
        _alg, n, salt, h = stored.split("$")
        return hmac.compare_digest(hash_pw(pw, salt, int(n)), stored)
    except ValueError:
        return False


def viewer_cookie(v):
    """Cookie tài khoản xem: đổi mật khẩu hoặc khoá tài khoản là cookie cũ hết hiệu lực."""
    sig = hmac.new(_session_secret(), f"viewer:{v['id']}:{v['pw_hash']}".encode(), hashlib.sha256).hexdigest()
    return f"v{v['id']}.{sig}"


def tech_cookie(t):
    """Cookie tài khoản kỹ thuật: đổi mật khẩu hoặc khoá tài khoản là cookie cũ hết hiệu lực."""
    sig = hmac.new(_session_secret(), f"tech:{t['id']}:{t['pw_hash']}".encode(), hashlib.sha256).hexdigest()
    return f"t{t['id']}.{sig}"


def is_tech(who):
    return isinstance(who, dict) and who.get("role") == "tech"


# Tài khoản kỹ thuật (thợ đi công trình, app TKP Tools): xem mọi khách, bật/tắt bảo trì, đọc lại
# thiết bị, ghi việc đã làm; không thêm/sửa/xoá khách, router, NAS, tài khoản hay cài đặt.
TECH_GET = [re.compile(x) for x in (
    r"^/api/overview$", r"^/api/events$", r"^/api/customers$", r"^/api/worklog$", r"^/api/daily$", r"^/api/daily_parts$",
    r"^/api/routers/\d+(/history)?$", r"^/api/nas$", r"^/api/nas/\d+(/history)?$", r"^/api/targets/\d+/history$",
)]
TECH_POST = [re.compile(x) for x in (
    r"^/api/(customers|routers|nas)/\d+/maintenance$", r"^/api/(routers|nas)/\d+/poll$", r"^/api/worklog$",
)]


def tech_info():
    try:
        return json.loads(store.meta("tech_info") or "{}")
    except ValueError:
        return {}


TECH_FIELDS = ("company", "name", "phone", "zalo", "note")
# thông tin công ty in ở đầu báo cáo tháng (logo lưu riêng ở meta company_logo, dạng data URI)
COMPANY_FIELDS = ("legal_name", "tax", "address", "phone", "email", "website")


def company_info(with_logo=True):
    try:
        c = json.loads(store.meta("company_info") or "{}")
    except ValueError:
        c = {}
    if with_logo:
        c["logo"] = store.meta("company_logo") or ""
    return c


# ---------------- chuyển đổi dữ liệu ----------------
def public_target(t, router_state=None):
    out = {k: t.get(k) for k in TARGET_FIELDS}
    out["id"] = t["id"]
    st = monitor.target_state(t["id"])
    if not t.get("enabled"):
        st["status"] = "disabled"
    elif router_state and router_state != "online":
        st["status"] = "unknown"
    out["state"] = st
    return out


def _wg_subnet():
    try:
        return ipaddress.ip_network(json.loads(store.meta("wg_settings") or "{}").get("subnet")
                                    or wireguard.DEFAULT_SETTINGS["subnet"])
    except ValueError:
        return None


def conn_via(r):
    """Router đang nối bằng gì, để hiện nhãn trên thẻ. Tính cả router thêm tay
    (IP nằm trong dải đường hầm WireGuard, hoặc có tick API-SSL)."""
    if r.get("conn_type") == "wireguard":
        return "wireguard"
    if r.get("conn_type") == "push":
        return "push"
    net = _wg_subnet()
    try:
        if net and ipaddress.ip_address(r.get("host") or "") in net:
            return "wireguard"
    except ValueError:
        pass
    return "ssl" if r.get("use_ssl") else ""


def public_router(r, with_state=True, uptime=None, detail=False):
    out = {k: r.get(k) for k in ROUTER_FIELDS if k not in ("password", "push_token")}
    out["id"] = r["id"]
    out["has_password"] = bool(r.get("password"))
    out["password_error"] = bool(r.get("password_error"))
    out["maint_until"] = r.get("maint_until") or 0
    out["conn_type"] = r.get("conn_type") or "direct"
    out["via"] = conn_via(r)
    if with_state:
        st = monitor.get(r["id"])
        if not r.get("enabled"):
            st["status"] = "disabled"
        if not detail and st.get("data"):
            st["data"] = {k: v for k, v in st["data"].items() if k not in ("interfaces", "netwatch")}
        out["state"] = st
        if uptime is not None:
            out["uptime_24h"] = uptime.get(r["id"])
        ts = [public_target(t, st.get("status")) for t in store.targets(r["id"])]
        active = [t for t in ts if t["enabled"]]
        out["targets_total"] = len(active)
        out["targets_down"] = sum(1 for t in active if t["state"]["status"] == "down")
        if detail:
            out["targets"] = ts
    return out


def public_nas(n, with_state=True, uptime=None, detail=False):
    out = {k: n.get(k) for k in NAS_FIELDS if k != "community"}
    out["id"] = n["id"]
    out["kind"] = n.get("kind") or "nas"
    out["has_community"] = bool(n.get("community"))
    out["password_error"] = bool(n.get("password_error"))
    out["maint_until"] = n.get("maint_until") or 0
    if with_state:
        st = monitor.nas_state(n["id"])
        st.pop("disk_ids", None)
        if not n.get("enabled"):
            st["status"] = "disabled"
        st["flags"] = list((st.get("flags") or {}).values())
        if not detail and st.get("data"):
            st["data"] = {k: v for k, v in st["data"].items() if k not in ("interfaces", "descr", "clients_list")}
            if st["data"].get("aps"):
                st["data"]["aps"] = [{k: v for k, v in a.items() if k != "radios"} for a in st["data"]["aps"]]
        out["state"] = st
        if uptime is not None:
            out["uptime_24h"] = uptime.get(n["id"])
    return out


def clean_nas_input(body, partial=False):
    data = {}
    for f in NAS_FIELDS:
        if f not in body:
            continue
        v = body[f]
        if f == "port":
            v = int(v or 161)
        elif f == "customer_id":
            v = int(v) if v not in (None, "", 0, "0") else None
        elif f in ("enabled", "alerts"):
            v = _bool(v)
        elif f == "kind":
            v = "ap" if v == "ap" else "nas"
        else:
            v = str(v or "").strip()
        data[f] = v
    label = "AP" if data.get("kind") == "ap" else "NAS"
    if not partial and (not data.get("name") or not data.get("host")):
        raise ValueError(f"Cần nhập tên và địa chỉ {label}")
    if "host" in data and not re.match(r"^[A-Za-z0-9.\-:\[\]]+$", data["host"]):
        raise ValueError(f"Địa chỉ {label} không hợp lệ")
    if data.get("customer_id") and not store.customer(data["customer_id"]):
        raise ValueError("Khách hàng không tồn tại")
    return data


_HIDE_R = ("host", "port", "use_ssl", "username", "notes", "conn_type", "wg_pubkey", "push_token", "has_password",
           "password_error", "via", "alerts", "has_community")


def viewer_strip(o):
    """Bỏ thông tin quản trị (địa chỉ, user, ghi chú nội bộ) trước khi đưa cho tài khoản khách."""
    o = {k: v for k, v in o.items() if k not in _HIDE_R}
    st = o.get("state")
    if isinstance(st, dict) and isinstance(st.get("error"), str):
        st["error"] = "không đọc được số liệu"
    return o


def viewer_event(e):
    e = dict(e)
    e["message"] = re.sub(r"\(([0-9a-zA-Z.\-]+(:\d+)?)\)", "", e["message"]).replace("  ", " ")
    return e


def gen_password():
    alphabet = "abcdefghijkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(10))


def _bool(v):
    return 1 if v in (True, 1, "1", "true", "on") else 0


def clean_router_input(body, partial=False):
    data = {}
    for f in ROUTER_FIELDS:
        if f in body:
            v = body[f]
            if f == "port":
                v = int(v or 8728)
            elif f == "customer_id":
                v = int(v) if v not in (None, "", 0, "0") else None
            elif f in ("use_ssl", "enabled", "alerts"):
                v = _bool(v)
            elif f in ("conn_type", "wg_pubkey", "push_token"):
                continue  # chỉ app tự đặt, không nhận từ form
            else:
                v = str(v or "").strip()
            data[f] = v
    if not partial and (not data.get("name") or not data.get("host")):
        raise ValueError("Cần nhập tên và địa chỉ router")
    if "host" in data and not re.match(r"^[A-Za-z0-9.\-:\[\]]+$", data["host"]):
        raise ValueError("Địa chỉ router không hợp lệ")
    if data.get("customer_id") and not store.customer(data["customer_id"]):
        raise ValueError("Khách hàng không tồn tại")
    return data


def clean_customer_input(body, partial=False):
    data = {f: str(body[f] or "").strip() for f in CUSTOMER_FIELDS if f in body}
    if not partial and not data.get("name"):
        raise ValueError("Cần nhập tên khách hàng")
    if data.get("tg_chat") and not re.match(r"^-?\d+$|^@\w+$", data["tg_chat"]):
        raise ValueError("Chat ID Telegram phải là số (vd -1001234567890) hoặc @tenkenh")
    return data


def clean_target_input(body, partial=False):
    data = {}
    for f in TARGET_FIELDS:
        if f in body and f != "router_id":
            v = body[f]
            data[f] = _bool(v) if f in ("enabled", "alerts") else str(v or "").strip()
    if "kind" in data and data["kind"] not in ("device", "wan"):
        data["kind"] = "device"
    if data.get("kind") == "wan" and not data.get("address"):
        data["address"] = "8.8.8.8"
    if not partial and (not data.get("name") or not data.get("address")):
        raise ValueError("Cần nhập tên và địa chỉ cần ping")
    for k in ("address", "interface", "routing_table"):
        if data.get(k) and not re.match(r"^[A-Za-z0-9.\-:_/\[\]]+$", data[k]):
            raise ValueError(f"Giá trị '{data[k]}' không hợp lệ")
    return data


class Handler(BaseHTTPRequestHandler):
    server_version = APP_NAME

    def log_message(self, fmt, *args):
        pass

    # ---------- tiện ích ----------
    def _send(self, code, body=b"", ctype="application/json; charset=utf-8", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "same-origin")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        return json.loads(self.rfile.read(min(n, 1_000_000)) or b"{}")

    def _client_ip(self):
        """IP người dùng, để khoá khi đăng nhập sai nhiều lần.
        X-Real-IP / X-Forwarded-For ai cũng tự gửi được, nên chỉ tin khi kết nối tới từ mạng riêng
        (proxy như Traefik, Nginx nằm trong LAN / mạng Docker). Mở thẳng cổng ra Internet thì dùng IP kết nối thật,
        kẻ dò mật khẩu không đổi header để lách khoá được nữa."""
        peer = self.client_address[0]
        try:
            ip = ipaddress.ip_address(peer)
            trusted = ip.is_private or ip.is_loopback
        except ValueError:
            trusted = False
        if trusted:
            fwd = self.headers.get("X-Real-IP") or (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            if fwd:
                return fwd
        return peer

    def _authed(self):
        """Trả về 'admin', dict tài khoản xem, hoặc None."""
        c = SimpleCookie(self.headers.get("Cookie", ""))
        val = c["rospatrol"].value if "rospatrol" in c else ""
        m = re.match(r"^t(\d+)\.([0-9a-f]{64})$", val)
        if m:
            t = store.tech(int(m.group(1)))
            if t and t["enabled"] and hmac.compare_digest(val, tech_cookie(t)):
                return {**t, "role": "tech"}
            return None
        m = re.match(r"^v(\d+)\.([0-9a-f]{64})$", val)
        if m:
            v = store.viewer(int(m.group(1)))
            if v and v["enabled"] and hmac.compare_digest(val, viewer_cookie(v)):
                return v
            return None
        if not UI_PASSWORD:
            return "admin"
        return "admin" if val and hmac.compare_digest(val, _token()) else None

    def _static(self, rel, ctype=None, headers=None):
        path = os.path.normpath(os.path.join(STATIC, rel))
        if not path.startswith(STATIC) or not os.path.isfile(path):
            return self._send(404, {"error": "không tìm thấy"})
        ctype = ctype or mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        with open(path, "rb") as f:
            self._send(200, f.read(), ctype, headers=headers)

    # ---------- định tuyến ----------
    def do_GET(self):
        self._route("GET")

    def do_HEAD(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_PUT(self):
        self._route("PUT")

    def do_DELETE(self):
        self._route("DELETE")

    def _route(self, method):
        self.actor = self.actor_user = ""  # kết nối giữ lâu có thể dùng lại handler cho người khác
        url = urlparse(self.path)
        p, q = url.path, parse_qs(url.query)
        try:
            if p == "/healthz":
                ok, info = health()
                return self._send(200 if ok else 503, {"ok": ok, **info})
            if method == "GET" and (p == "/" or p.startswith("/static/")):
                return self._static("index.html" if p == "/" else p[len("/static/"):])
            if method == "GET" and p == "/sw.js":
                return self._static("sw.js", headers={"Service-Worker-Allowed": "/"})
            if method == "GET" and p == "/manifest.webmanifest":
                return self._static("manifest.webmanifest", ctype="application/manifest+json")
            if p.startswith("/api/ingest/") and method == "POST":
                return self.ingest(p[len("/api/ingest/"):])
            if method == "GET" and p == "/report":
                return self.report_page(q)
            if method == "GET" and p == "/api/widget":
                return self.widget()
            if not p.startswith("/api/"):
                return self._send(404, {"error": "không tìm thấy"})
            # chống CSRF: lệnh thay đổi phải có header riêng mà trang khác không gửi được
            if method != "GET" and self.headers.get("X-RosPatrol") != "1":
                return self._send(403, {"error": "thiếu header X-RosPatrol"})
            if p == "/api/login" and method == "POST":
                return self.login()
            if p == "/api/logout" and method == "POST":
                return self._send(200, {"ok": True}, headers={
                    "Set-Cookie": "rospatrol=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"})
            who = self._authed()
            if not who:
                return self._send(401, {"error": "cần đăng nhập"})
            if is_tech(who):
                return self.tech_api(who, method, p, q)
            if who != "admin":
                return self.viewer_api(who, method, p, q)
            self._remember_origin()
            return self.api(method, p, q)
        except ValueError as e:
            return self._send(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            print(f"[http] {method} {p}: {e!r}", flush=True)
            return self._send(500, {"error": str(e)})

    def widget(self):
        """Số liệu cho widget Homepage. Cần ROSPATROL_WIDGET_TOKEN, gửi qua header
        Authorization: Bearer <khoá> (hoặc X-API-Key). Chỉ trả về con số, không có tên hay IP."""
        if not WIDGET_TOKEN:
            return self._send(404, {"error": "chưa bật widget (ROSPATROL_WIDGET_TOKEN)"})
        auth = self.headers.get("Authorization") or ""
        key = auth[7:].strip() if auth.lower().startswith("bearer ") else (self.headers.get("X-API-Key") or "")
        if not key or not hmac.compare_digest(key.encode(), WIDGET_TOKEN.encode()):
            return self._send(401, {"error": "sai khoá widget"})
        return self._send(200, widget_summary())

    def report_page(self, q):
        """Báo cáo tháng của một khách: /report?customer=<id>&month=YYYY-MM (khách chỉ xem được của mình)."""
        who = self._authed()
        if not who:
            return self._send(302, "", "text/plain", headers={"Location": "/"})
        g = lambda k: (q.get(k) or [""])[0]  # noqa: E731
        tz = local_tz(TZ_NAME)
        month = g("month")
        if not re.match(r"^\d{4}-\d{2}$", month):
            month = datetime.now(tz).strftime("%Y-%m")
        cid = int(g("customer") or 0)
        if who != "admin" and not is_tech(who):
            cid = who["customer_id"]
        rep = report.build(store, partlog, cid, month, tz, POLL_INTERVAL, tech_info(), company_info())
        rep["viewer"] = who != "admin"
        return self._send(200, report.render(rep), "text/html; charset=utf-8")

    def login(self):
        body = self._json()
        user = str(body.get("username", "")).strip()
        pw = str(body.get("password", ""))
        if not UI_PASSWORD and not user:
            return self._send(200, {"ok": True})
        ip = self._client_ip()
        fails, until = _login_fails.get(ip, (0, 0))
        if until > time.time():
            return self._send(429, {"error": f"sai quá nhiều lần, thử lại sau {int(until - time.time()) // 60 + 1} phút"})
        cookie = None
        if not user or user.lower() == "admin":
            if UI_PASSWORD and hmac.compare_digest(pw.encode(), UI_PASSWORD.encode()):
                cookie = _token()
        else:
            v = store.viewer(username=user)
            t = None if v else store.tech(username=user)
            if v and v["enabled"] and check_pw(pw, v["pw_hash"]):
                cookie = viewer_cookie(v)
                store.update_viewer(v["id"], last_login=time.time())
            elif t and t["enabled"] and check_pw(pw, t["pw_hash"]):
                cookie = tech_cookie(t)
                store.update_tech(t["id"], last_login=time.time())
        if not cookie:
            fails += 1
            _login_fails[ip] = (fails, time.time() + 300 if fails >= 5 else 0)
            time.sleep(1)
            return self._send(401, {"error": "sai tên đăng nhập hoặc mật khẩu"})
        _login_fails.pop(ip, None)
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
        role = "tech" if cookie.startswith("t") else "viewer" if cookie.startswith("v") else "admin"
        return self._send(200, {"ok": True, "role": role}, headers={
            "Set-Cookie": f"rospatrol={cookie}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax{secure}"})

    def _remember_origin(self):
        """Ghi lại địa chỉ admin dùng để mở RosPatrol (vd. https://ros.qvtek.top) cho link trong tin nhắc báo cáo."""
        if PUBLIC_URL:
            return
        host = (self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "").split(",")[0].strip()
        if not host or not re.match(r"^[A-Za-z0-9.\-]+(:\d+)?$", host):
            return
        name = host.rsplit(":", 1)[0]
        # mở bằng IP / localhost trong LAN thì chỉ dùng khi chưa biết tên miền nào
        if (name == "localhost" or re.match(r"^\d+\.\d+\.\d+\.\d+$", name)) and public_url():
            return
        proto = (self.headers.get("X-Forwarded-Proto") or "http").split(",")[0].strip()
        url = f"{proto}://{host}"
        if url != public_url():
            _origin_cache["v"] = url
            store.set_meta("public_url", url)

    # ---------- tài khoản kỹ thuật ----------
    def tech_api(self, t, method, p, q):
        self.actor = t.get("name") or t["username"]
        self.actor_user = t["username"]
        if p == "/api/info" and method == "GET":
            return self._send(200, {
                "app": APP_NAME, "version": VERSION, "demo": DEMO, "poll_interval": POLL_INTERVAL,
                "cpu_alert": monitor.cpu_alert, "temp_alert": monitor.temp_alert, "auth": True,
                "nas_temp_alert": monitor.nas_temp_alert, "disk_temp_alert": monitor.disk_temp_alert,
                "vol_alert": monitor.vol_alert, "retention_days": RETENTION_DAYS, "now": time.time(),
                "ap_util_alert": monitor.ap_util_alert, "ap_client_alert": monitor.ap_client_alert,
                "down_after": monitor.down_after, "role": "tech", "username": t["username"],
                "name": t.get("name") or "", "tech": tech_info()})
        strip = lambda cs: [{k: c.get(k) for k in c if k != "tg_chat"} for c in cs]  # noqa: E731
        if p == "/api/customers" and method == "GET":
            return self._send(200, strip(store.customers()))
        if p == "/api/overview" and method == "GET":
            up = store.uptime_pct(24)
            nup = store.nas_uptime_pct(24)
            return self._send(200, {"routers": [public_router(r, uptime=up) for r in store.routers()],
                                    "nas": [public_nas(n, uptime=nup) for n in store.nas_list()],
                                    "customers": strip(store.customers()), "now": time.time()})
        m = re.match(r"^/api/worklog/(\d+)$", p)
        if m and method in ("PUT", "DELETE"):
            w = store.worklog_item(int(m.group(1)))
            if not w or (w.get("author") or "") != t["username"]:
                return self._send(403, {"error": "chỉ sửa được việc mình đã ghi"})
            return self.worklog_api(method, p, q)
        rules = TECH_GET if method == "GET" else TECH_POST if method == "POST" else []
        if not any(r.match(p) for r in rules):
            return self._send(403, {"error": "tài khoản kỹ thuật không làm được việc này"})
        return self.api(method, p, q)

    def techs_api(self, method, p, q):
        """Admin quản lý tài khoản kỹ thuật."""
        if p == "/api/techs" and method == "GET":
            return self._send(200, store.techs())
        if p == "/api/techs" and method == "POST":
            body = self._json()
            user = str(body.get("username") or "").strip().lower()
            if not re.match(r"^[a-z0-9._-]{3,32}$", user) or user == "admin":
                raise ValueError("Tên đăng nhập 3–32 ký tự, chỉ chữ thường không dấu, số, dấu . _ -")
            if store.tech(username=user) or store.viewer(username=user):
                raise ValueError("Tên đăng nhập này đã có")
            pw = str(body.get("password") or "") or gen_password()
            if len(pw) < 8:
                raise ValueError("Mật khẩu ít nhất 8 ký tự")
            name = str(body.get("name") or "").strip()[:80]
            phone = str(body.get("phone") or "").strip()[:40]
            tid = store.add_tech(user, hash_pw(pw), name, phone)
            return self._send(201, {"id": tid, "username": user, "name": name, "phone": phone, "enabled": 1, "password": pw})
        m = re.match(r"^/api/techs/(\d+)$", p)
        t = store.tech(int(m.group(1))) if m else None
        if not t:
            return self._send(404, {"error": "không có tài khoản này"})
        if method == "PUT":
            body = self._json()
            out = {}
            if body.get("reset_password"):
                pw = str(body.get("password") or "") or gen_password()
                if len(pw) < 8:
                    raise ValueError("Mật khẩu ít nhất 8 ký tự")
                store.update_tech(t["id"], pw_hash=hash_pw(pw))
                out["password"] = pw
            if "enabled" in body:
                store.update_tech(t["id"], enabled=1 if _bool(body["enabled"]) else 0)
            for k, n in (("name", 80), ("phone", 40)):
                if k in body:
                    store.update_tech(t["id"], **{k: str(body[k] or "").strip()[:n]})
            return self._send(200, {**{k: t[k] for k in ("id", "username")}, **out})
        if method == "DELETE":
            store.delete_tech(t["id"])
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "không tìm thấy"})

    # ---------- tài khoản chỉ xem (khách) ----------
    def viewer_api(self, v, method, p, q):
        if method != "GET":
            return self._send(403, {"error": "tài khoản chỉ xem"})
        cid = v["customer_id"]
        cust = store.customer(cid)
        if p == "/api/info":
            return self._send(200, {
                "app": APP_NAME, "version": VERSION, "demo": DEMO, "poll_interval": POLL_INTERVAL,
                "cpu_alert": monitor.cpu_alert, "temp_alert": monitor.temp_alert, "auth": True,
                "nas_temp_alert": monitor.nas_temp_alert, "disk_temp_alert": monitor.disk_temp_alert,
                "vol_alert": monitor.vol_alert, "retention_days": RETENTION_DAYS, "now": time.time(),
                "ap_util_alert": monitor.ap_util_alert, "ap_client_alert": monitor.ap_client_alert,
                "role": "viewer", "username": v["username"], "customer": cust["name"] if cust else "",
                "customer_id": cid,
                "tech": tech_info()})
        own_r = {r["id"]: r for r in store.routers() if r.get("customer_id") == cid}
        own_n = {n["id"]: n for n in store.nas_list() if n.get("customer_id") == cid}
        if p == "/api/overview":
            up, nup = store.uptime_pct(24), store.nas_uptime_pct(24)
            return self._send(200, {
                "routers": [viewer_strip(public_router(r, uptime=up)) for r in own_r.values() if r["enabled"]],
                "nas": [viewer_strip(public_nas(n, uptime=nup)) for n in own_n.values() if n["enabled"]],
                "customers": [c for c in store.customers() if c["id"] == cid], "now": time.time()})
        if p == "/api/events":
            lim = min(int((q.get("limit") or [200])[0]), 1000)
            return self._send(200, self._ev([viewer_event(e) for e in store.events(lim, customer_id=cid)]))
        hours = min(max(float((q.get("hours") or [24])[0]), 0.25), 24 * RETENTION_DAYS)
        m = re.match(r"^/api/(routers|nas)/(\d+)(/history)?$", p)
        if m:
            kind, i, hist = m.group(1), int(m.group(2)), m.group(3)
            obj = (own_r if kind == "routers" else own_n).get(i)
            if not obj or not obj["enabled"]:
                return self._send(404, {"error": "không tìm thấy"})
            if hist:
                return self._send(200, store.history(i, hours) if kind == "routers" else store.nas_history(i, hours))
            if kind == "routers":
                out = viewer_strip(public_router(obj, uptime=store.uptime_pct(24), detail=True))
                out["events"] = self._ev([viewer_event(e) for e in store.events(50, i)])
            else:
                out = viewer_strip(public_nas(obj, uptime=store.nas_uptime_pct(24), detail=True))
                out["events"] = self._ev([viewer_event(e) for e in store.events(50, nas_id=i)])
            return self._send(200, out)
        m = re.match(r"^/api/targets/(\d+)/history$", p)
        if m:
            t = store.target(int(m.group(1)))
            if t and t["router_id"] in own_r:
                return self._send(200, store.target_history(t["id"], hours))
        return self._send(403, {"error": "tài khoản chỉ xem"})

    def api(self, method, p, q):
        if p == "/api/info" and method == "GET":
            return self._send(200, {
                "app": APP_NAME, "version": VERSION, "demo": DEMO, "poll_interval": POLL_INTERVAL,
                "channels": notifier.channels, "cpu_alert": monitor.cpu_alert, "temp_alert": monitor.temp_alert,
                "down_after": monitor.down_after, "auth": bool(UI_PASSWORD),
                "default_user": DEFAULTS["user"], "retention_days": RETENTION_DAYS,
                "nas_temp_alert": monitor.nas_temp_alert, "disk_temp_alert": monitor.disk_temp_alert,
                "vol_alert": monitor.vol_alert, "role": "admin", "tech": tech_info(),
                "ap_util_alert": monitor.ap_util_alert, "ap_client_alert": monitor.ap_client_alert,
                "digest_time": DIGEST_TIME, "now": time.time(),
            })

        if p == "/api/overview" and method == "GET":
            up = store.uptime_pct(24)
            nup = store.nas_uptime_pct(24)
            return self._send(200, {"routers": [public_router(r, uptime=up) for r in store.routers()],
                                    "nas": [public_nas(n, uptime=nup) for n in store.nas_list()],
                                    "customers": store.customers(), "now": time.time()})

        if p == "/api/events" and method == "GET":
            lim = min(int((q.get("limit") or [200])[0]), 1000)
            cid = int((q.get("customer") or [0])[0]) or None
            return self._send(200, self._ev(store.events(lim, customer_id=cid)))

        if p == "/api/test" and method == "POST":
            return self.test_connection(self._json())

        if p == "/api/notify-test" and method == "POST":
            if not notifier.channels:
                raise ValueError("Chưa cấu hình Telegram hay Gotify (biến môi trường)")
            body = self._json()
            extra = []
            if body.get("customer_id"):
                c = store.customer(int(body["customer_id"]))
                if c and c.get("tg_chat"):
                    extra.append(c["tg_chat"])
            res = notifier.send(f"🔵 {APP_NAME}", "Thử thông báo: nhận được tin này là cấu hình đúng.", 5,
                                extra_chats=extra, wait=True)
            return self._send(200, res)

        if p == "/api/daily" and method == "GET":
            # số liệu tổng hợp theo ngày: ?kind=router|nas|target&id=..&from=YYYY-MM-DD&to=YYYY-MM-DD
            g = lambda k: (q.get(k) or [None])[0]  # noqa: E731
            kind = g("kind")
            if kind and kind not in rollup.SOURCES:
                raise ValueError("kind phải là router, nas hoặc target")
            return self._send(200, rollup.query(store, kind, int(g("id")) if g("id") else None, g("from"), g("to")))

        if p == "/api/report/note" and method == "POST":
            body = self._json()
            month = str(body.get("month") or "")
            if not re.match(r"^\d{4}-\d{2}$", month):
                raise ValueError("tháng không hợp lệ")
            store.set_meta(f"report_note:{int(body.get('customer') or 0)}:{month}", str(body.get("note") or "")[:5000])
            return self._send(200, {"ok": True})

        if p == "/api/report/sugg" and method == "POST":
            # đề xuất trong báo cáo tháng: lưu trạng thái Giữ / Sửa / Xoá; reset = soạn lại từ số liệu
            body = self._json()
            month = str(body.get("month") or "")
            if not re.match(r"^\d{4}-\d{2}$", month):
                raise ValueError("tháng không hợp lệ")
            key = f"report_sugg:{int(body.get('customer') or 0)}:{month}"
            if body.get("reset"):
                store.set_meta(key, "")
            else:
                items = [{"id": str(x.get("id") or "")[:80], "text": str(x.get("text") or "")[:2000],
                          "st": x.get("st") if x.get("st") in ("new", "ok", "edit", "del") else "new"}
                         for x in (body.get("items") or [])[:60] if isinstance(x, dict)]
                store.set_meta(key, json.dumps({"items": items}, ensure_ascii=False))
            return self._send(200, {"ok": True})

        if p == "/api/daily_parts" and method == "GET":
            # từng cổng/AP/SSID/ổ/IP/giờ theo ngày: ?kind=router|nas&id=..&from=..&to=..&part=if:
            g = lambda k: (q.get(k) or [None])[0]  # noqa: E731
            kind = g("kind")
            if kind and kind not in ("router", "nas"):
                raise ValueError("kind phải là router hoặc nas")
            return self._send(200, partlog.query(kind, int(g("id")) if g("id") else None, g("from"), g("to"),
                                                 g("part")))

        if p == "/api/report/notice" and method == "POST":
            if not notifier.channels:
                raise ValueError("Chưa cấu hình Telegram hay Gotify")
            month, res = digest.send_report_notice(wait=True)
            return self._send(200, {"ok": True, "month": month, "base": public_url(), "result": res})
        if p == "/api/digest" and method in ("GET", "POST"):
            title, body = build_digest(store, monitor, POLL_INTERVAL, digest.tz)
            sent = None
            if method == "POST":
                if not notifier.channels:
                    raise ValueError("Chưa cấu hình Telegram hay Gotify")
                sent = notifier.send(title, body, 4, wait=True)
            return self._send(200, {"title": title, "body": body, "sent": sent})

        if p == "/api/nas" or p.startswith("/api/nas/"):
            return self.nas_api(method, p, q)
        if p == "/api/viewers" or p.startswith("/api/viewers/"):
            return self.viewers_api(method, p, q)
        if p == "/api/techs" or p.startswith("/api/techs/"):
            return self.techs_api(method, p, q)
        if p == "/api/worklog" or p.startswith("/api/worklog/"):
            return self.worklog_api(method, p, q)
        if p == "/api/company":
            if method == "PUT":
                body = self._json()
                logo = str(body.get("logo") or "") if "logo" in body else None
                if logo and not re.match(r"^data:image/(png|jpeg|webp|svg\+xml);base64,[A-Za-z0-9+/=]+$", logo):
                    raise ValueError("logo phải là ảnh PNG/JPG/WebP/SVG")
                if logo and len(logo) > 400_000:
                    raise ValueError("logo quá lớn (tối đa khoảng 300 KB)")
                store.set_meta("company_info", json.dumps({k: str(body.get(k) or "").strip()[:300] for k in COMPANY_FIELDS},
                                                          ensure_ascii=False))
                if logo is not None:
                    store.set_meta("company_logo", logo)
            return self._send(200, company_info())
        if p == "/api/ros_min":
            if method == "PUT":
                body, out = self._json(), {}
                for br in ("6", "7"):
                    v = str(body.get(br) or "").strip()
                    if v and not re.fullmatch(br + r"\.\d{1,3}(\.\d{1,3})?", v):
                        raise ValueError(f"mốc dòng {br} phải dạng {br}.xx hoặc {br}.xx.x, vd "
                                         + ("6.49.23" if br == "6" else "7.16"))
                    if v:
                        out[br] = v
                store.set_meta("ros_min", json.dumps(out))
            return self._send(200, report.ros_min(store))
        if p == "/api/tech":
            if method == "PUT":
                body = self._json()
                store.set_meta("tech_info", json.dumps({k: str(body.get(k) or "").strip()[:200] for k in TECH_FIELDS},
                                                       ensure_ascii=False))
            return self._send(200, tech_info())
        if p.startswith("/api/wg/"):
            return self.wg_api(method, p)
        if p.startswith("/api/ssl/"):
            return self.ssl_api(method, p)
        if p.startswith("/api/push/"):
            return self.push_api(method, p)

        # ---------- khách hàng ----------
        if p == "/api/customers":
            if method == "GET":
                return self._send(200, store.customers())
            if method == "POST":
                cid = store.add_customer(clean_customer_input(self._json()))
                return self._send(201, store.customer(cid))
        m = re.match(r"^/api/customers/(\d+)(/[a-z]+)?$", p)
        if m:
            cid, sub = int(m.group(1)), m.group(2)
            c = store.customer(cid)
            if not c:
                return self._send(404, {"error": "không có khách hàng này"})
            if sub is None and method == "PUT":
                store.update_customer(cid, clean_customer_input(self._json(), partial=True))
                return self._send(200, store.customer(cid))
            if sub is None and method == "DELETE":
                store.delete_customer(cid)
                return self._send(200, {"ok": True})
            if sub == "/maintenance" and method == "POST":
                body = self._json()
                ids = [r["id"] for r in store.routers() if r.get("customer_id") == cid]
                until = self._maint(ids, body)
                nids = [n["id"] for n in store.nas_list() if n.get("customer_id") == cid]
                self._nas_maint(nids, body)
                return self._send(200, {"ok": True, "maint_until": until, "routers": len(ids) + len(nids)})

        # ---------- router ----------
        if p == "/api/routers" and method == "POST":
            data = clean_router_input(self._json())
            new_id = store.add_router(data)
            r = store.router(new_id)
            store.add_event(new_id, "info", "added", f"Thêm router {r['name']} ({r['host']})")
            if r["enabled"]:
                pool.submit(poll_one, r)
            return self._send(201, public_router(r))

        m = re.match(r"^/api/routers/(\d+)(/[a-z]+)?$", p)
        if m:
            rid, sub = int(m.group(1)), m.group(2)
            r = store.router(rid)
            if not r:
                return self._send(404, {"error": "không có router này"})
            if sub is None and method == "GET":
                out = public_router(r, uptime=store.uptime_pct(24), detail=True)
                out["events"] = self._ev(store.events(50, rid))
                return self._send(200, out)
            if sub is None and method == "PUT":
                body = self._json()
                if not body.get("password"):
                    body.pop("password", None)  # để trống = giữ mật khẩu cũ
                if body.get("clear_password"):
                    body["password"] = ""
                store.update_router(rid, clean_router_input(body, partial=True))
                collector.forget(rid)
                r = store.router(rid)
                if r["enabled"]:
                    pool.submit(poll_one, r)
                return self._send(200, public_router(r))
            if sub is None and method == "DELETE":
                for t in store.targets(rid):
                    monitor.forget_target(t["id"])
                tids = [t["id"] for t in store.targets(rid)]
                store.delete_router(rid)
                rollup.forget(store, "router", rid)
                partlog.forget("router", rid)
                for t in tids:
                    rollup.forget(store, "target", t)
                monitor.forget(rid)
                collector.forget(rid)
                return self._send(200, {"ok": True})
            if sub == "/history" and method == "GET":
                hours = min(max(float((q.get("hours") or [24])[0]), 0.25), 24 * RETENTION_DAYS)
                return self._send(200, store.history(rid, hours))
            if sub == "/poll" and method == "POST":
                poll_one(r)
                return self._send(200, public_router(store.router(rid)))
            if sub == "/maintenance" and method == "POST":
                until = self._maint([rid], self._json())
                return self._send(200, {"ok": True, "maint_until": until})
            if sub == "/targets" and method == "POST":
                data = clean_target_input(self._json())
                data["router_id"] = rid
                tid = store.add_target(data)
                if r["enabled"]:
                    pool.submit(poll_one, r)
                return self._send(201, public_target(store.target(tid)))

        m = re.match(r"^/api/targets/(\d+)(/[a-z]+)?$", p)
        if m:
            tid, sub = int(m.group(1)), m.group(2)
            t = store.target(tid)
            if not t:
                return self._send(404, {"error": "không có thiết bị này"})
            if sub is None and method == "PUT":
                store.update_target(tid, clean_target_input(self._json(), partial=True))
                monitor.forget_target(tid)
                return self._send(200, public_target(store.target(tid)))
            if sub is None and method == "DELETE":
                store.delete_target(tid)
                rollup.forget(store, "target", tid)
                monitor.forget_target(tid)
                return self._send(200, {"ok": True})
            if sub == "/history" and method == "GET":
                hours = min(max(float((q.get("hours") or [24])[0]), 0.25), 24 * RETENTION_DAYS)
                return self._send(200, store.target_history(tid, hours))

        return self._send(404, {"error": "không tìm thấy"})

    def worklog_api(self, method, p, q):
        """Việc đã làm ở từng khách: ngày + nội dung. Báo cáo tháng lấy ra thành mục Công việc đã thực hiện."""
        def clean(body, partial=False):
            out = {}
            if "day" in body or not partial:
                day = str(body.get("day") or "")
                try:
                    datetime.strptime(day, "%Y-%m-%d")
                except ValueError:
                    raise ValueError("Ngày không hợp lệ") from None
                out["day"] = day
            if "text" in body or not partial:
                text = str(body.get("text") or "").strip()
                if not text:
                    raise ValueError("Chưa ghi nội dung công việc")
                out["text"] = text[:1000]
            return out
        if p == "/api/worklog" and method == "GET":
            cid = int((q.get("customer") or [0])[0])
            return self._send(200, store.worklog(cid, (q.get("from") or [None])[0], (q.get("to") or [None])[0]))
        if p == "/api/worklog" and method == "POST":
            body = self._json()
            cid = int(body.get("customer_id") or 0)
            if not store.customer(cid):
                raise ValueError("Khách hàng không tồn tại")
            d = clean(body)
            wid = store.add_worklog(cid, d["day"], d["text"], getattr(self, "actor_user", ""))
            return self._send(201, store.worklog_item(wid))
        m = re.match(r"^/api/worklog/(\d+)$", p)
        w = store.worklog_item(int(m.group(1))) if m else None
        if not w:
            return self._send(404, {"error": "không có dòng này"})
        if method == "PUT":
            store.update_worklog(w["id"], clean(self._json(), partial=True))
            return self._send(200, store.worklog_item(w["id"]))
        if method == "DELETE":
            store.delete_worklog(w["id"])
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "không tìm thấy"})

    def viewers_api(self, method, p, q):
        if p == "/api/viewers" and method == "GET":
            cid = int((q.get("customer") or [0])[0]) or None
            return self._send(200, store.viewers(cid))
        if p == "/api/viewers" and method == "POST":
            body = self._json()
            user = str(body.get("username") or "").strip().lower()
            if not re.match(r"^[a-z0-9._-]{3,32}$", user) or user == "admin":
                raise ValueError("Tên đăng nhập 3–32 ký tự, chỉ chữ thường không dấu, số, dấu . _ -")
            cid = int(body.get("customer_id") or 0)
            if not store.customer(cid):
                raise ValueError("Khách hàng không tồn tại")
            if store.viewer(username=user) or store.tech(username=user):
                raise ValueError("Tên đăng nhập này đã có")
            pw = str(body.get("password") or "") or gen_password()
            if len(pw) < 6:
                raise ValueError("Mật khẩu ít nhất 6 ký tự")
            vid = store.add_viewer(user, hash_pw(pw), cid)
            return self._send(201, {"id": vid, "username": user, "customer_id": cid, "enabled": 1, "password": pw})
        m = re.match(r"^/api/viewers/(\d+)$", p)
        v = store.viewer(int(m.group(1))) if m else None
        if not v:
            return self._send(404, {"error": "không có tài khoản này"})
        if method == "PUT":
            body = self._json()
            out = {}
            if body.get("reset_password"):
                pw = str(body.get("password") or "") or gen_password()
                if len(pw) < 6:
                    raise ValueError("Mật khẩu ít nhất 6 ký tự")
                store.update_viewer(v["id"], pw_hash=hash_pw(pw))
                out["password"] = pw
            if "enabled" in body:
                store.update_viewer(v["id"], enabled=1 if _bool(body["enabled"]) else 0)
            return self._send(200, {**{k: v[k] for k in ("id", "username", "customer_id")}, **out})
        if method == "DELETE":
            store.delete_viewer(v["id"])
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "không tìm thấy"})

    # ---------- NAS ----------
    def nas_api(self, method, p, q):
        if p == "/api/nas" and method == "GET":
            return self._send(200, [public_nas(n) for n in store.nas_list()])
        if p == "/api/nas" and method == "POST":
            nid = store.add_nas(clean_nas_input(self._json()))
            n = store.nas(nid)
            store.add_event(None, "info", "added", f"Thêm {'AP' if n.get('kind') == 'ap' else 'NAS'} {n['name']} ({n['host']})",
                            nas_id=nid)
            if n["enabled"]:
                pool.submit(poll_nas_one, n)
            return self._send(201, public_nas(n))
        if p == "/api/nas/test" and method == "POST":
            return self.test_nas(self._json())
        m = re.match(r"^/api/nas/(\d+)(/[a-z]+)?$", p)
        if not m:
            return self._send(404, {"error": "không tìm thấy"})
        nid, sub = int(m.group(1)), m.group(2)
        n = store.nas(nid)
        if not n:
            return self._send(404, {"error": "không có thiết bị này"})
        if sub is None and method == "GET":
            out = public_nas(n, uptime=store.nas_uptime_pct(24), detail=True)
            out["events"] = self._ev(store.events(50, nas_id=nid))
            return self._send(200, out)
        if sub is None and method == "PUT":
            body = self._json()
            if not body.get("community"):
                body.pop("community", None)  # để trống = giữ community cũ
            body.pop("kind", None)  # không đổi loại thiết bị sau khi tạo
            store.update_nas(nid, clean_nas_input(body, partial=True))
            forget_snmp(nid)
            n = store.nas(nid)
            if n["enabled"]:
                pool.submit(poll_nas_one, n)
            return self._send(200, public_nas(n))
        if sub is None and method == "DELETE":
            store.delete_nas(nid)
            rollup.forget(store, "nas", nid)
            partlog.forget("nas", nid)
            monitor.forget_nas(nid)
            forget_snmp(nid)
            return self._send(200, {"ok": True})
        if sub == "/history" and method == "GET":
            hours = min(max(float((q.get("hours") or [24])[0]), 0.25), 24 * RETENTION_DAYS)
            return self._send(200, store.nas_history(nid, hours))
        if sub == "/poll" and method == "POST":
            poll_nas_one(n)
            return self._send(200, public_nas(store.nas(nid), detail=True))
        if sub == "/dump" and method == "GET":
            # dữ liệu SNMP thô (system, IF-MIB, nhánh riêng của hãng) để thêm hỗ trợ hãng mới
            if DEMO:
                return self._send(200, "# chế độ demo: không có AP thật\n", "text/plain; charset=utf-8")
            try:
                txt = apcollector.dump(n)
            except (OSError, SNMPError) as e:
                return self._send(502, {"error": f"không đọc được: {e}"})
            fname = re.sub(r"[^A-Za-z0-9_.-]+", "-", n["name"]) or "device"
            return self._send(200, txt, "text/plain; charset=utf-8",
                              headers={"Content-Disposition": f'attachment; filename="snmp-{fname}.txt"'})
        if sub == "/maintenance" and method == "POST":
            until = self._nas_maint([nid], self._json())
            return self._send(200, {"ok": True, "maint_until": until})
        return self._send(404, {"error": "không tìm thấy"})

    def _nas_maint(self, ids, body):
        minutes = float(body.get("minutes") or 0)
        until = time.time() + minutes * 60 if minutes > 0 else 0
        store.set_nas_maintenance(ids, until)
        for nid in ids:
            if minutes > 0:
                hhmm = datetime.fromtimestamp(until, digest.tz).strftime("%H:%M %d/%m")
                store.add_event(None, "info", "maint", f"Bật bảo trì đến {hhmm}, tạm không gửi cảnh báo.{self._by()}", nas_id=nid)
            else:
                store.add_event(None, "info", "maint", f"Tắt bảo trì.{self._by()}", nas_id=nid)
        return until

    def test_nas(self, body):
        host = str(body.get("host", "")).strip()
        if not host:
            raise ValueError("Chưa nhập địa chỉ")
        comm = body.get("community") or ""
        if body.get("id") and not comm:
            comm = (store.nas(int(body["id"])) or {}).get("community", "")
        kind = "ap" if body.get("kind") == "ap" else "nas"
        if body.get("id"):
            kind = (store.nas(int(body["id"])) or {}).get("kind") or kind
        if DEMO:
            if kind == "ap":
                return self._send(200, {"ok": True, "name": "demo-ap", "model": "AP-325", "os": "8.10.0.12",
                                        "vendor": "aruba-instant", "vendor_name": "Aruba Instant", "aps": 3,
                                        "clients": 41, "ms": 4})
            return self._send(200, {"ok": True, "name": "demo-nas", "model": "DS920+", "os": "DSM 7.2.2", "ms": 3})
        t0 = time.time()
        dev = {"id": -1, "host": host, "port": int(body.get("port") or 161), "community": comm or "public", "kind": kind}
        res = (apcollector.poll_ap if kind == "ap" else nascollector.poll_nas)(dev, timeout=3)
        forget_snmp(-1)
        if not res["ok"]:
            return self._send(200, {"ok": False, "error": res["error"]})
        return self._send(200, {"ok": True, "name": res.get("sys_name"), "model": res.get("model"),
                                "os": res.get("os"), "disks": len(res.get("disks") or []),
                                "vendor": res.get("vendor"), "vendor_name": res.get("vendor_name"),
                                "aps": res.get("aps_total"), "clients": res.get("clients"),
                                "not_vc": res.get("not_vc"), "ms": round((time.time() - t0) * 1000)})

    # ---------- WireGuard ----------
    def _wg_settings(self):
        raw = store.meta("wg_settings")
        s = dict(wireguard.DEFAULT_SETTINGS)
        if raw:
            s.update(json.loads(raw))
        return s

    def _used_hosts(self, exclude_id=None):
        return [r["host"] for r in store.routers() if r["id"] != exclude_id]

    def _wg_scripts(self, r, s):
        priv, pub = wireguard.generate_keypair()
        api_user = r.get("username") or DEFAULTS["user"] or "rospatrol"
        sslsetup.check_api_user(api_user)
        api_pass = r.get("password") or wireguard.random_password()
        store.update_router(r["id"], {"wg_pubkey": pub, "password": api_pass, "username": api_user,
                                      "conn_type": "wireguard"})
        return {
            "router": public_router(store.router(r["id"])),
            "tunnel_ip": r["host"],
            "remote_script": wireguard.remote_script(s, r["name"], r["host"], priv, api_user, api_pass),
            "hub_script": wireguard.hub_script(s, r["id"], r["name"], r["host"], pub),
        }

    def wg_api(self, method, p):
        s = self._wg_settings()
        if p == "/api/wg/settings" and method == "GET":
            return self._send(200, {"settings": s, "missing": wireguard.missing_settings(s),
                                    "next_ip": self._safe_next_ip(s)})
        if p == "/api/wg/settings" and method == "PUT":
            s = wireguard.clean_settings(self._json())
            store.set_meta("wg_settings", json.dumps(s))
            return self._send(200, {"settings": s, "missing": wireguard.missing_settings(s),
                                    "next_ip": self._safe_next_ip(s)})
        if p == "/api/wg/routers" and method == "POST":
            miss = wireguard.missing_settings(s)
            if miss:
                raise ValueError("Chưa cài đặt đường hầm WireGuard: thiếu " + ", ".join(miss)
                                 + ". Vào tab Cài đặt để điền.")
            sslsetup.check_api_user(DEFAULTS["user"] or "rospatrol")
            body = self._json()
            data = clean_router_input({k: body.get(k) for k in ("name", "site", "notes", "customer_id", "wan_iface",
                                                                "enabled", "alerts") if k in body} | {"host": "0.0.0.0"})
            ip = (body.get("tunnel_ip") or "").strip()
            ip = wireguard.check_tunnel_ip(s, ip, self._used_hosts()) if ip else \
                wireguard.next_free_ip(s, self._used_hosts())
            data.update({"host": ip, "port": 8728, "username": DEFAULTS["user"] or "rospatrol",
                         "password": wireguard.random_password(), "conn_type": "wireguard"})
            rid = store.add_router(data)
            r = store.router(rid)
            store.add_event(rid, "info", "added", f"Thêm router {r['name']} qua WireGuard, IP đường hầm {ip}")
            return self._send(201, self._wg_scripts(r, s))
        m = re.match(r"^/api/wg/routers/(\d+)$", p)
        if m and method == "POST":
            r = store.router(int(m.group(1)))
            if not r:
                return self._send(404, {"error": "không có router này"})
            miss = wireguard.missing_settings(s)
            if miss:
                raise ValueError("Chưa cài đặt đường hầm WireGuard: thiếu " + ", ".join(miss))
            wireguard.check_tunnel_ip(s, r["host"], self._used_hosts(exclude_id=r["id"]))
            collector.forget(r["id"])
            store.add_event(r["id"], "info", "wg", "Tạo lại khoá và lệnh WireGuard")
            return self._send(200, self._wg_scripts(r, s))
        return self._send(404, {"error": "không tìm thấy"})

    # ---------- API-SSL (router khách có IP công cộng) ----------
    def _ssl_settings(self):
        raw = store.meta("ssl_settings")
        s = dict(sslsetup.DEFAULT_SETTINGS)
        if raw:
            s.update(json.loads(raw))
        if not s.get("home_addr"):  # chưa điền thì lấy địa chỉ router trung tâm WireGuard (thường là nhà)
            s["home_addr"] = self._wg_settings().get("hub_endpoint") or ""
        return s

    def _ssl_script(self, r, s):
        api_user = r.get("username") or DEFAULTS["user"] or "rospatrol"
        sslsetup.check_api_user(api_user)
        api_pass = wireguard.random_password()
        store.update_router(r["id"], {"password": api_pass, "username": api_user, "conn_type": "ssl"})
        return {
            "router": public_router(store.router(r["id"])),
            "remote_script": sslsetup.remote_script(s, r["name"], api_user, api_pass),
        }

    def ssl_api(self, method, p):
        s = self._ssl_settings()
        if p == "/api/ssl/settings" and method == "GET":
            return self._send(200, {"settings": s, "missing": sslsetup.missing_settings(s)})
        if p == "/api/ssl/settings" and method == "PUT":
            s = sslsetup.clean_settings(self._json())
            store.set_meta("ssl_settings", json.dumps(s))
            return self._send(200, {"settings": self._ssl_settings(), "missing": sslsetup.missing_settings(s)})
        if p == "/api/ssl/routers" and method == "POST":
            miss = sslsetup.missing_settings(s)
            if miss:
                raise ValueError("Chưa điền " + ", ".join(miss) + " trong tab Cài đặt.")
            sslsetup.check_api_user(DEFAULTS["user"] or "rospatrol")
            body = self._json()
            data = clean_router_input({k: body.get(k) for k in ("name", "host", "site", "notes", "customer_id",
                                                                "wan_iface", "enabled", "alerts") if k in body})
            data.update({"port": 8729, "use_ssl": True, "username": DEFAULTS["user"] or "rospatrol",
                         "password": wireguard.random_password(), "conn_type": "ssl"})
            rid = store.add_router(data)
            r = store.router(rid)
            store.add_event(rid, "info", "added", f"Thêm router {r['name']} qua API-SSL ({r['host']}:8729)")
            return self._send(201, self._ssl_script(r, s))
        m = re.match(r"^/api/ssl/routers/(\d+)$", p)
        if m and method == "POST":
            r = store.router(int(m.group(1)))
            if not r:
                return self._send(404, {"error": "không có router này"})
            miss = sslsetup.missing_settings(s)
            if miss:
                raise ValueError("Chưa điền " + ", ".join(miss) + " trong tab Cài đặt.")
            store.update_router(r["id"], {"port": r.get("port") or 8729, "use_ssl": True})
            collector.forget(r["id"])
            store.add_event(r["id"], "info", "ssl", "Tạo lại mật khẩu và lệnh API-SSL")
            return self._send(200, self._ssl_script(store.router(r["id"]), s))
        return self._send(404, {"error": "không tìm thấy"})

    # ---------- router tự gửi số liệu về ----------
    def _push_settings(self):
        try:
            return json.loads(store.meta("push_settings") or "{}")
        except ValueError:
            return {}

    def _push_script(self, r, s):
        token = pushmode.new_token()
        store.update_router(r["id"], {"push_token": token, "conn_type": "push"})
        pushmode.forget(r["id"])
        return {"router": public_router(store.router(r["id"])), "push": True,
                "remote_script": pushmode.remote_script(s["public_url"], token, r.get("wan_iface"), POLL_INTERVAL)}

    def push_api(self, method, p):
        s = self._push_settings()
        if p == "/api/push/settings" and method == "GET":
            return self._send(200, {"settings": s, "missing": pushmode.missing_settings(s)})
        if p == "/api/push/settings" and method == "PUT":
            s = pushmode.clean_settings(self._json())
            store.set_meta("push_settings", json.dumps(s))
            return self._send(200, {"settings": s, "missing": pushmode.missing_settings(s)})
        if p == "/api/push/routers" and method == "POST":
            miss = pushmode.missing_settings(s)
            if miss:
                raise ValueError("Chưa điền " + ", ".join(miss) + " trong tab Cài đặt.")
            body = self._json()
            body["host"] = "push"
            data = clean_router_input({k: body.get(k) for k in ("name", "host", "site", "notes", "customer_id",
                                                                "wan_iface", "enabled", "alerts") if k in body})
            data["conn_type"] = "push"
            rid = store.add_router(data)
            r = store.router(rid)
            store.add_event(rid, "info", "added", f"Thêm router {r['name']} (router tự gửi số liệu về)")
            return self._send(201, self._push_script(r, s))
        m = re.match(r"^/api/push/routers/(\d+)$", p)
        if m and method == "POST":
            r = store.router(int(m.group(1)))
            if not r:
                return self._send(404, {"error": "không có router này"})
            miss = pushmode.missing_settings(s)
            if miss:
                raise ValueError("Chưa điền " + ", ".join(miss) + " trong tab Cài đặt.")
            store.add_event(r["id"], "info", "push", "Tạo lại mã và lệnh tự gửi số liệu")
            return self._send(200, self._push_script(r, s))
        return self._send(404, {"error": "không tìm thấy"})

    def ingest(self, token):
        """Router gửi số liệu về. Xác thực bằng mã riêng của từng router (32 ký tự hex) trong đường dẫn."""
        if not re.match(r"^[0-9a-f]{32}$", token):
            return self._send(404, "", "text/plain")
        r = next((x for x in store.routers() if x.get("conn_type") == "push"
                  and x.get("push_token") and hmac.compare_digest(x["push_token"], token)), None)
        if not r:
            return self._send(404, "", "text/plain")
        targets = store.targets(r["id"], only_enabled=True)
        reply = pushmode.targets_reply(targets)
        now = time.time()
        if not r["enabled"] or now - _push_last.get(r["id"], 0) < 5:
            return self._send(200, reply, "text/plain; charset=utf-8")
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(min(n, 65536)).decode("utf-8", "replace") if n else ""
        res = pushmode.parse(r["id"], body, now)
        _push_last[r["id"]] = now
        store.add_sample(r["id"], res)
        _feed_parts(partlog.feed_router, r["id"], res)
        monitor.process(r, res)
        known = {t["id"] for t in targets}
        res_t = {tid: v for tid, v in res["targets"].items() if tid in known}
        if res_t:
            monitor.process_targets(r, [t for t in targets if t["id"] in res_t], res_t, now)
            store.add_target_samples([(tid, now, 1 if v["ok"] else 0, v["rtt"], v["loss"]) for tid, v in res_t.items()])
        return self._send(200, reply, "text/plain; charset=utf-8")

    def _safe_next_ip(self, s):
        try:
            return wireguard.next_free_ip(s, self._used_hosts())
        except ValueError:
            return None

    def _ev(self, events):
        """Nhật ký theo ngôn ngữ người gọi: app TKP Tools gửi ?lang=en khi chạy tiếng Anh."""
        lang = (parse_qs(urlparse(self.path).query).get("lang") or [""])[0]
        return evtrans.localize(events, lang)

    def _by(self):
        """Ai bật/tắt bảo trì, ghi vào nhật ký khi là tài khoản kỹ thuật."""
        a = getattr(self, "actor", "")
        return f" (kỹ thuật {a})" if a else ""

    def _maint(self, router_ids, body):
        minutes = float(body.get("minutes") or 0)
        until = time.time() + minutes * 60 if minutes > 0 else 0
        store.set_maintenance(router_ids, until)
        for rid in router_ids:
            r = store.router(rid)
            if minutes > 0:
                hhmm = datetime.fromtimestamp(until, digest.tz).strftime("%H:%M %d/%m")
                store.add_event(rid, "info", "maint", f"Bật bảo trì đến {hhmm}, tạm không gửi cảnh báo.{self._by()}")
            else:
                store.add_event(rid, "info", "maint", f"Tắt bảo trì.{self._by()}")
            if r and r["enabled"] and minutes <= 0:
                pool.submit(poll_one, r)
        return until

    def test_connection(self, body):
        host = str(body.get("host", "")).strip()
        rid = body.get("id")
        pwd = body.get("password") or ""
        user = body.get("username") or ""
        if rid and not pwd:
            old = store.router(int(rid)) or {}
            pwd = old.get("password", "")
        user = user or DEFAULTS["user"]
        pwd = pwd or DEFAULTS["password"]
        if not host:
            raise ValueError("Chưa nhập địa chỉ")
        if DEMO:
            return self._send(200, {"ok": True, "identity": "demo", "version": "7.20.4", "model": "RB5009"})
        t0 = time.time()
        try:
            with RouterOS(host, int(body.get("port") or 8728), user, pwd, timeout=6,
                          use_ssl=_bool(body.get("use_ssl"))) as api:
                res = (api.print("/system/resource") or [{}])[0]
                ident = (api.print("/system/identity") or [{}])[0].get("name")
            return self._send(200, {"ok": True, "identity": ident, "version": res.get("version"),
                                    "model": res.get("board-name"),
                                    "ms": round((time.time() - t0) * 1000)})
        except (OSError, RouterOSError) as e:
            return self._send(200, {"ok": False, "error": collector._err_text(e)})


def _shutdown(signum, frame):  # noqa: ARG001
    # docker stop / cập nhật bản mới: ghi nốt số liệu từng phần đang cộng dồn rồi mới thoát
    try:
        partlog.flush(force=True)
        monitor.save()
        monitor.flush_alerts()
    finally:
        raise SystemExit(0)


def main():
    import signal
    import sys
    # Không mật khẩu thì ai mở trang cũng là admin (thấy hết router khách, sinh được lệnh dán vào router).
    # Trước 0.4.18 vẫn chạy được như vậy; giờ bắt buộc đặt, trừ chế độ demo.
    if not UI_PASSWORD and not DEMO:
        print("Chưa đặt ROSPATROL_PASSWORD: không có mật khẩu thì ai mở trang cũng có quyền admin. "
              "Đặt ROSPATROL_PASSWORD trong file .env rồi chạy lại (xem README, phần Cài đặt).", flush=True)
        sys.exit(1)
    signal.signal(signal.SIGTERM, _shutdown)
    threading.Thread(target=roller.start, daemon=True).start()
    threading.Thread(target=poller, daemon=True).start()
    digest.start()
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    srv.daemon_threads = True
    print(f"{APP_NAME} {VERSION} chạy ở cổng {PORT} (chu kỳ {POLL_INTERVAL}s{', DEMO' if DEMO else ''})",
          flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
