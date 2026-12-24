"""Bản tin tổng hợp gửi mỗi sáng."""
import json
import threading
import time
from datetime import datetime, timedelta, timezone

from alerts import fmt_duration
import secscan

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None


def local_tz(name):
    if ZoneInfo:
        try:
            return ZoneInfo(name)
        except Exception:  # noqa: BLE001 - không có tzdata
            pass
    return timezone(timedelta(hours=7), "UTC+7")


def build_digest(store, monitor, poll_interval, tz):
    now = time.time()
    since = now - 86400
    routers = [r for r in store.routers() if r["enabled"]]
    customers = {c["id"]: c["name"] for c in store.customers()}
    down_lines, target_lines, ros_lines = [], [], []
    online = 0
    try:
        mins = json.loads(store.meta("ros_min") or "{}")
    except ValueError:
        mins = {}
    for r in routers:
        st = monitor.get(r["id"])
        who = r["name"] + (f" · {customers[r['customer_id']]}" if r.get("customer_id") in customers else "")
        ver = (st.get("data") or {}).get("version")
        target = secscan.below_min(ver, mins) if mins else None
        if target:
            ros_lines.append(f"• {who}: RouterOS {str(ver).split()[0]}, mốc {target}")
        if st.get("status") == "online":
            online += 1
        elif st.get("status") == "down":
            down_lines.append(f"• {who}: mất từ {fmt_duration(now - st.get('down_since', now))} trước")
        for t in store.targets(r["id"], only_enabled=True):
            ts = monitor.target_state(t["id"])
            if ts.get("status") == "down" and st.get("status") == "online":
                target_lines.append(f"• {t['name']} ({t['address']}) · {r['name']}: không phản hồi")

    dt = store.downtime(since)
    evs = store.events(1000, since=since)
    by_router = {}
    for e in evs:
        if e["router_id"] is None:
            continue
        by_router.setdefault(e["router_id"], []).append(e)
    hist_lines = []
    for r in routers:
        bad, _n = dt.get(r["id"], (0, 0))
        es = by_router.get(r["id"], [])
        downs = sum(1 for e in es if e["kind"] == "down")
        reboots = sum(1 for e in es if e["kind"] == "reboot") + sum(
            1 for e in es if e["kind"] == "up" and "khởi động lại" in e["message"])
        tdowns = sum(1 for e in es if e["kind"] == "target" and e["level"] == "down")
        parts = []
        if downs:
            parts.append(f"rớt {downs} lần, tổng khoảng {fmt_duration(bad * poll_interval)}")
        elif bad:
            parts.append(f"chập chờn, đọc lỗi khoảng {fmt_duration(bad * poll_interval)}")
        if reboots:
            parts.append(f"khởi động lại {reboots} lần")
        if tdowns:
            parts.append(f"{tdowns} lần thiết bị mất phản hồi")
        if any(e["kind"] == "cpu" and e["level"] == "warn" for e in es):
            parts.append("CPU cao")
        if any(e["kind"] == "temp" and e["level"] == "warn" for e in es):
            parts.append("nóng")
        if parts:
            hist_lines.append(f"• {r['name']}: " + ", ".join(parts))

    # NAS
    nas = [n for n in store.nas_list() if n["enabled"]]
    nas_online, ap_online, nas_lines = 0, 0, []
    ndt = store.nas_downtime(since) if nas else {}
    nev = {}
    for e in evs:
        if e.get("nas_id"):
            nev.setdefault(e["nas_id"], []).append(e)
    for n in nas:
        st = monitor.nas_state(n["id"])
        who = n["name"] + (f" · {customers[n['customer_id']]}" if n.get("customer_id") in customers else "")
        lb = "AP" if n.get("kind") == "ap" else "NAS"
        if st.get("status") == "online":
            if lb == "AP":
                ap_online += 1
            else:
                nas_online += 1
            for fl in (st.get("flags") or {}).values():
                (down_lines if fl["level"] == "down" else target_lines).append(f"• {who}: {fl['text']}")
        elif st.get("status") == "down":
            down_lines.append(f"• {who}: {lb} mất từ {fmt_duration(now - st.get('down_since', now))} trước")
        es = nev.get(n["id"], [])
        bad, _n = ndt.get(n["id"], (0, 0))
        parts = []
        downs = sum(1 for e in es if e["kind"] == "down")
        if downs:
            parts.append(f"rớt {downs} lần, tổng khoảng {fmt_duration(bad * poll_interval)}")
        if any(e["kind"] == "reboot" or (e["kind"] == "up" and "khởi động lại" in e["message"]) for e in es):
            parts.append("khởi động lại")
        if lb == "AP":
            if any(e["kind"] == "crowd" and e["level"] == "warn" for e in es):
                parts.append("có lúc quá đông client")
            if any(e["kind"] == "util" and e["level"] == "warn" for e in es):
                parts.append("có lúc nghẽn sóng")
        if parts:
            nas_lines.append(f"• {n['name']}: " + ", ".join(parts))

    day = datetime.now(tz).strftime("%d/%m")
    n_ap = sum(1 for n in nas if n.get("kind") == "ap")
    extra = []
    if len(nas) - n_ap:
        extra.append(f"{nas_online}/{len(nas) - n_ap} NAS")
    if n_ap:
        extra.append(f"{ap_online}/{n_ap} AP")
    lines = [f"Đang chạy {online}/{len(routers)} router" + "".join(", " + x for x in extra) + "."]
    if down_lines:
        lines += ["", "Đang có sự cố:", *down_lines]
    if target_lines:
        lines += ["", "Cần để ý:", *target_lines]
    if ros_lines:
        lines += ["", "Nên nâng RouterOS (cùng dòng):", *ros_lines]
    lines += ["", "24 giờ qua:"]
    lines += (hist_lines + nas_lines) or ["• Không có sự cố."]
    return f"📋 Bản tin sáng {day}", "\n".join(lines)


