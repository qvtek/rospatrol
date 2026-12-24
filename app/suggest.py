"""Tự soạn phần Đề xuất của báo cáo tháng từ số liệu (không dùng AI, chạy theo luật).

Giọng viết theo skill humanizer của anh Quyên: câu ngắn, có số liệu, tên thiết bị, ngày giờ;
xưng "bên em", gọi khách là "anh" (anh Quyên sửa xưng hô ngay trên báo cáo nếu cần).
Không dùng chữ sáo (đảm bảo, tối ưu, giải pháp toàn diện…), không dấu gạch dài, không câu chào kết.

Mỗi đề xuất có id cố định (theo luật + thiết bị) để lưu trạng thái Giữ / Sửa / Xoá theo khách + tháng.
"""
from datetime import datetime

AP_CLIENT_BUSY = 40     # AP có lúc từ ngần này máy trở lên thì nhắc khu vực đông
RADIO_UTIL_BUSY = 50    # (dữ liệu cũ chưa có busy_s) kênh nghẽn trung bình từ ngần này % trở lên
RADIO_BUSY_PER_DAY = 3600  # kênh bận trên 50% trung bình từ 1 giờ mỗi ngày trở lên thì đề xuất
CPU_AVG_BUSY = 50
TEMP_ROUTER_HOT = 70
TEMP_DISK_HOT = 55
LINK_DOWNS_MANY = 10


def _when(ts, tz):
    return datetime.fromtimestamp(ts, tz).strftime("%H:%M ngày %d/%m")


def _join(names):
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " và " + names[-1]


def _ap(label):
    return label if str(label).lower().startswith("ap") else f"AP {label}"


def _ports(items):
    names = [x for x in items if x]
    return f"đường {_join(names)}" if names else "đường Internet"


