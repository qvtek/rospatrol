"""Kiểm bộ dịch nhật ký sang tiếng Anh. Chạy: python3 -m unittest discover -s tests"""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from evtrans import localize, to_en  # noqa: E402

VI = re.compile(r"[ăâđêôơưạảãáàầấậẩẫằắặẳẵẹẻẽéèềếệểễịỉĩíìọỏõóòồốộổỗờớợởỡụủũúùừứựửữỵỷỹýỳ]", re.I)

CASES = {
    "Mất kết nối: hết thời gian chờ (router không trả lời)": "Connection lost: timed out (router did not answer)",
    "Mất kết nối: bị từ chối kết nối (API tắt hoặc sai cổng) (chưa từng kết nối được)":
        "Connection lost: connection refused (API off or wrong port) (never connected)",
    "Đã kết nối lại sau 33 phút. Router đã khởi động lại (có thể mất điện).":
        "Reconnected after 33 min. Router has rebooted (possible power loss).",
    "NAS kết nối lại sau 1 giờ 5 phút. NAS đã khởi động lại (có thể mất điện).":
        "NAS reconnected after 1h 5m. NAS has rebooted (possible power loss).",
    "NAS mất kết nối: hết thời gian chờ (NAS không trả lời SNMP)": "NAS connection lost: timed out (NAS did not answer SNMP)",
    "Hết bảo trì nhưng vẫn mất kết nối từ 2 ngày 3 giờ trước: không có đường tới router":
        "Maintenance ended but still offline since 2d 3h ago: no route to router",
    "Hết bảo trì nhưng AP vẫn mất kết nối từ 5 phút trước: không phản hồi":
        "Maintenance ended but AP is still offline since 5 min ago: no response",
    "Router vừa khởi động lại (uptime 3 phút).": "Router just rebooted (uptime 3 min).",
    "AP Kho 2 vừa khởi động lại (uptime 1 giờ 2 phút).": "AP Kho 2 just rebooted (uptime 1h 2m).",
    "RouterOS đổi từ 7.15 sang 7.16.": "RouterOS changed from 7.15 to 7.16.",
    "Hệ điều hành đổi từ DSM 7.1 sang DSM 7.2.": "OS changed from DSM 7.1 to DSM 7.2.",
    "CPU cao: 96%": "High CPU: 96%",
    "CPU đã bình thường: 40%": "CPU back to normal: 40%",
    "Nhiệt độ cao: 71°C (đang bảo trì, không gửi cảnh báo)": "High temperature: 71°C (under maintenance, no alert sent)",
    "Nhiệt độ đã giảm: 55°C": "Temperature down: 55°C",
    "Cổng WAN ether1 không chạy.": "WAN port ether1 is down.",
    "Cổng WAN ether1 chạy lại.": "WAN port ether1 is up again.",
    "Đường WAN VNPT (8.8.8.8 qua pppoe-out1) phản hồi lại sau 12 phút.":
        "WAN link VNPT (8.8.8.8 via pppoe-out1) responding again after 12 min.",
    "Thiết bị NVR (192.168.1.10) không phản hồi: timeout (chưa từng phản hồi)":
        "Device NVR (192.168.1.10) not responding: timeout (never responded)",
    "NAS báo lỗi hệ thống (System status: Failed).": "NAS reports a system error (System status: Failed).",
    "Trạng thái hệ thống NAS đã bình thường sau 10 phút.": "NAS system status back to normal after 10 min.",
    "NAS báo lỗi nguồn.": "NAS reports a power fault.",
    "Nguồn NAS đã bình thường.": "NAS power back to normal.",
    "Quạt NAS báo lỗi.": "NAS fan fault.",
    "Quạt NAS đã bình thường.": "NAS fan back to normal.",
    "Nhiệt độ NAS cao: 60°C": "High NAS temperature: 60°C",
    "Nhiệt độ NAS đã giảm: 50°C": "NAS temperature down: 50°C",
    "Ổ Disk 1 (WD40EFRX) hỏng: Hỏng.": "Disk 1 (WD40EFRX) failed: Failed.",
    "Ổ Disk 2 bị DSM cảnh báo: Cảnh báo, 12 bad sector.": "Disk 2 flagged by DSM: Warning, 12 bad sectors.",
    "Ổ Disk 2 đã bình thường.": "Disk 2 back to normal.",
    "Ổ Disk 2 tăng bad sector: 3 → 8 (DSM đánh giá: Tốt).": "Disk 2 bad sectors increased: 3 → 8 (DSM rating: Good).",
    "Ổ Disk 1 nóng: 55°C": "Disk 1 hot: 55°C",
    "Ổ Disk 1 đã nguội: 45°C": "Disk 1 cooled down: 45°C",
    "Không thấy ổ Disk 3 nữa (bị rút hoặc chết hẳn).": "Disk 3 no longer seen (removed or dead).",
    "Ổ Disk 3 đã có lại sau 1 ngày 2 giờ.": "Disk 3 is back after 1d 2h.",
    "Volume 1: Suy giảm (degraded).": "Volume 1: Degraded.",
    "Volume 1 đã bình thường.": "Volume 1 back to normal.",
    "Volume 1 sắp đầy: 92% (3.6 TB/3.9 TB).": "Volume 1 almost full: 92% (3.6 TB/3.9 TB).",
    "Volume 1 đã bớt đầy: 80%.": "Volume 1 less full: 80%.",
    "Có bản cập nhật DSM mới.": "A new DSM update is available.",
    "Đang hỏi một AP thường, không phải Virtual Controller: không thấy danh sách AP. Hãy đặt VC IP cho cụm và nhập IP đó.":
        "Querying a regular AP, not the Virtual Controller: no AP list. Set a VC IP for the cluster and enter that IP.",
    "AP Sanh trong cụm bị rớt.": "AP Sanh in the cluster dropped.",
    "AP Sanh đã có lại.": "AP Sanh is back.",
    "AP Sanh quá đông: 60 client.": "AP Sanh overcrowded: 60 clients.",
    "AP Sanh đã bớt đông: 40 client.": "AP Sanh less crowded: 40 clients.",
    "AP Sanh sóng 5 GHz nghẽn: kênh 36 bận 85%.": "AP Sanh 5 GHz band congested: channel 36 busy 85%.",
    "AP Sanh sóng 5 GHz hết nghẽn.": "AP Sanh 5 GHz band no longer congested.",
    "Không thấy AP Sanh trong cụm nữa.": "AP Sanh no longer seen in the cluster.",
    "Virtual Controller chuyển từ AP1 sang AP2.": "Virtual Controller moved from AP1 to AP2.",
    "CPU AP cao: 95%.": "High AP CPU: 95%.",
    "CPU AP đã bình thường.": "AP CPU back to normal.",
    "Thêm router Kho (10.0.0.1)": "Added router Kho (10.0.0.1)",
    "Thêm NAS DS920 (10.0.0.5)": "Added NAS DS920 (10.0.0.5)",
    "Thêm router Kho qua WireGuard, IP đường hầm 10.99.0.2": "Added router Kho via WireGuard, tunnel IP 10.99.0.2",
    "Thêm router Kho qua API-SSL (1.2.3.4:8729)": "Added router Kho via API-SSL (1.2.3.4:8729)",
    "Thêm router Kho (router tự gửi số liệu về)": "Added router Kho (router pushes its own data)",
    "Tạo lại khoá và lệnh WireGuard": "Regenerated WireGuard keys and commands",
    "Tạo lại mật khẩu và lệnh API-SSL": "Regenerated API-SSL password and commands",
    "Tạo lại mã và lệnh tự gửi số liệu": "Regenerated push code and commands",
    "Bật bảo trì đến 14:30 23/12, tạm không gửi cảnh báo. (kỹ thuật minh)":
        "Maintenance on until 14:30 23/12, alerts paused. (technician minh)",
    "Tắt bảo trì.": "Maintenance off.",
}


