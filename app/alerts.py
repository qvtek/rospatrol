"""Theo dõi trạng thái router/thiết bị, sinh sự kiện và gửi thông báo Telegram / Gotify."""
import json
import threading
import time
import urllib.parse
import urllib.error
import urllib.request

UA = {"User-Agent": "RosPatrol/0.2.3"}


def fmt_duration(sec):
    sec = int(sec or 0)
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    if d:
        return f"{d} ngày {h} giờ"
    if h:
        return f"{h} giờ {m} phút"
    return f"{max(m, 1)} phút"


def _short(body):
    """Rút gọn nội dung lỗi để biết lỗi do Gotify (JSON) hay do proxy/Cloudflare (HTML)."""
    b = body.strip()
    if b.startswith("{"):
        return b
    if "cloudflare" in b.lower():
        return "(trang chặn của Cloudflare)"
    if b.startswith("<"):
        return "(trang HTML, có thể do Traefik/Authentik/CrowdSec chặn)"
    return b[:120]


def _html(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Notifier:
    def __init__(self, cfg):
        self.tg_token = cfg.get("TELEGRAM_BOT_TOKEN", "")
        self.tg_chat = cfg.get("TELEGRAM_CHAT_ID", "")
        self.gotify_url = cfg.get("GOTIFY_URL", "").rstrip("/")
        self.gotify_token = cfg.get("GOTIFY_TOKEN", "")

    @property
    def channels(self):
        ch = []
        if self.tg_token and self.tg_chat:
            ch.append("telegram")
        if self.gotify_url and self.gotify_token:
            ch.append("gotify")
        return ch

    def send(self, title, body, priority=5, extra_chats=(), wait=False):
        if wait:
            return self._send(title, body, priority, extra_chats)
        threading.Thread(target=self._send, args=(title, body, priority, extra_chats), daemon=True).start()
        return None

    def telegram(self, chat, text):
        data = urllib.parse.urlencode({"chat_id": chat, "text": text, "parse_mode": "HTML",
                                       "disable_web_page_preview": "true"}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{self.tg_token}/sendMessage", data, UA)
        urllib.request.urlopen(req, timeout=10).read()

    def _send(self, title, body, priority, extra_chats=()):
        results = {}
        text = f"<b>{_html(title)}</b>\n{_html(body)}"
        if self.tg_token:
            chats = [c for c in [self.tg_chat, *extra_chats] if c]
            for c in dict.fromkeys(chats):
                key = "telegram" if c == self.tg_chat else f"telegram {c}"
                try:
                    self.telegram(c, text)
                    results[key] = "ok"
                except Exception as e:  # noqa: BLE001
                    results[key] = f"lỗi: {e}"
        if self.gotify_url and self.gotify_token:
            try:
                req = urllib.request.Request(
                    f"{self.gotify_url}/message?token={urllib.parse.quote(self.gotify_token)}",
                    json.dumps({"title": title, "message": body, "priority": priority}).encode(),
                    {"Content-Type": "application/json", **UA})
                urllib.request.urlopen(req, timeout=10).read()
                results["gotify"] = "ok"
            except urllib.error.HTTPError as e:
                body = e.read()[:300].decode("utf-8", "replace")
                results["gotify"] = f"lỗi: HTTP {e.code} {_short(body)}"
            except Exception as e:  # noqa: BLE001
                results["gotify"] = f"lỗi: {e}"
        return results


ICONS = {"down": "🔴", "up": "🟢", "warn": "🟠", "info": "🔵"}


class Monitor:
    """Giữ trạng thái mới nhất của mọi router/thiết bị và quyết định khi nào báo."""

    def __init__(self, store, notifier, cfg):
        self.store = store
        self.notifier = notifier
        self.down_after = int(cfg.get("DOWN_AFTER", 2))
        self.cpu_alert = float(cfg.get("CPU_ALERT", 90))
        self.temp_alert = float(cfg.get("TEMP_ALERT", 75))
        self.state = {}
        self.tstate = {}
        self.lock = threading.Lock()

    # ---------- truy vấn ----------
    def get(self, rid):
        with self.lock:
            return dict(self.state.get(rid) or {"status": "unknown"})

    def target_state(self, tid):
        with self.lock:
            return dict(self.tstate.get(tid) or {"status": "unknown"})

    def forget(self, rid):
        with self.lock:
            self.state.pop(rid, None)

    def forget_target(self, tid):
        with self.lock:
            self.tstate.pop(tid, None)

    # ---------- gửi ----------
    @staticmethod
    def in_maint(router, now=None):
        return (router.get("maint_until") or 0) > (now or time.time())

    def _event(self, router, level, kind, msg, notify=True, priority=5, target=None, title=None):
        muted = self.in_maint(router)
        log_msg = msg + (" (đang bảo trì, không gửi cảnh báo)" if muted and notify else "")
        self.store.add_event(router["id"], level, kind, log_msg, target_id=target["id"] if target else None)
        if not notify or muted or not router.get("alerts", 1):
            return False
        if target is not None and not target.get("alerts", 1):
            return False
        extra = []
        if router.get("customer_id"):
            c = self.store.customer(router["customer_id"])
            if c and c.get("tg_chat"):
                extra.append(c["tg_chat"])
        head = title or router["name"]
        self.notifier.send(f"{ICONS.get(level, '')} {head}", msg, priority, extra_chats=extra)
        return True

    # ---------- router ----------
    def process(self, router, res):
        rid = router["id"]
        with self.lock:
            st = self.state.setdefault(rid, {"status": "unknown", "fails": 0})
        now = res["ts"]
        maint = self.in_maint(router, now)

        # hết bảo trì mà router vẫn đang rớt -> báo bù
        if not maint and st.get("muted_down") and st["status"] == "down" and not res["ok"]:
            st["muted_down"] = False
            self._event(router, "down", "down",
                        f"Hết bảo trì nhưng vẫn mất kết nối từ {fmt_duration(now - st.get('down_since', now))} trước: "
                        f"{res.get('error')}", priority=8)

        if not res["ok"]:
            st["fails"] = st.get("fails", 0) + 1
            st["error"] = res.get("error")
            st["last_try"] = now
            if st["fails"] >= self.down_after and st["status"] != "down":
                prev = st["status"]
                st["status"] = "down"
                st["down_since"] = st.get("last_seen") or now
                st["muted_down"] = maint
                self._event(router, "down", "down",
                            f"Mất kết nối: {res.get('error')}"
                            + ("" if prev != "unknown" else " (chưa từng kết nối được)"), priority=8)
            elif st["status"] != "down":
                st["status"] = "warn"
            return

        data = {k: v for k, v in res.items() if k not in ("ok", "targets")}
        prev_data = st.get("data") or {}

        if st["status"] == "down":
            gone = now - st.get("down_since", now)
            extra = ""
            if data.get("uptime_s") is not None and data["uptime_s"] < gone:
                extra = " Router đã khởi động lại (có thể mất điện)."
            self._event(router, "up", "up", f"Đã kết nối lại sau {fmt_duration(gone)}.{extra}")
            st["muted_down"] = False
        elif prev_data.get("uptime_s") is not None and data.get("uptime_s") is not None \
                and data["uptime_s"] + 60 < prev_data["uptime_s"]:
            self._event(router, "warn", "reboot",
                        f"Router vừa khởi động lại (uptime {fmt_duration(data['uptime_s'])}).")

        if prev_data.get("version") and data.get("version") and prev_data["version"] != data["version"]:
            self._event(router, "info", "version",
                        f"RouterOS đổi từ {prev_data['version']} sang {data['version']}.", notify=False)

        cpu = data.get("cpu")
        if cpu is not None:
            if cpu >= self.cpu_alert:
                st["cpu_hits"] = st.get("cpu_hits", 0) + 1
                if st["cpu_hits"] >= 3 and not st.get("cpu_alerted"):
                    st["cpu_alerted"] = True
                    self._event(router, "warn", "cpu", f"CPU cao: {cpu:.0f}%")
            else:
                st["cpu_hits"] = 0
                if st.get("cpu_alerted") and cpu < self.cpu_alert - 10:
                    st["cpu_alerted"] = False
                    self._event(router, "up", "cpu", f"CPU đã bình thường: {cpu:.0f}%", notify=False)

        temp = data.get("temp")
        if temp is not None:
            if temp >= self.temp_alert and not st.get("temp_alerted"):
                st["temp_alerted"] = True
                self._event(router, "warn", "temp", f"Nhiệt độ cao: {temp:.0f}°C")
            elif st.get("temp_alerted") and temp < self.temp_alert - 5:
                st["temp_alerted"] = False
                self._event(router, "up", "temp", f"Nhiệt độ đã giảm: {temp:.0f}°C", notify=False)

        wan_ok = data.get("wan_running")
        if wan_ok is False and st.get("wan_ok") is not False:
            self._event(router, "warn", "wan", f"Cổng WAN {data.get('wan_iface')} không chạy.")
        elif wan_ok is True and st.get("wan_ok") is False:
            self._event(router, "up", "wan", f"Cổng WAN {data.get('wan_iface')} chạy lại.")
        st["wan_ok"] = wan_ok

        st.update({"status": "online", "fails": 0, "error": None, "data": data,
                   "last_seen": now, "last_try": now})

    # ---------- thiết bị / đường WAN ----------
    def process_targets(self, router, targets, results, now):
        """results: {target_id: {ok, rtt, loss, error}}. Chỉ gọi khi đọc được router."""
        for t in targets:
            r = results.get(t["id"])
            if r is None:
                continue
            with self.lock:
                ts = self.tstate.setdefault(t["id"], {"status": "unknown", "fails": 0})
            ts.update({"rtt": r["rtt"], "loss": r["loss"], "error": r["error"], "last_try": now})
            label = "Đường WAN" if t["kind"] == "wan" else "Thiết bị"
            name = f"{t['name']} ({t['address']}"
            name += f" qua {t['interface']})" if t.get("interface") else ")"
            if r["ok"]:
                if ts["status"] == "down":
                    gone = now - ts.get("since", now)
                    self._event(router, "up", "target", f"{label} {name} phản hồi lại sau {fmt_duration(gone)}.",
                                target=t)
                if ts["status"] != "online":
                    ts["since"] = now
                ts.update({"status": "online", "fails": 0, "last_ok": now})
            else:
                ts["fails"] = ts.get("fails", 0) + 1
                if ts["fails"] >= self.down_after and ts["status"] != "down":
                    first = ts["status"] == "unknown"
                    ts["status"] = "down"
                    ts["since"] = ts.get("last_ok") or now
                    self._event(router, "down", "target",
                                f"{label} {name} không phản hồi" + (f": {r['error']}" if r.get("error") else "")
                                + (" (chưa từng phản hồi)" if first else ""),
                                priority=7, target=t)
                elif ts["status"] not in ("down",):
                    ts["status"] = "warn"