class _Wait(Exception):
    """Bản tin chưa gửi được, đợi lượt sau."""


def prev_month(now):
    first = now.replace(day=1)
    return (first - timedelta(days=1)).strftime("%Y-%m")


def build_report_notice(store, month, base):
    """Tin nhắc đầu tháng: link báo cáo tháng trước của từng khách có thiết bị."""
    used = {r["customer_id"] for r in store.routers()} | {n["customer_id"] for n in store.nas_list()}
    custs = [c for c in store.customers() if c["id"] in used]
    y, m = month.split("-")
    title = f"📄 Báo cáo tháng {int(m)}/{y} đã sẵn"
    if not custs:
        return title, "Chưa có khách nào có thiết bị."
    base = (base or "").rstrip("/")
    lines = [f"• {c['name']}: {base}/report?customer={c['id']}&month={month}" for c in custs]
    tail = "" if base else ("\n\n(Chưa biết địa chỉ web của RosPatrol: mở RosPatrol một lần bằng tên miền "
                            "hoặc đặt ROSPATROL_PUBLIC_URL để link bấm được.)")
    return title, "Coi lại phần Đề xuất rồi In → Lưu PDF gửi khách.\n" + "\n".join(lines) + tail


class DigestScheduler:
    def __init__(self, store, monitor, notifier, poll_interval, at="08:00", tz_name="Asia/Ho_Chi_Minh",
                 base_url=None):
        self.store, self.monitor, self.notifier = store, monitor, notifier
        self.poll_interval = poll_interval
        self.at = (at or "").strip()
        self.tz = local_tz(tz_name)
        self.base_url = base_url or (lambda: "")
        self._digest_fail = 0.0
        self._notice_fail = 0.0

    def send_report_notice(self, month=None, wait=False):
        month = month or prev_month(datetime.now(self.tz))
        title, body = build_report_notice(self.store, month, self.base_url())
        res = self.notifier.send(title, body, 4, wait=wait)
        return month, res

    def _report_notice(self, now):
        """Ngày 1 (trễ nhất ngày 3 nếu app tắt), sau giờ bản tin sáng: nhắc báo cáo tháng trước, mỗi tháng 1 lần."""
        if now.day > 3 or now.strftime("%H:%M") < self.at or not self.notifier.channels:
            return
        month = prev_month(now)
        if self.store.meta("report_notice_sent") == month or time.time() - self._notice_fail < 300:
            return
        _m, res = self.send_report_notice(month, wait=True)
        if res and not any(v == "ok" for v in res.values()):
            self._notice_fail = time.time()      # lỗi hết kênh: 5 phút sau thử lại
            return
        self.store.set_meta("report_notice_sent", month)

    def start(self):
        if self.at:
            threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                now = datetime.now(self.tz)
                today = now.strftime("%Y-%m-%d")
                if now.strftime("%H:%M") >= self.at and self.store.meta("digest_sent") != today:
                    # chỉ gửi trong vòng 2 giờ sau giờ hẹn (tránh gửi lúc khởi động buổi chiều)
                    hh, mm = map(int, self.at.split(":"))
                    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                    if (now - target).total_seconds() < 7200 and self.notifier.channels:
                        # gửi lỗi hết các kênh thì chưa đánh dấu, 5 phút sau thử lại (trong 2 giờ sau giờ hẹn)
                        if time.time() - self._digest_fail < 300:
                            raise _Wait()
                        title, body = build_digest(self.store, self.monitor, self.poll_interval, self.tz)
                        res = self.notifier.send(title, body, 4, wait=True) or {}
                        if res and not any(v == "ok" for v in res.values()):
                            self._digest_fail = time.time()
                            raise _Wait()
                    self.store.set_meta("digest_sent", today)
                self._report_notice(now)
            except _Wait:
                pass
            except Exception as e:  # noqa: BLE001
                print(f"[digest] {e}", flush=True)
            time.sleep(30)