class EvTransTest(unittest.TestCase):
    def test_cases(self):
        for vi, en in CASES.items():
            with self.subTest(vi=vi):
                self.assertEqual(en, to_en(vi))
                self.assertIsNone(VI.search(to_en(vi)))

    def test_netcheck(self):
        self.assertEqual("RosPatrol host back online after 9 phút.".replace("9 phút", "9 min"),
                         to_en("Máy chạy RosPatrol có Internet lại sau 9 phút.").replace("9 phút", "9 min"))
        self.assertEqual("RosPatrol host lost Internet: device-down alerts paused until it is back.",
                         to_en("Máy chạy RosPatrol mất Internet: tạm không báo rớt thiết bị, chờ có mạng lại."))

    def test_config_prefix(self):
        self.assertEqual("Config changed (kythuat, 14:45 23/12): thêm user x", to_en("Đổi cấu hình (kythuat, 14:45 23/12): thêm user x"))
        self.assertEqual("Config changed during maintenance: xoá rule a", to_en("Đổi cấu hình lúc bảo trì: xoá rule a"))

    def test_unknown_kept(self):
        self.assertEqual("Một câu lạ", to_en("Một câu lạ"))

    def test_localize_only_en(self):
        ev = [{"id": 1, "message": "CPU cao: 96%"}]
        self.assertEqual("CPU cao: 96%", localize(ev, "vi")[0]["message"])
        self.assertEqual("CPU cao: 96%", localize(ev, None)[0]["message"])
        self.assertEqual("High CPU: 96%", localize(ev, "en")[0]["message"])
        self.assertEqual("CPU cao: 96%", ev[0]["message"])


if __name__ == "__main__":
    unittest.main()
