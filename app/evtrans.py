"""Dịch câu nhật ký sự kiện (lưu bằng tiếng Việt) sang tiếng Anh lúc trả API.

App TKP Tools gọi API kèm ?lang=en khi đang chạy tiếng Anh. Câu trong DB giữ nguyên tiếng Việt
(web và Telegram vẫn dùng), nên sự kiện cũ cũng dịch được. Dịch theo từng mẫu câu trong
alerts.py, main.py và các thông báo lỗi của collector; phần nào không khớp mẫu thì giữ nguyên.

Khi thêm hoặc sửa câu sự kiện ở chỗ khác, nhớ thêm mẫu ở đây và ca kiểm trong tests/test_evtrans.py.
"""
import re

_D = r"(\d+ ngày \d+ giờ|\d+ giờ \d+ phút|\d+ phút)"

# Mẫu cả câu hoặc đoạn đầu câu, thử theo thứ tự; mẫu cụ thể đứng trước mẫu chung.
_RULES = [
    # ----- router / NAS / AP mất và có lại kết nối
    (rf"Hết bảo trì nhưng (\S+) vẫn mất kết nối từ {_D} trước: ", r"Maintenance ended but \1 is still offline since \2 ago: "),
    (rf"Hết bảo trì nhưng vẫn mất kết nối từ {_D} trước: ", r"Maintenance ended but still offline since \1 ago: "),
    (r"^Mất kết nối: ", "Connection lost: "),
    (r"^(\S+) mất kết nối: ", r"\1 connection lost: "),
    (r" \(chưa từng kết nối được\)", " (never connected)"),
    (rf"^Đã kết nối lại sau {_D}\.", r"Reconnected after \1."),
    (rf"^(\S+) kết nối lại sau {_D}\.", r"\1 reconnected after \2."),
    (r" (\S+) đã khởi động lại \(có thể mất điện\)\.", r" \1 has rebooted (possible power loss)."),
    (r"^(.+?) vừa khởi động lại \(uptime ", r"\1 just rebooted (uptime "),
    (r"^RouterOS đổi từ (.+?) sang (.+)\.$", r"RouterOS changed from \1 to \2."),
    (r"^Hệ điều hành đổi từ (.+?) sang (.+)\.$", r"OS changed from \1 to \2."),
    # ----- CPU, nhiệt độ, WAN
    (r"^CPU AP cao: ", "High AP CPU: "),
    (r"^CPU AP đã bình thường\.", "AP CPU back to normal."),
    (r"^CPU cao: ", "High CPU: "),
    (r"^CPU đã bình thường: ", "CPU back to normal: "),
    (r"^Nhiệt độ NAS cao: ", "High NAS temperature: "),
    (r"^Nhiệt độ NAS đã giảm: ", "NAS temperature down: "),
    (r"^Nhiệt độ cao: ", "High temperature: "),
    (r"^Nhiệt độ đã giảm: ", "Temperature down: "),
    (r"^Cổng WAN (.*?) không chạy\.", r"WAN port \1 is down."),
    (r"^Cổng WAN (.*?) chạy lại\.", r"WAN port \1 is up again."),
    # ----- đích ping (đường WAN, thiết bị)
    (rf"^(Đường WAN|Thiết bị) (.+?) phản hồi lại sau {_D}\.", r"\1 \2 responding again after \3."),
    (r"^(Đường WAN|Thiết bị) (.+?) không phản hồi", r"\1 \2 not responding"),
    (r" \(chưa từng phản hồi\)", " (never responded)"),
    (r"^Đường WAN ", "WAN link "),
    (r"^Thiết bị ", "Device "),
    # ----- NAS
    (r"^NAS báo lỗi hệ thống \(System status: Failed\)\.", "NAS reports a system error (System status: Failed)."),
    (r"^Trạng thái hệ thống NAS đã bình thường", "NAS system status back to normal"),
    (r"^NAS báo lỗi nguồn\.", "NAS reports a power fault."),
    (r"^Nguồn NAS đã bình thường", "NAS power back to normal"),
    (r"^Quạt NAS báo lỗi\.", "NAS fan fault."),
    (r"^Quạt NAS đã bình thường", "NAS fan back to normal"),
    (r"^Ổ (.+?) tăng bad sector: (\d+) → (\d+) \(DSM đánh giá: ", r"Disk \1 bad sectors increased: \2 → \3 (DSM rating: "),
    (r"^Ổ (.+?) hỏng: ", r"Disk \1 failed: "),
    (r"^Ổ (.+?) bị DSM cảnh báo: ", r"Disk \1 flagged by DSM: "),
    (r"^Ổ (.+?) đã bình thường", r"Disk \1 back to normal"),
    (r"^Ổ (.+?) nóng: ", r"Disk \1 hot: "),
    (r"^Ổ (.+?) đã nguội: ", r"Disk \1 cooled down: "),
    (r"^Không thấy ổ (.+?) nữa \(bị rút hoặc chết hẳn\)\.", r"Disk \1 no longer seen (removed or dead)."),
    (r"^Ổ (.+?) đã có lại", r"Disk \1 is back"),
    (r"^(.+?) sắp đầy: ", r"\1 almost full: "),
    (r"^(.+?) đã bớt đầy: ", r"\1 less full: "),
    (r"^Có bản cập nhật DSM mới\.", "A new DSM update is available."),
    # ----- AP Wi-Fi
    (r"^Đang hỏi một AP thường, không phải Virtual Controller: không thấy danh sách AP\. "
     r"Hãy đặt VC IP cho cụm và nhập IP đó\.",
     "Querying a regular AP, not the Virtual Controller: no AP list. Set a VC IP for the cluster and enter that IP."),
    (r"^AP (.+?) trong cụm bị rớt\.", r"AP \1 in the cluster dropped."),
    (r"^AP (.+?) đã có lại", r"AP \1 is back"),
    (r"^AP (.+?) quá đông: (\d+) client\.", r"AP \1 overcrowded: \2 clients."),
    (r"^AP (.+?) đã bớt đông: (\d+) client\.", r"AP \1 less crowded: \2 clients."),
    (r"^AP (.+?) sóng (.+?) nghẽn: kênh (.*?) bận (\d+)%\.", r"AP \1 \2 band congested: channel \3 busy \4%."),
    (r"^AP (.+?) sóng (.+?) hết nghẽn\.", r"AP \1 \2 band no longer congested."),
    (r"^Không thấy AP (.+?) trong cụm nữa\.", r"AP \1 no longer seen in the cluster."),
    (r"^Virtual Controller chuyển từ (.+?) sang (.+)\.$", r"Virtual Controller moved from \1 to \2."),
    # ----- thao tác trên web (main.py)
    (r"^Thêm router (.+?) qua WireGuard, IP đường hầm ", r"Added router \1 via WireGuard, tunnel IP "),
    (r"^Thêm router (.+?) qua API-SSL ", r"Added router \1 via API-SSL "),
    (r"^Thêm router (.+?) \(router tự gửi số liệu về\)", r"Added router \1 (router pushes its own data)"),
    (r"^Thêm (router|NAS|AP) ", lambda m: "Added " + m.group(1) + " "),
    (r"^Tạo lại khoá và lệnh WireGuard", "Regenerated WireGuard keys and commands"),
    (r"^Tạo lại mật khẩu và lệnh API-SSL", "Regenerated API-SSL password and commands"),
    (r"^Tạo lại mã và lệnh tự gửi số liệu", "Regenerated push code and commands"),
    (r"^Bật bảo trì đến (.+?), tạm không gửi cảnh báo\.", r"Maintenance on until \1, alerts paused."),
    (r"^Tắt bảo trì\.", "Maintenance off."),
    # ----- máy chạy RosPatrol mất / có lại Internet (0.5.0)
    (r"^Máy chạy RosPatrol mất Internet: tạm không báo rớt thiết bị, chờ có mạng lại\.",
     "RosPatrol host lost Internet: device-down alerts paused until it is back."),
    (rf"^Máy chạy RosPatrol có Internet lại sau {_D}\.", r"RosPatrol host back online after \1."),
    # ----- đổi cấu hình router (0.5.0): chỉ dịch đầu câu, danh sách thay đổi giữ nguyên
    (r"^Đổi cấu hình( \(.+?\))? lúc bảo trì: ", r"Config changed\1 during maintenance: "),
    (r"^Đổi cấu hình( \(.+?\))?: ", r"Config changed\1: "),
    (r" \(kỹ thuật ([^()]*)\)", r" (technician \1)"),
    (r" \(đang bảo trì, không gửi cảnh báo\)", " (under maintenance, no alert sent)"),
    # ----- câu "... sau <thời gian>." gắn vào câu hết sự cố
    (rf" sau {_D}\.", r" after \1."),
    # ----- câu chung "X đã bình thường." (RAID, ...) để sau các mẫu cụ thể
    (r"^(.+?) đã bình thường", r"\1 back to normal"),
]

