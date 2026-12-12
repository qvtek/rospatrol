"""Theo dõi trạng thái router/thiết bị, sinh sự kiện và gửi thông báo Telegram / Gotify."""
import json
import threading
import time
import urllib.parse
import urllib.error
import urllib.request

UA = {"User-Agent": "RosPatrol/0.3"}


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

    RETRY_S = (60, 300, 900)   # gửi lỗi thì thử lại sau 1, 5, 15 phút

    def send(self, title, body, priority=5, extra_chats=(), wait=False):
        if wait:
            return self._send(title, body, priority, extra_chats)
        threading.Thread(target=self._send_retry, args=(title, body, priority, extra_chats), daemon=True).start()
        return None

    def _send_retry(self, title, body, priority, extra_chats):
        """Gửi; kênh nào lỗi thì thử lại kênh đó, tối đa 3 lần nữa."""
        res = self._send(title, body, priority, extra_chats)
        for delay in self.RETRY_S:
            failed = {k for k, v in res.items() if v != "ok"}
            if not failed:
                return
            time.sleep(delay)
            res = {**res, **self._send(title, body, priority, extra_chats, only=failed)}
        if any(v != "ok" for v in res.values()):
            print(f"[notify] bỏ tin sau khi thử lại 3 lần: {title}", flush=True)

    def telegram(self, chat, text):
        data = urllib.parse.urlencode({"chat_id": chat, "text": text, "parse_mode": "HTML",
                                       "disable_web_page_preview": "true"}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{self.tg_token}/sendMessage", data, UA)
        urllib.request.urlopen(req, timeout=10).read()

    def _send(self, title, body, priority, extra_chats=(), only=None):
        results = {}
        text = f"<b>{_html(title)}</b>\n{_html(body)}"
        if self.tg_token:
            chats = [c for c in [self.tg_chat, *extra_chats] if c]
            for c in dict.fromkeys(chats):
                key = "telegram" if c == self.tg_chat else f"telegram {c}"
                if only is not None and key not in only:
                    continue
                try:
                    self.telegram(c, text)
                    results[key] = "ok"
                except Exception as e:  # noqa: BLE001
                    results[key] = f"lỗi: {e}"
        if self.gotify_url and self.gotify_token and (only is None or "gotify" in only):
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
        for k, v in results.items():
            if v != "ok":
                print(f"[notify] {k} {v} — tin: {title}", flush=True)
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
        self.nas_temp_alert = float(cfg.get("NAS_TEMP_ALERT", 70))
        self.disk_temp_alert = float(cfg.get("DISK_TEMP_ALERT", 55))
        self.vol_alert = float(cfg.get("VOLUME_ALERT", 90))
        self.ap_util_alert = float(cfg.get("AP_UTIL_ALERT", 80))      # % độ nghẽn kênh của một radio
        self.ap_client_alert = int(cfg.get("AP_CLIENT_ALERT", 60))     # số client trên một AP, 0 = tắt
        # Gom tin: trong GROUP_S giây, các tin rớt (hoặc có lại) của cùng một khách gộp thành 1 tin.
        # Cúp điện một chỗ là router, AP, NAS, thiết bị ping rớt gần như cùng lúc; không gom thì Gotify réo cả chục tin.
        self.group_s = float(cfg.get("ALERT_GROUP_S", 60))
        self._pend = {}
        self._plock = threading.Lock()
        self.state = {}
        self.tstate = {}
        self.nstate = {}
        self.lock = threading.Lock()
        self._saved = None
        self.load()

    # ---------- giữ trạng thái qua lần khởi động lại ----------
    # Trước 0.4.6 trạng thái chỉ nằm trong RAM: cập nhật bản mới / khởi động lại container lúc một thiết bị
    # (hay một AP trong cụm) đang rớt thì khi nó có lại không còn ai nhớ là nó đã rớt, nên không báo "có lại".
    _SKIP = ("data", "error", "cnt")

    def _dump(self):
        def clean(st):
            out = {k: v for k, v in st.items() if k not in self._SKIP}
            if isinstance(out.get("disk_ids"), set):
                out["disk_ids"] = sorted(out["disk_ids"])
            return out
        with self.lock:
            return {"r": {str(k): clean(v) for k, v in self.state.items()},
                    "t": {str(k): clean(v) for k, v in self.tstate.items()},
                    "n": {str(k): clean(v) for k, v in self.nstate.items()}}

    def save(self):
        try:
            raw = json.dumps(self._dump(), ensure_ascii=False, sort_keys=True, default=str)
        except (TypeError, ValueError):
            return
        if raw != self._saved:
            self.store.set_meta("alert_state", raw)
            self._saved = raw

    def load(self):
        try:
            d = json.loads(self.store.meta("alert_state") or "{}")
        except ValueError:
            return
        for key, target in (("r", self.state), ("t", self.tstate), ("n", self.nstate)):
            for k, v in (d.get(key) or {}).items():
                if not isinstance(v, dict):
                    continue
                v["fails"] = 0
                if "disk_ids" in v:
                    v["disk_ids"] = set(v["disk_ids"] or [])
                # trạng thái "warn" (đọc lỗi một lần) không cần giữ; "down" và các cờ cảnh báo thì giữ
                if v.get("status") == "warn":
                    v["status"] = "online"
                try:
                    target[int(k)] = v
                except ValueError:
                    pass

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

    def nas_state(self, nid):
        with self.lock:
            return dict(self.nstate.get(nid) or {"status": "unknown"})

    def forget_nas(self, nid):
        with self.lock:
            self.nstate.pop(nid, None)

    # ---------- gửi ----------
    @staticmethod
    def in_maint(router, now=None):
        return (router.get("maint_until") or 0) > (now or time.time())

    def _event(self, router, level, kind, msg, notify=True, priority=5, target=None, title=None, nas=False):
        muted = self.in_maint(router)
        log_msg = msg + (" (đang bảo trì, không gửi cảnh báo)" if muted and notify else "")
        if nas:
            self.store.add_event(None, level, kind, log_msg, nas_id=router["id"])
        else:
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
        phase = self._phase(level, kind)
        if phase and self.group_s > 0:
            self._queue(router.get("customer_id"), phase, head, msg, priority, extra)
        else:
            self.notifier.send(f"{ICONS.get(level, '')} {head}", msg, priority, extra_chats=extra)
        return True

    # ---------- gom tin ----------
    _DOWN_KINDS = ("down", "target", "apdown")
    _UP_KINDS = ("up", "target", "apdown", "reboot")

    @classmethod
    def _phase(cls, level, kind):
        """Tin nào được gom: mất kết nối, có lại, khởi động lại. Còn CPU, nhiệt, ổ, nghẽn… gửi riêng như cũ."""
        if level == "down" and kind in cls._DOWN_KINDS:
            return "down"
        if (level == "up" and kind in cls._UP_KINDS) or (level == "warn" and kind == "reboot"):
            return "up"
        return None

    def _queue(self, cid, phase, head, msg, priority, extra):
        key = (cid, phase)
        with self._plock:
            g = self._pend.get(key)
            if g is None:
                g = self._pend[key] = {"items": [], "extra": list(extra), "prio": priority}
                t = threading.Timer(self.group_s, self._flush_group, args=(key,))
                t.daemon = True
                g["timer"] = t
                t.start()
            g["items"].append((head, msg))
            g["prio"] = max(g["prio"], priority)

    def _flush_group(self, key, wait=False):
        with self._plock:
            g = self._pend.pop(key, None)
        if not g:
            return
        cid, phase = key
        items = g["items"]
        icon = ICONS["down" if phase == "down" else "up"]
        if len(items) == 1:
            head, msg = items[0]
            self.notifier.send(f"{icon} {head}", msg, g["prio"], extra_chats=g["extra"], wait=wait)
            return
        c = self.store.customer(cid) if cid else None
        who = c["name"] if c else "Thiết bị chưa gán khách"
        heads = list(dict.fromkeys(h for h, _ in items))
        if phase == "down":
            title = f"{icon} {who}: {len(heads)} thiết bị mất kết nối cùng lúc" if len(heads) > 1 \
                else f"{icon} {heads[0]}: {len(items)} cảnh báo"
            lead = "Rớt gần như cùng lúc, có thể do cúp điện hoặc đứt đường mạng chung.\n" if len(heads) > 1 else ""
        else:
            title = f"{icon} {who}: {len(heads)} thiết bị đã có lại" if len(heads) > 1 \
                else f"{icon} {heads[0]}: {len(items)} thông báo"
            lead = ""
        lines = [f"• {h}: {m}" if len(heads) > 1 else f"• {m}" for h, m in items]
        self.notifier.send(title, lead + "\n".join(lines), g["prio"], extra_chats=g["extra"], wait=wait)

    def flush_alerts(self):
        """Gửi ngay các tin đang chờ gom (lúc tắt app)."""
        with self._plock:
            keys = list(self._pend)
            for k in keys:
                self._pend[k]["timer"].cancel()
        for k in keys:
            self._flush_group(k, wait=True)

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

    # ---------- NAS ----------
    def _flag(self, nas, st, key, active, level, msg_on, msg_off=None, priority=6, notify_off=True):
        """Báo một lần khi vấn đề xuất hiện, báo hết khi vấn đề qua. Trạng thái nằm trong st['flags']."""
        flags = st.setdefault("flags", {})
        if active and key not in flags:
            flags[key] = {"level": level, "text": msg_on, "since": time.time()}
            self._event(nas, level, key.split(":")[0], msg_on, priority=priority, nas=True)
        elif active:
            flags[key]["text"] = msg_on
        elif not active and key in flags:
            old = flags.pop(key)
            if msg_off:
                if old.get("level") == "down" and old.get("since"):
                    msg_off = f"{msg_off.rstrip('.')} sau {fmt_duration(time.time() - old['since'])}."
                self._event(nas, "up", key.split(":")[0], msg_off, notify=notify_off, nas=True)

    def process_nas(self, nas, res):
        nid = nas["id"]
        lb = "AP" if nas.get("kind") == "ap" else "NAS"
        with self.lock:
            st = self.nstate.setdefault(nid, {"status": "unknown", "fails": 0})
        now = res["ts"]
        maint = self.in_maint(nas, now)

        if not maint and st.get("muted_down") and st["status"] == "down" and not res["ok"]:
            st["muted_down"] = False
            self._event(nas, "down", "down",
                        f"Hết bảo trì nhưng {lb} vẫn mất kết nối từ {fmt_duration(now - st.get('down_since', now))} trước: "
                        f"{res.get('error')}", priority=8, nas=True)

        if not res["ok"]:
            st["fails"] = st.get("fails", 0) + 1
            st["error"] = res.get("error")
            st["last_try"] = now
            if st["fails"] >= self.down_after and st["status"] != "down":
                prev = st["status"]
                st["status"] = "down"
                st["down_since"] = st.get("last_seen") or now
                st["muted_down"] = maint
                self._event(nas, "down", "down", f"{lb} mất kết nối: {res.get('error')}"
                            + ("" if prev != "unknown" else " (chưa từng kết nối được)"), priority=8, nas=True)
            elif st["status"] != "down":
                st["status"] = "warn"
            return

        data = {k: v for k, v in res.items() if k != "ok"}
        prev = st.get("data") or {}
        if st["status"] == "down":
            gone = now - st.get("down_since", now)
            extra = ""
            if data.get("uptime_s") is not None and data["uptime_s"] < gone:
                extra = f" {lb} đã khởi động lại (có thể mất điện)."
            self._event(nas, "up", "up", f"{lb} kết nối lại sau {fmt_duration(gone)}.{extra}", nas=True)
            st["muted_down"] = False
        elif prev.get("uptime_s") is not None and data.get("uptime_s") is not None \
                and data["uptime_s"] + 60 < prev["uptime_s"] and prev.get("conductor") == data.get("conductor"):
            self._event(nas, "warn", "reboot", f"{lb} vừa khởi động lại (uptime {fmt_duration(data['uptime_s'])}).",
                        nas=True)
        if prev.get("os") and data.get("os") and prev["os"] != data["os"]:
            self._event(nas, "info", "version", f"Hệ điều hành đổi từ {prev['os']} sang {data['os']}.",
                        notify=False, nas=True)

        if nas.get("kind") == "ap":
            self._process_ap(nas, st, data, prev, now)
            st.update({"status": "online", "fails": 0, "error": None, "data": data, "last_seen": now, "last_try": now})
            return

        f = lambda *a, **k: self._flag(nas, st, *a, **k)  # noqa: E731
        f("system", data.get("sys_status") == 2, "down", "NAS báo lỗi hệ thống (System status: Failed).",
          "Trạng thái hệ thống NAS đã bình thường.", priority=8)
        f("power", data.get("power_ok") is False, "down", "NAS báo lỗi nguồn.", "Nguồn NAS đã bình thường.", priority=8)
        f("fan", data.get("fan_sys_ok") is False or data.get("fan_cpu_ok") is False, "warn", "Quạt NAS báo lỗi.",
          "Quạt NAS đã bình thường.", priority=7)
        t = data.get("temp")
        if t is not None:
            hot = t >= self.nas_temp_alert or ("temp" in st.get("flags", {}) and t >= self.nas_temp_alert - 5)
            f("temp", hot, "warn", f"Nhiệt độ NAS cao: {t:.0f}°C", f"Nhiệt độ NAS đã giảm: {t:.0f}°C", notify_off=False)

        seen = set()
        for d in data.get("disks") or []:
            key = d["id"]
            seen.add(key)
            label = f"{d['id']}" + (f" ({d['model']})" if d.get("model") else "")
            # Theo đúng đánh giá của DSM: trạng thái hỏng hoặc sức khoẻ Cảnh báo/Nghiêm trọng/Sắp hỏng.
            # Bad sector thì DSM tự có ngưỡng; ở đây chỉ báo khi số bad sector TĂNG so với lần đọc trước.
            failed = d.get("status") in (4, 5) or d.get("health") in (3, 4)
            warned = not failed and d.get("health") == 2
            why = d.get("health_text") if d.get("health") in (2, 3, 4) else d.get("status_text")
            if d.get("bad_sectors"):
                why = f"{why}, {d['bad_sectors']} bad sector"
            f(f"disk:{key}", failed or warned, "down" if failed else "warn",
              f"Ổ {label} {'hỏng' if failed else 'bị DSM cảnh báo'}: {why}.", f"Ổ {label} đã bình thường.",
              priority=8 if failed else 7)
            bad_prev = st.setdefault("bad", {}).get(key)
            bad_now = d.get("bad_sectors")
            if bad_now is not None:
                if bad_prev is not None and bad_now > bad_prev:
                    self._event(nas, "warn", "badsector",
                                f"Ổ {label} tăng bad sector: {bad_prev} → {bad_now}"
                                f" (DSM đánh giá: {d.get('health_text') or d.get('status_text')}).", priority=6, nas=True)
                st["bad"][key] = bad_now
            dt = d.get("temp")
            if dt is not None:
                hot = dt >= self.disk_temp_alert or (f"dtemp:{key}" in st.get("flags", {}) and dt >= self.disk_temp_alert - 3)
                f(f"dtemp:{key}", hot, "warn", f"Ổ {d['id']} nóng: {dt:.0f}°C", f"Ổ {d['id']} đã nguội: {dt:.0f}°C",
                  notify_off=False)
        known = st.setdefault("disk_ids", set())
        for key in known - seen:
            if data.get("disks") is not None and prev.get("disks"):
                f(f"missing:{key}", True, "down", f"Không thấy ổ {key} nữa (bị rút hoặc chết hẳn).", priority=8)
        for key in seen:
            f(f"missing:{key}", False, "down", "", f"Ổ {key} đã có lại.")
        st["disk_ids"] = known | seen

        for r in data.get("raids") or []:
            s_ = r.get("status")
            f(f"raid:{r['name']}", s_ in (11, 12), "down", f"{r['name']}: {r['status_text']}.",
              f"{r['name']} đã bình thường.", priority=9)
        for v in data.get("volumes") or []:
            p = v["used"] * 100 / v["total"]
            key = f"volume:{v['name']}"
            full = p >= self.vol_alert or (key in st.get("flags", {}) and p >= self.vol_alert - 3)
            f(key, full, "warn", f"{v['name']} sắp đầy: {p:.0f}% ({_gb(v['used'])}/{_gb(v['total'])}).",
              f"{v['name']} đã bớt đầy: {p:.0f}%.", notify_off=False)
        if data.get("upgrade") and not prev.get("upgrade"):
            self._event(nas, "info", "upgrade", "Có bản cập nhật DSM mới.", notify=False, nas=True)

        st.update({"status": "online", "fails": 0, "error": None, "data": data, "last_seen": now, "last_try": now})

    # ---------- AP Wi-Fi ----------
    def _sustain(self, st, key, cond, n=3):
        """Đúng n lần đọc liên tiếp mới tính (tránh báo vì một lúc nghẽn thoáng qua)."""
        c = st.setdefault("cnt", {})
        c[key] = c.get(key, 0) + 1 if cond else 0
        return c[key] >= n

    def _process_ap(self, dev, st, data, prev, now):
        f = lambda *a, **k: self._flag(dev, st, *a, **k)  # noqa: E731
        flags = st.setdefault("flags", {})
        if data.get("not_vc"):
            f("notvc", True, "warn", "Đang hỏi một AP thường, không phải Virtual Controller: không thấy danh sách AP. "
              "Hãy đặt VC IP cho cụm và nhập IP đó.", notify_off=False)
        else:
            f("notvc", False, "warn", "")
        old_aps = {a["mac"]: a for a in prev.get("aps") or []}
        seen = set()
        for a in data.get("aps") or []:
            seen.add(a["mac"])
            nm = a["name"]
            f(f"apdown:{a['mac']}", not a.get("up", True), "down", f"AP {nm} trong cụm bị rớt.", f"AP {nm} đã có lại.",
              priority=8)
            o = old_aps.get(a["mac"])
            if o and a.get("up") and o.get("uptime_s") and a.get("uptime_s") is not None \
                    and a["uptime_s"] + 60 < o["uptime_s"]:
                self._event(dev, "warn", "reboot", f"AP {nm} vừa khởi động lại (uptime {fmt_duration(a['uptime_s'])}).",
                            nas=True)
            if self.ap_client_alert > 0:
                cl = a.get("clients") or 0
                key = f"crowd:{a['mac']}"
                busy = cl >= self.ap_client_alert or (key in flags and cl >= self.ap_client_alert * 0.85)
                f(key, self._sustain(st, key, busy), "warn", f"AP {nm} quá đông: {cl} client.",
                  f"AP {nm} đã bớt đông: {cl} client.", notify_off=False)
            for r in a.get("radios") or []:
                key = f"util:{a['mac']}:{r['index']}"
                u = r.get("util")
                busy = u is not None and (u >= self.ap_util_alert or (key in flags and u >= self.ap_util_alert - 10))
                band = r.get("band") or f"radio {r['index']}"
                f(key, self._sustain(st, key, busy), "warn",
                  f"AP {nm} sóng {band} nghẽn: kênh {r.get('channel')} bận {u:.0f}%." if u is not None else "",
                  f"AP {nm} sóng {band} hết nghẽn.", notify_off=False)
        # AP biến mất khỏi bảng của Virtual Controller (rút điện lâu, Instant xoá khỏi danh sách)
        for mac, o in old_aps.items():
            if mac not in seen and data.get("aps"):
                f(f"apdown:{mac}", True, "down", f"Không thấy AP {o['name']} trong cụm nữa.", priority=8)
        if prev.get("conductor") and data.get("conductor") and prev["conductor"] != data["conductor"]:
            self._event(dev, "info", "conductor", f"Virtual Controller chuyển từ {prev['conductor']} sang {data['conductor']}.",
                        notify=False, nas=True)
        cpu = data.get("cpu")
        f("cpu", self._sustain(st, "cpu", cpu is not None and cpu >= self.cpu_alert), "warn",
          f"CPU AP cao: {cpu:.0f}%." if cpu is not None else "", "CPU AP đã bình thường.", notify_off=False)


def _gb(b):
    tb = b / 1e12
    return f"{tb:.1f} TB" if tb >= 1 else f"{b / 1e9:.0f} GB"
