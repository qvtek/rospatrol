# Lịch sử phiên bản

## 0.2.6 (27/11/2026)

- **Thêm router ở xa qua API-SSL bằng 1 đoạn lệnh.** Dùng cho router khách có IP công cộng (tĩnh hoặc DDNS). Chỉ dán vào router khách, router nhà không phải làm gì. Đoạn lệnh tạo chứng chỉ tự ký (nếu api-ssl chưa có), bật api-ssl, tạo user chỉ đọc với mật khẩu riêng, cho tên DDNS nhà vào address-list `RosPatrol` (IP nhà đổi vẫn vào được), và chỉ thêm rule mở cổng khi router có rule drop ở chain input, đặt ngay trên rule drop đầu tiên. Chạy được cả RouterOS v6.
- Mục cài đặt mới **Router ở xa qua API-SSL**: điền IP/DDNS nhà một lần.
- Sửa lệnh API-SSL không thêm được rule mở cổng (cổng lấy từ `/ip service` là số, phải đổi sang chuỗi).
- Nhãn WireGuard / API-SSL trên thẻ hiện cả cho router thêm tay (IP nằm trong dải đường hầm, hoặc có tick API-SSL).
- Lệnh API-SSL bỏ giới hạn địa chỉ đăng nhập của user API có sẵn (lỗi "not allowed to login from this address"); firewall đã giới hạn theo DDNS nhà.
- Chặn tạo lệnh (WireGuard lẫn API-SSL) khi `ROUTER_USER` là `admin`, vì đoạn lệnh sẽ đổi mật khẩu và hạ quyền user đó.

## 0.2.5 (27/11/2026)

- **Nhóm khách xếp nối tiếp theo hàng ngang.** Mỗi khách chiếm đúng số cột bằng số router của mình, nên mấy khách chỉ có 1 router nằm chung một hàng, không còn để trống nửa màn hình. Khách nhiều router hơn số cột thì chiếm cả hàng. Thẻ router vẫn thẳng cột giữa các khách.
- Sửa lỗi router RouterOS v6 không hiện băng thông WAN (↓↑ ra "–", biểu đồ trống): v6 ghi `reachable via  ether1` với 2 dấu cách nên app không tách được tên cổng. Cũng sửa cho WAN PPPoE trên v6.
- Lệnh WireGuard cho router ở xa đặt cổng nghe riêng (40000–59999) thay vì để mặc định 13231, để không đụng đường hầm WireGuard có sẵn của khách.

## 0.2.4 (27/11/2026)

- **Thêm router ở xa qua WireGuard bằng 2 đoạn lệnh.** App tự chọn IP đường hầm còn trống, tự tạo cặp khoá WireGuard (X25519 viết bằng Python thuần, đã kiểm tra theo test vector RFC 7748), tạo user API chỉ đọc với mật khẩu riêng cho từng router, rồi ráp sẵn lệnh cho router ở xa và router trung tâm. Lệnh dán lại nhiều lần vẫn được. Mục cài đặt mới: **Đường hầm WireGuard** trong tab Cài đặt.
- Trang router có nút **Lệnh WireGuard** để tạo lại khoá khi cần.
- Hiện tên model dễ đọc (vd `hAP ac^2`) thay cho mã bo mạch (`RBD52G-5HacD2HnD`).
- Nút Copy chạy được cả khi mở app bằng `http://IP` (không https).

## 0.2.3 (27/11/2026)

- **Đổi tên thành RosPatrol** (tên cũ MikMon dễ nhầm với Mikhmon). Bản cài cũ vẫn chạy: biến `MIKMON_*` vẫn được nhận, file `mikmon.db` tự đổi thành `rospatrol.db`. Đăng nhập lại một lần vì cookie đổi tên.
- Giấy phép AGPL-3.0.
- Điện thoại: thanh tab không còn rớt dòng; bảng "Thiết bị & đường WAN" hiện dạng thẻ, khỏi vuốt ngang.
- Image dựng sẵn trên GitHub Container Registry (`ghcr.io/qvtek/rospatrol`) cho amd64, arm64, armv7, build tự động bằng GitHub Actions.

## 0.2.2 (27/11/2026)

- Sửa lỗi thỉnh thoảng báo "không có router này" (và đôi khi lỗi 500) khi mở chi tiết router: các luồng dùng chung kết nối SQLite, kết quả bị đọc sau khi nhả khoá nên luồng khác chen vào. Giờ lấy kết quả ngay trong khoá. Thử 2.880 request song song lúc đang đọc router: không lỗi (bản cũ lỗi 33 lần).
- Trang chi tiết router: lần tự làm mới bị lỗi thì giữ nội dung cũ thay vì xoá trắng.

## 0.2.1 (27/11/2026)

- Sửa lỗi Gotify/Telegram trả 403: app gửi kèm tên `MikMon` thay vì `Python-urllib` (bị Cloudflare/CrowdSec chặn). Lỗi gửi thông báo giờ ghi rõ do Gotify từ chối hay do proxy chặn.
- Router không có Wi-Fi (RB5009, hEX, CCR…) không còn hiện "Wi-Fi 0".
- Báo **Firmware cũ** khi firmware của bo mạch thấp hơn bản RouterOS đang chạy (chạy `/system routerboard upgrade` rồi khởi động lại).
- Thiết bị mất hết gói ở lần đọc đầu hiện "Không phản hồi (lần 1)" thay vì "Mất gói".
- Form thêm thiết bị ghi rõ: thiết bị trong LAN để trống Interface.

## 0.2.0 (27/11/2026)

- **Khách hàng:** gom router theo khách, trang tổng quan chia nhóm theo khách, lọc theo khách. Mỗi khách có thể có nhóm Telegram riêng, cảnh báo router của khách đó gửi thêm vào nhóm ấy.
- **Ping thiết bị và từng đường WAN:** router tự ping camera, đầu ghi, AP… mỗi chu kỳ (3 gói) qua API, không cài script. Đường WAN ping ra Internet theo interface hoặc routing table. Báo khi mất hết gói 2 lần liên tiếp, báo khi phản hồi lại.
- **Đọc Netwatch có sẵn trên router:** mục Netwatch đã cấu hình trên router tự hiện trong trang chi tiết (chỉ xem).
- **Chế độ bảo trì:** tạm tắt cảnh báo cho một router hoặc cả khách trong 30 phút đến sáng hôm sau. Hết giờ mà router vẫn rớt thì nhắn bù.
- **Bản tin sáng:** mỗi ngày (mặc định 08:00) nhắn tổng hợp router đang rớt, thiết bị không phản hồi và sự cố 24 giờ qua. Xem trước / gửi ngay trong tab Cài đặt.
- **Bảo mật:** mật khẩu router mã hoá trong DB (khoá ở `/data/secret.key`), khoá đăng nhập 5 phút sau 5 lần sai, chống CSRF bằng header riêng, thêm các header bảo mật cơ bản.
- DB của 0.1 tự nâng cấp khi khởi động, mật khẩu cũ được mã hoá lại.
- User API trên router cần thêm quyền `test` để ping được: `policy=api,read,test`.

## 0.1.0 (27/11/2026)

- Bản đầu: đọc router qua API 8728, CPU/RAM/nhiệt/WAN/DHCP/Wi-Fi, biểu đồ, cảnh báo Telegram/Gotify khi rớt, khởi động lại, CPU/nhiệt cao, WAN rớt.