# Cụm từ (lỗi kết nối, trạng thái ổ/RAID của DSM) thay ở bất kỳ đâu trong câu.
_PHRASES = [
    ("hết thời gian chờ (NAS không trả lời SNMP: sai community, chưa bật SNMP hoặc firewall chặn UDP 161)",
     "timed out (NAS did not answer SNMP: wrong community, SNMP off, or firewall blocking UDP 161)"),
    ("hết thời gian chờ (router không trả lời)", "timed out (router did not answer)"),
    ("hết thời gian chờ (NAS không trả lời SNMP)", "timed out (NAS did not answer SNMP)"),
    ("bị từ chối kết nối (API tắt hoặc sai cổng)", "connection refused (API off or wrong port)"),
    ("không có đường tới router", "no route to router"),
    ("không phân giải được tên miền", "cannot resolve domain name"),
    ("không phân giải được tên NAS", "cannot resolve NAS name"),
    ("NAS từ chối UDP 161 (chưa bật SNMP)", "NAS refused UDP 161 (SNMP not enabled)"),
    ("NAS trả lời nhưng không có số liệu (community chỉ được xem một phần?)",
     "NAS answered but sent no data (community limited to a partial view?)"),
    ("AP trả lời nhưng không có số liệu (community chỉ được xem một phần?)",
     "AP answered but sent no data (community limited to a partial view?)"),
    ("AP không trả lời nhánh system", "AP did not answer the system branch"),
    ("mất kết nối tới router", "lost connection to router"),
    ("đăng nhập thất bại", "login failed"),
    ("gói tin SNMP bị cắt", "SNMP packet truncated"),
    ("gói trả lời quá lớn", "response too big"),
    ("không có OID này", "no such OID"),
    ("giá trị sai", "bad value"),
    ("lỗi chung của NAS", "NAS general error"),
    ("lỗi SNMP", "SNMP error"),
    ("không đọc được số liệu", "cannot read data"),
    ("không phản hồi", "no response"),
    # trạng thái RAID / ổ của DSM (nascollector.py)
    ("Suy giảm (degraded)", "Degraded"), ("Hỏng (crashed)", "Crashed"),
    ("Hỏng phân vùng hệ thống", "System partition failed"), ("Đang data scrubbing", "Data scrubbing"),
    ("Đang kiểm tra parity", "Parity checking"), ("Đang chuyển đổi", "Migrating"), ("Đang mở rộng", "Expanding"),
    ("Đang đồng bộ", "Syncing"), ("Đang triển khai", "Deploying"), ("Đang gỡ triển khai", "Undeploying"),
    ("Mở rộng dở (SHR)", "Expansion unfinished (SHR)"), ("Chuyển SHR sang pool", "Converting SHR to pool"),
    ("Chuyển SHR1 sang SHR2", "Converting SHR1 to SHR2"), ("Đang sửa", "Repairing"), ("Đang xoá", "Deleting"),
    ("Đang tạo", "Creating"), ("Đang ráp", "Assembling"), ("Đang huỷ", "Canceling"), ("Gắn cache", "Cache attached"),
    ("Gỡ cache", "Cache detached"), ("Đã khởi tạo", "Initialized"), ("Chưa khởi tạo", "Not initialized"),
    ("Nghiêm trọng", "Critical"), ("Sắp hỏng", "Failing"), ("Cảnh báo", "Warning"), ("Bình thường", "Normal"),
    ("Không rõ", "Unknown"),
]
_WORD_PHRASES = [(re.compile(r"(?<!\w)" + re.escape(v) + r"(?!\w)"), e) for v, e in _PHRASES]
# "Hỏng", "Tốt" đứng một mình chỉ thay khi là cả cụm trạng thái (sau dấu ": " hoặc ", ").
_STATUS_WORDS = [(re.compile(r"(?<=: )Hỏng(?=[.,)]|$)"), "Failed"), (re.compile(r"(?<=: )Tốt(?=[.,)]|$)"), "Good")]