def _sec_lines(d):
    """Kết quả quét bảo mật của router -> [(id, mức, câu)]. Mức crit được đưa lên đầu mục Đề xuất."""
    r, scan = d["r"], d.get("secscan") or {}
    name = r["name"]
    out = []
    infos = []
    for f in scan.get("findings", []):
        k, it = f["id"], f.get("items") or []
        t = None
        if k == "fw-input":
            t = (f"Router {name} chưa chặn truy cập từ Internet vào chính router trên {_ports(it)}. "
                 "Ai dò ra IP cũng thấy được các cổng quản trị như Winbox, SSH và thử mật khẩu được. "
                 "Bên em sẽ thêm rule chặn, chỉ chừa máy quản trị.")
        elif k == "fw-input-udp":
            t = (f"Router {name} mới chặn TCP từ Internet vào router trên {_ports(it)}, còn UDP thì chưa. "
                 "Bên em sẽ thêm rule chặn UDP, chỉ chừa các cổng VPN đang dùng.")
        elif k == "fw-forward":
            t = (f"Router {name} chưa chặn kết nối lạ từ Internet đi vào mạng nội bộ trên {_ports(it)}. "
                 "Bên em sẽ thêm rule chặn, các cổng đã mở cho camera hay phần mềm vẫn chạy bình thường.")
        elif k == "dns-open":
            t = (f"Router {name} đang trả lời truy vấn DNS cho cả Internet ({_ports(it)}). "
                 "Kẻ xấu có thể mượn router này để tấn công nơi khác, làm nghẽn luôn đường mạng của anh. "
                 "Bên em sẽ chặn cổng 53 từ ngoài vào, máy trong mạng vẫn dùng DNS của router như cũ.")
        elif k == "wifi-open":
            t = (f"Wi-Fi {_join(it)} trên router {name} không đặt mật khẩu. Bên em sẽ đặt mật khẩu WPA2. "
                 "Nếu anh cố ý để mở cho khách thì báo bên em tách riêng mạng khách với mạng nội bộ.")
        elif k == "snmp-write":
            t = (f"SNMP trên router {name} có community {_join(it)} được quyền ghi, tức là sửa được cấu hình "
                 "router từ xa. Bên em sẽ tắt quyền ghi.")
        elif k == "socks":
            t = (f"Router {name} đang bật SOCKS proxy, người ngoài có thể mượn đường mạng của anh để đi Internet. "
                 "Bên em sẽ tắt.")
        elif k == "pptp":
            t = (f"Router {name} đang bật VPN kiểu PPTP, kiểu này đã bị bẻ mã từ lâu. "
                 "Bên em sẽ chuyển sang WireGuard hoặc L2TP/IPsec.")
        elif k == "svc-plain":
            # router đang được RosPatrol đọc qua api thường thì không đề xuất tắt api
            used_api = not r.get("use_ssl") and r.get("conn_type") != "push"
            it = [x for x in it if not (used_api and x.startswith("api "))]
            if it:
                t = (f"Router {name} còn bật {_join(it)}. Các dịch vụ này không mã hoá, mật khẩu đi trên mạng "
                     "dạng chữ thường. Bên em sẽ tắt, quản trị qua Winbox và SSH.")
        elif k == "svc-any":
            t = (f"Các dịch vụ quản trị {_join(it)} trên router {name} chưa giới hạn địa chỉ được vào. "
                 "Bên em sẽ chỉ cho mạng nội bộ và máy quản trị vào.")
        elif k == "admin":
            t = (f"Router {name} còn tài khoản admin mặc định. Các đợt dò mật khẩu trên mạng đều thử admin trước. "
                 "Bên em sẽ tạo tài khoản quản trị riêng rồi tắt admin.")
        elif k == "upnp":
            t = (f"Router {name} đang bật UPnP, máy nào trong mạng cũng tự mở cổng ra Internet được, "
                 "kể cả máy nhiễm mã độc. Nếu không có đầu game hay ứng dụng cần UPnP thì bên em sẽ tắt.")
        elif k == "proxy":
            t = f"Router {name} đang bật web proxy. Nếu không dùng thì bên em sẽ tắt để người ngoài không mượn được."
        elif k == "smb":
            t = f"Router {name} đang bật chia sẻ file SMB. Router không nên chạy SMB, bên em sẽ tắt."
        elif k == "l2tp":
            t = (f"VPN L2TP trên router {name} chạy không có IPsec nên dữ liệu qua VPN không được mã hoá. "
                 "Bên em sẽ bật IPsec.")
        elif k == "btest":
            extra = ", không cần đăng nhập" if it else ""
            t = (f"Router {name} đang bật máy chủ đo tốc độ (bandwidth-test){extra}. Ai vào được có thể chạy đo "
                 "làm nghẽn đường mạng. Bên em sẽ tắt khi không cần đo.")
        elif k == "romon":
            t = (f"Router {name} đang bật RoMON, cho phép quản trị router không qua firewall. "
                 "Nếu không dùng thì bên em sẽ tắt.")
        elif k == "mac":
            t = (f"{_join(it)} trên router {name} đang mở trên mọi cổng, kể cả cổng Internet. "
                 "Bên em sẽ giới hạn chỉ trong mạng nội bộ.")
        elif k == "snmp-weak":
            t = (f"SNMP trên router {name} còn dùng community {_join(it)} mặc định hoặc mở cho mọi địa chỉ. "
                 "Bên em sẽ đổi community và chỉ cho máy giám sát đọc.")
        elif k == "wifi-weak":
            t = (f"Wi-Fi {_join(it)} trên router {name} còn cho kiểu mã hoá cũ WPA/TKIP, dễ bị bẻ. "
                 "Bên em sẽ chuyển sang WPA2 (AES), máy cũ quá không vào được thì bên em báo anh trước.")
        elif k == "wifi-wps":
            t = (f"Wi-Fi {_join(it)} trên router {name} đang bật WPS, có thể vào mạng mà không cần mật khẩu. "
                 "Bên em sẽ tắt WPS.")
        elif k == "cert":
            t = f"Chứng chỉ {_join(it)} trên router {name} sắp hết hạn. Bên em sẽ tạo chứng chỉ mới."
        elif k == "wan-lan":
            t = (f"Cổng {_join(it)} trên router {name} vừa nằm trong nhóm WAN vừa trong nhóm LAN, "
                 "nên rule chặn từ Internet không áp đúng cho cổng này. Bên em sẽ sửa lại.")
        elif k == "ipv6":
            what = _join([{"input": "vào router", "forward": "vào mạng nội bộ"}[c] for c in it if c in
                          ("input", "forward")])
            t = (f"Router {name} đang có IPv6 nhưng chưa chặn truy cập từ Internet qua IPv6 ({what}). "
                 "Bên em sẽ thêm rule chặn cho IPv6.")
        elif k == "invalid":
            infos.append("chưa bỏ các gói tin lỗi (invalid)")
        elif k == "discovery":
            infos.append("đang báo tên và phiên bản router ra mọi cổng (neighbor discovery)")
        if t:
            out.append((f"r{r['id']}-sec-{k}", f["sev"], t))
    if infos:
        out.append((f"r{r['id']}-sec-minor", "info",
                    f"Vài chỗ nhỏ trên router {name}: {_join(infos)}. Bên em sẽ chỉnh luôn trong lần ghé tới."))
    return out