_COMPILED = [(re.compile(p), r) for p, r in _RULES]
_DUR = [(re.compile(r"(\d+) ngày (\d+) giờ"), r"\1d \2h"), (re.compile(r"(\d+) giờ (\d+) phút"), r"\1h \2m"),
        (re.compile(r"(\d+) phút"), r"\1 min"), (re.compile(r"\b(\d+) bad sector\b(?!s)"), r"\1 bad sectors")]


def to_en(msg):
    """Câu nhật ký tiếng Việt sang tiếng Anh; phần không khớp mẫu thì giữ nguyên."""
    if not msg:
        return msg
    s = msg
    for rx, rep in _COMPILED:
        s = rx.sub(rep, s)
    for rx, rep in _WORD_PHRASES:
        s = rx.sub(rep, s)
    for rx, rep in _STATUS_WORDS:
        s = rx.sub(rep, s)
    for rx, rep in _DUR:
        s = rx.sub(rep, s)
    # DSM đặt tên ổ là "Disk 1": "Ổ Disk 1" dịch thành "Disk 1", không lặp chữ.
    return s.replace(" qua ", " via ").replace("Disk Disk ", "Disk ")


def localize(events, lang):
    """Danh sách sự kiện (dict) theo ngôn ngữ yêu cầu; chỉ 'en' mới dịch."""
    if (lang or "").lower()[:2] != "en":
        return events
    out = []
    for e in events:
        e = dict(e)
        e["message"] = to_en(e.get("message"))
        out.append(e)
    return out