def _ros_line(d, mins):
    """Router chạy RouterOS thấp hơn mốc anh Quyên đặt cho cùng dòng (6.x hoặc 7.x). Không bao giờ đề xuất 6 lên 7."""
    from secscan import below_min, ver_tuple
    cur = (d.get("version") or (None, None))[1]
    target = below_min(cur, mins)
    if not target:
        return None
    vt = ver_tuple(cur)
    shown = ".".join(str(x) for x in vt)
    return (f"r{d['r']['id']}-ros",
            f"Router {d['r']['name']} đang chạy RouterOS {shown}, thấp hơn bản {target} bên em đang dùng cho "
            f"các router dòng {vt[0]}.x. Bên em đề xuất nâng lên {target}, hẹn ngoài giờ làm việc, "
            "mất khoảng 10 phút.")


def build(rep, fmt):
    """rep: kết quả report.build(); fmt: các hàm định dạng của report (fmt_dur, fmt_pct, num, fmt_when, fmt_bytes).
    Trả về [{"id", "text"}]."""
    tz = rep["tz"]
    out = []

    def add(key, text):
        out.append({"id": key, "text": " ".join(text.split())})

    inc = rep.get("raw_incidents", [])
    top = []  # lỗi bảo mật nghiêm trọng: đưa lên đầu mục Đề xuất

    # ---------- router ----------
    for d in rep["routers"]:
        r, s = d["r"], d["s"]
        name = r["name"]
        if not s:
            continue
        all_downs = [e for e in inc if e["rid"] == r["id"] and not e["tid"] and e["level"] == "down" and not e["maint"]]
        # lần mất kết nối do phía máy giám sát mất mạng (nhiều khách rớt cùng lúc) thì không tính cho khách
        downs = [e for e in all_downs if not e.get("mon")]
        mon_n = len(all_downs) - len(downs)
        if mon_n:
            outages, down_s = len(downs), sum(e["dur_s"] or 0 for e in downs)
            long_s = max((e["dur_s"] or 0 for e in downs), default=0)
        else:  # số trong bảng Độ ổn định (tính từ số liệu đọc được), để hai chỗ ghi khớp nhau
            outages, down_s, long_s = s["outages"], s["down_s"], s["longest"]
        if downs and (outages >= 3 or long_s >= 1800):
            longest = max(downs, key=lambda e: e["dur_s"] or 0)
            t = (f"Router {name} rớt {outages} lần trong tháng"
                 + (" (không tính lần mất mạng phía bên em)" if mon_n == 1 else
                    f" (không tính {mon_n} lần mất mạng phía bên em)" if mon_n else "")
                 + f", tổng cộng {fmt['dur'](down_s)}, lâu nhất {fmt['dur'](long_s)} lúc {_when(longest['ts'], tz)}.")
            # thiết bị khác của khách cũng rớt cùng lúc (lệch dưới 5 phút) thì nghi mất điện / mất mạng chung
            same = sorted({e["who_dev"] for e in inc if e["level"] == "down" and not e["tid"] and not e.get("mon")
                           and e["who_dev"] != name and abs(e["ts"] - longest["ts"]) <= 300})
            if same:
                t += (f" Cùng lúc đó {_join(same)} cũng mất kết nối, có thể chỗ đặt thiết bị bị cúp điện. "
                      "Bên em đề xuất gắn UPS cho tủ mạng để router vẫn chạy khi mất điện ngắn.")
            else:
                t += " Bên em sẽ kiểm tra lại nguồn điện và đường dây Internet vào router này."
            add(f"r{r['id']}-down", t)

        for tg in d["targets"]:
            tt, ts_ = tg["t"], tg["s"]
            is_wan = tt.get("kind") == "wan"
            if ts_["uptime"] is not None and ts_["uptime"] < 50:
                continue  # gom riêng ở dưới
            if is_wan and (ts_["outages"] >= 3 or ts_["down_s"] >= 3600):
                add(f"t{tt['id']}-wan",
                    f"Đường Internet {tt['name']} của router {name} mất {ts_['outages']} lần, tổng {fmt['dur'](ts_['down_s'])}. "
                    "Nếu lần nào cũng mất cả đường thì anh báo nhà mạng kiểm tra lại giúp em, "
                    "bên em gửi kèm giờ mất để nhà mạng dò.")
            elif not is_wan and ts_["outages"] >= 5:
                add(f"t{tt['id']}-flap",
                    f"{tt['name']} mất kết nối {ts_['outages']} lần trong tháng, tổng {fmt['dur'](ts_['down_s'])}. "
                    "Bên em sẽ kiểm tra lại dây mạng và nguồn của thiết bị này.")
        dead = [tg["t"]["name"] for tg in d["targets"] if tg["s"]["uptime"] is not None and tg["s"]["uptime"] < 50]
        if dead:
            add(f"r{r['id']}-dead",
                f"{_join(dead)} gần như không phản hồi cả tháng. "
                "Bên em sẽ qua kiểm tra. Nếu thiết bị đã gỡ hoặc đổi chỗ thì anh báo em để bỏ khỏi danh sách theo dõi.")

        if s["cpu_avg"] is not None and s["cpu_avg"] >= CPU_AVG_BUSY:
            pk = d["pk"].get("cpu")
            add(f"r{r['id']}-cpu",
                f"CPU router {name} trung bình {fmt['pct'](s['cpu_avg'], 0)}"
                + (f", có lúc lên {fmt['pct'](pk[0], 0)} ({fmt['when'](pk[1], tz)})" if pk else "") + ". "
                "Router đang chạy khá nặng. Nếu sắp tới thêm người hoặc thêm camera thì nên tính nâng router.")
        if s["temp_max"] is not None and s["temp_max"] >= TEMP_ROUTER_HOT:
            pk = d["pk"].get("temp")
            add(f"r{r['id']}-temp",
                f"Router {name} có lúc nóng tới {fmt['num'](s['temp_max'])}°C"
                + (f" ({fmt['when'](pk[1], tz)})" if pk else "") + ". "
                "Anh xem giúp em tủ mạng có bị bí hơi hay nắng chiếu vào không.")
        if d.get("fw_upgrade"):
            add(f"r{r['id']}-fw",
                f"Router {name} có bản firmware {d['fw_upgrade']} mới hơn bản đang chạy. "
                "Bên em sẽ hẹn giờ nâng cấp ngoài giờ làm việc, mất khoảng 5 phút.")
        ros = _ros_line(d, rep.get("ros_min") or {})
        if ros:
            add(*ros)
        for key, sev, text in _sec_lines(d):
            if sev == "crit":
                top.append({"id": key, "text": " ".join(text.split())})
            else:
                add(key, text)
        if d["ip_changes"] >= 5 and not d["dns"]:
            add(f"r{r['id']}-ip",
                f"IP công cộng của router {name} đổi {d['ip_changes']} lần trong tháng. "
                "Bên em sẽ bật tên miền DDNS để truy cập camera và router từ xa không bị gián đoạn khi đổi IP.")
        for i in d["ifs"]:
            if (i.get("link_downs") or 0) >= LINK_DOWNS_MANY and (i["up_pct"] or 0) > 0 and fmt["is_port"](i):
                note = f" ({i['comment']})" if i.get("comment") else ""
                add(f"r{r['id']}-if-{i['name']}",
                    f"Cổng {i['name']}{note} của router {name} rớt link {i['link_downs']} lần. "
                    "Có thể dây hoặc đầu bấm bị lỏng, bên em sẽ bấm lại đầu dây cổng này.")

    # ---------- Wi-Fi ----------
    for d in rep["aps"]:
        a = d["a"]
        def per_day(x):
            return x["busy_s"] / x["busy_days"] if x.get("busy_s") is not None and x.get("busy_days") else None
        busy = [x for x in d["radios"]
                if (per_day(x) or 0) >= RADIO_BUSY_PER_DAY
                or (per_day(x) is None and (x["util_avg"] or 0) >= RADIO_UTIL_BUSY)][:3]
        if busy:
            parts = []
            for x in busy:
                pd = per_day(x)
                if pd is not None:
                    p = f"kênh {x['band'] or ''} của {x['ap']} nghẽn trên 50% khoảng {fmt['dur'](pd)} mỗi ngày"
                else:
                    p = f"kênh {x['band'] or ''} của {x['ap']} nghẽn trung bình {fmt['pct'](x['util_avg'], 0)}"
                if x.get("pk"):
                    p += f", có lúc {fmt['pct'](x['pk'][0], 0)} ({fmt['when'](x['pk'][1], tz)})"
                parts.append(p)
            t = "; ".join(parts)
            add(f"a{a['id']}-util",
                t[0].upper() + t[1:] + ". Kênh nghẽn thì Wi-Fi chậm dù sóng vẫn mạnh. "
                f"Bên em sẽ đổi kênh và chỉnh lại công suất phát cho {'các AP này' if len({x['ap'] for x in busy}) > 1 else 'AP này'}.")
        crowded = [x for x in d["aps"] if (x["cl_max"] or 0) >= AP_CLIENT_BUSY]
        if crowded:
            x = max(crowded, key=lambda x: x["cl_max"])
            t = f"{_ap(x['label'])} có lúc tới {fmt['num'](x['cl_max'])} máy kết nối cùng lúc"
            if x.get("pk"):
                t += f" ({fmt['when'](x['pk'][1], tz)})"
            t += "."
            if len(crowded) > 1:
                t += f" Còn {len(crowded) - 1} AP khác cũng có lúc trên {AP_CLIENT_BUSY} máy."
            t += " Nếu khu vực này hay bị chậm vào giờ đông thì nên lắp thêm AP để chia tải."
            add(f"a{a['id']}-crowd", t)
        weak = [x for x in d["aps"] if x["up_pct"] is not None and x["up_pct"] < 99]
        for x in weak[:3]:
            if x["up_pct"] < 80:  # mất phần lớn thời gian: có thể AP được hẹn giờ tắt, hỏi lại trước khi đi kiểm tra
                t = (f"{_ap(x['label'])} chỉ online {fmt['up'](x['up_pct'])} trong tháng. Nếu AP này được hẹn giờ tắt "
                     "(vd. tắt ban đêm) thì anh báo em để bỏ qua, còn không thì bên em sẽ kiểm tra dây mạng và nguồn PoE tới AP này.")
            else:
                t = (f"{_ap(x['label'])} có lúc mất kết nối, online {fmt['up'](x['up_pct'])} trong tháng. "
                     "Bên em sẽ kiểm tra dây mạng và nguồn PoE tới AP này.")
            add(f"a{a['id']}-up-{x['mac']}", t)
        for x in d["aps"]:
            if (x["reboots"] or 0) >= 3:
                add(f"a{a['id']}-reboot-{x['mac']}",
                    f"{_ap(x['label'])} tự khởi động lại {x['reboots']} lần. "
                    "Thường do nguồn PoE yếu hoặc chập chờn, bên em sẽ kiểm tra switch cấp nguồn.")
        b = d.get("bands") or {}
        tot = sum(v or 0 for v in b.values())
        if tot >= 10 and (b.get("2.4G") or 0) / tot >= 0.5:
            add(f"a{a['id']}-24g",
                f"Khoảng {fmt['pct']((b.get('2.4G') or 0) * 100 / tot, 0)} số máy đang bắt sóng 2.4G, chậm hơn 5G. "
                "Bên em đề xuất bật chế độ ưu tiên 5G (band steering) để máy nào bắt được 5G thì tự chuyển qua.")

    # ---------- NAS ----------
    for d in rep["nas"]:
        n = d["n"]
        for x in d["disks"]:
            bf, bl = x["bad_first"], x["bad_last"]
            dname = f"Ổ {x['name']}" + (f" ({x['model']})" if x.get("model") else "")
            warn = x["warn"] and (x.get("health") not in (None, "", "Tốt") or x.get("status") not in (None, "", "Bình thường"))
            state = x.get("health") if x.get("health") not in (None, "", "Tốt") else x.get("status")
            if bl and bf is not None and bl > bf:
                t = f"{dname} trên NAS {n['name']} tăng bad sector từ {bf} lên {bl} trong tháng"
                t += f", NAS cũng báo ổ {str(state).lower()}." if warn else "."
                add(f"n{n['id']}-disk-{x['id']}",
                    t + " Ổ đang xuống cấp, anh nên sao lưu dữ liệu quan trọng. Bên em sẽ báo giá ổ thay.")
            elif warn:
                t = f"{dname} trên NAS {n['name']} đang bị NAS báo {str(state).lower()}"
                t += f", có {bl} bad sector." if bl else "."
                add(f"n{n['id']}-disk-{x['id']}",
                    t + " Anh nên sao lưu dữ liệu quan trọng, bên em sẽ qua kiểm tra ổ.")
            elif bl:
                add(f"n{n['id']}-disk-{x['id']}",
                    f"{dname} trên NAS {n['name']} có {bl} bad sector, trong tháng chưa tăng. "
                    "Bên em vẫn theo dõi, số này tăng là báo anh ngay.")
            if (x["temp_max"] or 0) >= TEMP_DISK_HOT:
                t = f"{dname} có lúc nóng {fmt['num'](x['temp_max'])}°C"
                if x.get("pk"):
                    t += f" ({fmt['when'](x['pk'][1], tz)})"
                add(f"n{n['id']}-hot-{x['id']}",
                    t + ". Anh xem giúp em chỗ đặt NAS có thoáng không, quạt NAS còn chạy đều không.")
        for v in d["vols"]:
            pct = v["used1"] * 100 / v["total"] if v["total"] and v["used1"] is not None else None
            if (v["full_in"] and v["full_in"] <= 90) or (pct and pct >= 85):
                t = f"Volume {v['name']} trên NAS {n['name']} đã dùng {fmt['pct'](pct, 0)}"
                if v["full_in"] and v["full_in"] <= 365:
                    t += f", với tốc độ tăng như tháng này thì khoảng {int(v['full_in'])} ngày nữa sẽ đầy"
                add(f"n{n['id']}-vol-{v['name']}",
                    t + ". Anh nên dọn bớt dữ liệu cũ, hoặc bên em báo giá gắn thêm ổ.")
        bad_raids = [rd for rd in d["raids"] if rd["bad"]]
        if bad_raids:
            st = bad_raids[0]["status"] or "bất thường"
            add(f"n{n['id']}-raid",
                f"{_join(rd['name'] for rd in bad_raids)} trên NAS {n['name']} có lúc báo {str(st).lower()}. "
                "Bên em sẽ qua kiểm tra ổ và dựng lại RAID nếu cần.")
        if d["power_bad"] or d["fan_bad"]:
            what = _join([w for w, f in (("nguồn", d["power_bad"]), ("quạt", d["fan_bad"])) if f])
            add(f"n{n['id']}-hw",
                f"NAS {n['name']} có lúc báo lỗi {what}. Bên em sẽ qua kiểm tra phần cứng.")
        if d["upgrade"]:
            add(f"n{n['id']}-dsm",
                f"NAS {n['name']} có bản cập nhật hệ điều hành mới. Bên em sẽ cập nhật ngoài giờ làm việc.")

    out = top + out
    if not out:
        add("ok", "Tháng này hệ thống chạy ổn định, chưa có gì cần xử lý thêm. Bên em vẫn theo dõi hằng ngày.")
    return out
