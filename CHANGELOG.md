# Lịch sử phiên bản

## 0.5.0 (24/12/2026)

- **Quét bảo mật router.** Mỗi ngày RosPatrol đọc cấu hình từng router một lần, vẫn bằng user chỉ đọc, không sửa gì, rồi xét theo 23 luật. Lỗi tìm được vào mục Đề xuất của báo cáo tháng, lỗi nặng xếp lên đầu. Dashboard không thêm gì.
  - Nặng: firewall không chặn Internet vào router, DNS trả lời cho cả Internet, Wi-Fi không mật khẩu, SNMP có quyền ghi, bật SOCKS hoặc PPTP.
  - Nên sửa: còn bật telnet, ftp, www; còn user `admin`; dịch vụ quản trị không giới hạn địa chỉ trong khi firewall cũng không chặn; firewall không chặn kết nối lạ từ Internet vào LAN; UPnP, web proxy, SMB, RoMON, bandwidth-test đang bật; L2TP không có IPsec; MAC Telnet, MAC WinBox mở mọi cổng; SNMP còn community `public`; Wi-Fi còn WPA/TKIP hoặc bật WPS; chứng chỉ hết hạn hoặc còn dưới 30 ngày; cổng vừa nằm trong list WAN vừa trong LAN; có IPv6 ra Internet mà không chặn.
  - Nhắc nhẹ, gom một dòng: không bỏ gói `invalid`, neighbor discovery chạy trên mọi cổng.
  - Rule chặn theo đúng cổng WAN (`drop in-interface=pppoe-out1`) được tính là đã chặn. Router 2 WAN mà chỉ chặn một đường thì báo đúng đường còn hở, vd. "chưa chặn truy cập từ Internet vào chính router trên đường pppoe-out2".
  - TCP và UDP xét riêng. Nhiều router chỉ có `drop protocol=tcp` từ WAN: Winbox, SSH đã kín nhưng UDP vẫn hở, DNS bị mượn được. Báo cáo ghi đúng chỗ hở đó. Rule drop kèm điều kiện như `connection-limit`, `tcp-flags` không tính là chặn hết.
  - Router đang được RosPatrol đọc qua cổng `api` thường thì không đề xuất tắt `api`.
  - Chạy cả RouterOS v6 và v7. Mục nào router không có (gỡ gói Wi-Fi, không có IPv6…) thì bỏ qua luật đó, không báo sai. Không đọc mật khẩu, khoá hay mật khẩu Wi-Fi.
  - Lỗi lúc quét chỉ ghi log `[secscan]`, không ảnh hưởng cảnh báo. Router đang được đọc số liệu thì để lượt sau, nên mỗi router vẫn chỉ có một lần đọc chạy cùng lúc.
  - Ý luật lấy từ [MikroDash](https://github.com/SecOps-7/MikroDash) (MIT), viết lại bằng Python và sửa chỗ hay báo oan.
- **Mạng chỗ đặt RosPatrol mất thì không báo rớt cả loạt khách.** Trước đây nhà đặt RosPatrol mất Internet vài phút là mọi router, AP ở xa cùng báo rớt rồi lại báo có lại, Nhật ký và báo cáo tháng tính luôn cho khách (sáng 05/12, 7 router ở 7 chỗ khác nhau cùng "rớt" trong 16 giây). Giờ lần đọc nào lỗi thì RosPatrol thử mở kết nối tới 1.1.1.1, 8.8.8.8, 9.9.9.9 (cổng 443). Không tới được cái nào thì coi là mạng phía mình mất: bỏ qua lần đọc đó, không báo rớt, không ghi là mất kết nối. Chỉ gửi 1 tin "RosPatrol mất Internet", có mạng lại thì 1 tin "có Internet lại sau 9 phút", rồi đọc tiếp như thường. Thiết bị trong LAN mà rớt đúng lúc đó thì có mạng lại mới báo. Máy cố tình không cho ra Internet thì tính năng này tự không bật. Đổi địa chỉ thử bằng `NETCHECK_HOSTS`, tắt bằng `NETCHECK_HOSTS=off`.
- **Báo cáo tháng sửa lại sau khi rà trên số liệu thật tháng 12:**
  - Số % tròn chục bị mất số 0: 90% hiện thành 9%, 100% thành 1%, 0% chỉ còn "%". Kênh Wi-Fi nghẽn nhất ghi 9% thay vì 90%, đề xuất ghi "7% máy bắt sóng 2.4G" thay vì 70%.
  - Online từng AP trong cụm Aruba: AP rớt thì biến mất khỏi bảng của cụm nên lúc rớt không được đếm. Một AP tắt mỗi đêm từ 19 giờ tới 8 giờ sáng vẫn ghi online 97,7%, giờ ra đúng khoảng 36%. AP online dưới 80% thì Đề xuất hỏi khách có hẹn giờ tắt AP không trước khi đi kiểm tra.
  - So với tháng trước (dung lượng, client, từng cổng) chỉ hiện khi tháng trước có từ 20 ngày số liệu, tính theo trung bình mỗi ngày. Tháng đầu cài thì không so, khỏi ra "▲ 2140%". Chênh lệch làm tròn ra 0 thì ghi "= tháng trước" thay vì "▼ 0%".
  - Nửa số thiết bị trở lên (của mọi khách) cùng rớt trong 3 phút thì gắn nhãn "phía giám sát" ở mục Sự cố, Đề xuất không tính cho khách. Dùng cho các lần mất mạng trước bản này.
  - Bảng SSID: cột "2.4G TB / 5G TB" chia đúng cho số lần đọc, trước ra cao hơn cả số trung bình chung.
  - Đề xuất: lần rớt lâu nhất khớp với bảng Độ ổn định; "rớt link" chỉ xét cổng vật lý (trước có đề xuất bấm lại đầu dây cho `pppoe-out1`).
  - Mục Sự cố gom các dòng "kênh nghẽn" mỗi AP một dòng (vd. "AP 325 · 192.168.1.20 sóng 5G nghẽn 15 lần (01/12–22/12), kênh 140, lúc báo cao nhất 89%"). Trước đây một khách đông máy có thể lấp hết 60 dòng, sự cố thật bị đẩy xuống "… và 12 sự việc khác".
  - Sự cố cũ ghi AP bằng MAC đổi sang model · IP. Cột Ghi chú của bảng cổng không hiện chữ "ether" khi cổng chưa có ghi chú.
- **Báo khi cấu hình router bị đổi.** RosPatrol chụp lại cấu hình từng router rồi so với lần trước, có khác thì nhắn về kênh của quản trị (không gửi nhóm khách) và ghi Nhật ký:

  ```
  🔧 Router kho đổi cấu hình (kythuat, 14:32 23/12)
  • thêm user hacker (nhóm full)
  • scheduler ddns: đổi nội dung
  • thêm rule firewall input drop in-interface=pppoe-out1 "chan WAN"
  • bật SOCKS
  ```

  - 15 phút một lần so user, nhóm quyền, scheduler, script, rule firewall/NAT/raw, dịch vụ quản trị, tài khoản VPN/PPP, máy chủ VPN, WireGuard và peer, SOCKS, web proxy, UPnP, SNMP. Mỗi ngày so thêm IP, route, DNS, mạng DHCP, address-list, interface, tên router, phiên bản gói.
  - Tên người đổi và giờ đổi lấy từ log của router. Log nằm trong RAM, router reboot là mất, lúc đó tin chỉ ghi danh sách thay đổi. So 15 phút một lần vì có router bật log nhiều, log chỉ giữ được khoảng nửa tiếng.
  - Không báo khi chỉ đổi thứ tự rule, bộ đếm byte, hay các mục dynamic (DHCP lease, IP PPPoE, address-list do rule tự thêm). Không đọc mật khẩu, khoá, secret; nội dung script và scheduler chỉ lưu mã băm nên tin chỉ ghi "đổi nội dung".
  - Router đang bảo trì thì chỉ ghi Nhật ký, hết bảo trì gửi một tin tóm tắt "đổi cấu hình trong lúc bảo trì", để biết kỹ thuật viên đã sửa gì.
  - Lần chụp đầu tiên sau khi lên bản chỉ lưu, không báo.
- **Nhắc nâng RouterOS trong cùng dòng.** Tab **Cài đặt** → **Nhắc nâng RouterOS**, nhập bản tối thiểu cho dòng 6 và dòng 7 (vd. `6.49.18`, `7.16`). Router chạy thấp hơn mốc của dòng mình thì có một dòng trong Đề xuất ("Router moc-q9 đang chạy RouterOS 7.13.5, thấp hơn bản 7.16 bên em đang dùng cho các router dòng 7.x…") và một mục trong bản tin sáng. Không bao giờ nhắc nâng từ 6 lên 7, vì đổi dòng phải xem cấu hình từng router. Ô nào để trống thì không nhắc dòng đó. Tài khoản kỹ thuật không sửa được mốc.

## 0.4.20 (23/12/2026)

- **Nhật ký sự kiện bằng tiếng Anh cho app TKP Tools.** Các API trả nhật ký (`/api/events`, chi tiết router/NAS/AP) nhận thêm `?lang=en`: câu nhật ký được dịch sang tiếng Anh lúc trả về, kể cả sự kiện cũ đã lưu. Không có `lang` thì vẫn tiếng Việt như cũ; web và Telegram không đổi. Bộ dịch nằm ở `app/evtrans.py`, có ca kiểm cho từng mẫu câu trong `tests/test_evtrans.py` (`python3 -m unittest discover -s tests`). Thêm câu sự kiện mới thì thêm mẫu dịch ở đó.

## 0.4.19 (21/12/2026)

- **Tài khoản kỹ thuật.** Thêm loại tài khoản thứ ba cho kỹ thuật viên đi công trình, nằm giữa admin và tài khoản xem của khách. Tạo ở tab **Cài đặt** → **Tài khoản kỹ thuật** (tên đăng nhập, tên, số điện thoại, mật khẩu để trống thì tự tạo), có nút đặt lại mật khẩu, khoá, xoá. Kỹ thuật viên đăng nhập như khách, thấy được:
  - Tổng quan, sự cố, chi tiết router/NAS/AP, biểu đồ của **mọi khách**, báo cáo tháng.
  - Bật/tắt bảo trì cho khách, router, NAS; bấm đọc lại thiết bị. Nhật ký ghi rõ "(kỹ thuật Thanh)" để biết ai bật.
  - Ghi **Công việc đã thực hiện**; mỗi dòng lưu tên người ghi, kỹ thuật viên chỉ sửa, xoá được dòng mình ghi.
  - Không thêm, sửa, xoá được router, khách, tài khoản xem, WireGuard, cấu hình thông báo hay thông tin công ty. Không thấy nhóm Telegram của khách.
- Đăng nhập trả thêm `role` (`admin`, `viewer`, `tech`) để app TKP Tools biết đang dùng loại tài khoản nào.
- Tên đăng nhập không được trùng giữa tài khoản xem và tài khoản kỹ thuật.

## 0.4.18 (18/12/2026)

Dọn lại trước khi chia sẻ repo cho người khác dùng.

- **Bắt buộc đặt mật khẩu.** Trước đây để trống `ROSPATROL_PASSWORD` thì không hỏi đăng nhập, ai mở trang cũng là admin: thấy hết router khách, sinh được lệnh dán vào router. Ai lỡ mở cổng ra Internet là lộ. Giờ không có mật khẩu thì RosPatrol không chạy, log ghi rõ lý do; `compose.yaml` mẫu cũng báo lỗi ngay khi `.env` thiếu mật khẩu. Chế độ demo vẫn chạy không cần mật khẩu. Bản cài đang chạy mà chưa đặt mật khẩu thì phải đặt trước khi lên bản này.
- **Khoá đăng nhập sai không còn lách được bằng header.** Sai 5 lần thì khoá 5 phút theo IP, nhưng IP lấy từ `X-Real-IP` mà header này ai cũng tự gửi được: mở thẳng cổng ra Internet thì kẻ dò mật khẩu đổi header mỗi lần là không bao giờ bị khoá. Giờ chỉ tin `X-Real-IP` / `X-Forwarded-For` khi kết nối tới từ mạng riêng (Traefik, Nginx trong LAN hay mạng Docker), còn lại dùng IP kết nối thật. Chạy sau proxy như cũ thì không phải cấu hình gì thêm.
- Ô gợi ý khi thêm router API-SSL và IP nội bộ của AP đổi sang địa chỉ ví dụ (`203.0.113.10`, `192.168.1.20`).
- README: cách router tự gửi số liệu về ghi rõ là đang thử nghiệm, nên ưu tiên API-SSL hoặc WireGuard; bảng biến môi trường và phần bảo mật ghi mật khẩu là bắt buộc; ảnh chụp đổi sang giao diện mới (logo, nút xanh).

## 0.4.17 (18/12/2026)

- `/healthz` giờ báo lỗi cả khi web vẫn mở được nhưng RosPatrol đã ngừng đọc thiết bị. Trước đây nó luôn trả "ok" miễn web còn chạy, nên vòng đọc chết hay treo thì Uptime Kuma vẫn xanh mà không còn cảnh báo nào được gửi. Giờ quá 3 chu kỳ đọc (ít nhất 90 giây) mà vòng đọc không chạy xong, hoặc không thiết bị nào đọc xong, thì trả `503` kèm lý do (vd. "không thiết bị nào đọc xong đã 140 giây"). Lúc bình thường có thêm `loop_s` và `poll_s`: số giây từ lần chạy xong gần nhất. Docker cũng theo đó đánh dấu container `unhealthy`.
- Sửa: lỗi trong vòng chia việc đọc (DB bận, ổ đầy…) làm luồng đọc chết hẳn mà không ghi gì vào log. Giờ ghi `[poller] …` rồi chạy tiếp vòng sau.
- README: thêm cách cho Uptime Kuma theo dõi `/healthz`.

## 0.4.16 (12/12/2026)

- Sửa lỗi mất tin không ai hay: trước đây gửi Telegram/Gotify lỗi thì bỏ luôn, không ghi log. Giờ mỗi lần lỗi ghi `[notify] gotify lỗi: …` vào log container, và kênh nào lỗi thì thử lại kênh đó sau 1, 5, 15 phút.
- Bản tin sáng và tin nhắc báo cáo tháng chỉ đánh dấu đã gửi khi gửi được ít nhất một kênh; lỗi hết thì 5 phút sau thử lại (bản tin sáng trong vòng 2 giờ sau giờ hẹn). 12/12 bản tin sáng bị mất vì gửi lỗi lúc 8:00 mà vẫn đánh dấu đã gửi.
- Khuyên đặt `GOTIFY_URL` gọi thẳng container Gotify trong cùng mạng Docker (vd. `http://gotify:80`) thay cho tên miền công cộng, để mạng ngoài chập hay đổi IP không làm mất tin.

## 0.4.15 (12/12/2026)

- Nút chính (Đăng nhập, Lưu…), viền ô đang gõ và ô tick đổi từ đỏ sang xanh lá đậm `#13875c` cho khớp logo mới. Chữ trắng trên nút vẫn đủ tương phản (4,5:1). Màu đỏ giờ chỉ còn dùng để báo lỗi, rớt mạng.

## 0.4.14 (11/12/2026)

- Logo mới "Quỹ đạo tuần tra": 3 trạm gác chạy vòng quanh thiết bị ở giữa, trạm xanh là chỗ đang kiểm tra. Thay chữ R nền đỏ ở đầu trang, trang đăng nhập, favicon (tự đổi màu theo chế độ sáng/tối, có thêm `favicon.ico`), icon cài app trên điện thoại (thường, maskable, apple-touch) và đầu README. File logo nằm ở `app/static/icons/logo.svg` (nền sáng) và `logo-dark.svg` (nền tối).

## 0.4.13 (11/12/2026)

- Báo cáo tháng so với tháng trước, thêm cho NAS và từng cổng:
  - Bảng cổng router và cổng AP (hãng khác) có cột **So với tháng trước**: dữ liệu qua cổng tăng/giảm bao nhiêu % ("▲ 26%", "▼ 7,8%", "như cũ" khi lệch dưới 5%, "mới dùng" khi tháng trước cổng gần như không chạy). Tính theo trung bình mỗi ngày nên tháng đang chạy dở vẫn so được. Tháng trước chưa có số liệu từng cổng thì không hiện cột này.
  - NAS: dòng so sánh online và dữ liệu qua mạng mỗi ngày với tháng trước; bảng Dung lượng thêm cột **Tháng trước tăng** cạnh "Tăng trong tháng" (vd. "+120 GB" so với "+80 GB").

## 0.4.12 (03/12/2026)

- Tin nhắc báo cáo tháng: ngày 1 hằng tháng, sau bản tin sáng, gửi qua Telegram/Gotify của admin (không gửi nhóm khách) link báo cáo tháng trước của từng khách có thiết bị. RosPatrol tắt sáng ngày 1 thì gửi bù tới ngày 3, mỗi tháng 1 lần. Link lấy theo địa chỉ admin hay mở RosPatrol (ưu tiên tên miền), hoặc đặt `ROSPATROL_PUBLIC_URL`. Tab Cài đặt có nút **Gửi thử tin báo cáo tháng**.
- Tài khoản chỉ xem: có nút **Báo cáo tháng** (tháng trước) dưới khung liên hệ; khách chỉ xem và in, không sửa Đề xuất.

## 0.4.11 (03/12/2026)

- Báo cáo tháng, độ nghẽn kênh Wi-Fi: đếm thêm thời gian kênh bận trên 50% (`busy_s` trong `radio:`, có từ 03/12). Trước đây lấy trung bình cả ngày, tính luôn ban đêm nên kênh nào cũng chỉ 7–18% dù giờ làm lên 80%, luật đề xuất không bao giờ báo. Bảng "Radio nghẽn nhất" đổi cột "Nghẽn TB" thành "Nghẽn trên 50%" (vd. "2 giờ 10 phút/ngày"), xếp theo cột này. Đề xuất đổi kênh khi kênh nghẽn trung bình từ 1 giờ mỗi ngày.
- Báo cáo tháng: bỏ radio cả kỳ không có máy nào và không bận (vd. radio 2.4G không phát SSID).

## 0.4.10 (01/12/2026)

- Widget cho Homepage (gethomepage): `GET /api/widget` trả về số thiết bị Đang chạy / Mất kết nối / Cảnh báo (giống ô tóm tắt trên Tổng quan). Bật bằng biến `ROSPATROL_WIDGET_TOKEN`, gửi khoá qua header `Authorization: Bearer …`. Chỉ có con số, không lộ tên hay IP. Cách cấu hình `customapi` xem README.
- Gom tin khi cả chỗ rớt cùng lúc: trong 60 giây (`ALERT_GROUP_S`), các tin mất kết nối của cùng một khách (router, NAS, AP, AP trong cụm, thiết bị ping) gộp thành 1 tin "N thiết bị mất kết nối cùng lúc"; tin có lại và khởi động lại cũng gộp. Chỉ 1 tin thì gửi như cũ. CPU, nhiệt, ổ, nghẽn… vẫn gửi riêng ngay.
- Ghi công việc đã làm ở từng khách: nút **Công việc** ở thẻ khách (tab Khách hàng), mỗi dòng có ngày + nội dung, sửa/xoá được. Báo cáo tháng có thêm mục **Công việc đã thực hiện** (chỉ hiện khi tháng đó có ghi).
- Báo cáo tháng: phần Đề xuất chỉ có 1 ý thì viết thành đoạn, không đánh số.
- % online: đúng 100 mới ghi "100%", còn lại cắt 1 số lẻ, không làm tròn lên, dấu phẩy ("99,8%", "98%"). Áp dụng cho thẻ, bảng chi tiết, biểu đồ, báo cáo.
- Bảng chi tiết: dòng dưới tên tách 2 dòng. Dòng 2 là "Kết nối: host:cổng (API / API-SSL / API qua WireGuard / SNMP)" kèm Identity (router), Tên máy (NAS) hoặc Cụm (Aruba). Tài khoản chỉ xem vẫn không thấy dòng này.

## 0.4.9 (01/12/2026)

- Bảng AP trong chi tiết cụm: AP chưa đặt tên không còn lặp dòng "model · IP" 2 lần, dòng dưới hiện MAC (để tra trên Aruba khi cần).

## 0.4.8 (01/12/2026)

- AP chưa đặt tên (Aruba để tên bằng MAC) giờ hiện model + IP, vd. "325 · 172.16.1.136", ở cảnh báo Telegram/Gotify, Nhật ký, bảng AP và cột AP của danh sách client. Dòng Nhật ký cũ vẫn giữ MAC.

## 0.4.7 (01/12/2026)

- Xét cảnh báo trước, lưu số liệu cho báo cáo tháng sau; phần lưu số liệu có lỗi gì cũng chỉ ghi log (`[parts] …`), không chặn cảnh báo nữa.

## 0.4.6 (01/12/2026)

- Sửa: AP trong cụm (và router, NAS, thiết bị ping) đang rớt mà RosPatrol khởi động lại (cập nhật bản mới, restart container) thì lúc có lại không báo "đã có lại", Nhật ký cũng không ghi. Trạng thái cảnh báo giờ lưu xuống DB (meta `alert_state`) mỗi vòng đọc và lúc tắt, khởi động lại thì nạp lên.
- Thông báo "có lại" của AP trong cụm, ổ NAS, RAID… ghi thêm đã rớt bao lâu (vd. "AP AP2 đã có lại sau 12 phút").
- Điện thoại: bấm vào thẻ thiết bị không còn loé màu xanh cả vùng danh sách (tắt tap highlight của Chrome Android, thay bằng đổi nền nhẹ của chính thẻ); bảng chi tiết hiện ngay tên thiết bị trong lúc tải.

## 0.4.5 (30/11/2026)

- **Báo cáo tháng tự soạn phần Đề xuất** từ số liệu (`app/suggest.py`, chạy theo luật, không dùng AI, không gửi dữ liệu ra ngoài). Giọng viết ngắn, có số liệu, tên thiết bị, ngày giờ; xưng "bên em", gọi khách "anh". Mỗi dòng có nút Giữ / Sửa / Xoá (Xoá thì không in, có Lấy lại), thêm ý riêng, Soạn lại từ số liệu. Lưu theo khách + tháng (`report_sugg:<khách>:<tháng>`, `POST /api/report/sugg`). Dòng chưa duyệt tô vàng trên màn hình; khi in chỉ còn danh sách đánh số. Xoá hết thì mục Đề xuất không in.
  - Các trường hợp: router rớt nhiều/lâu (thiết bị khác rớt cùng lúc thì nghi cúp điện, đề xuất UPS), đường WAN mất nhiều, thiết bị ping không phản hồi, CPU trung bình ≥ 50%, router ≥ 70°C, có firmware mới, IP đổi nhiều mà chưa có DDNS, cổng rớt link ≥ 10 lần; kênh Wi-Fi nghẽn TB ≥ 50%, AP có lúc ≥ 40 máy, AP mất kết nối / tự khởi động lại, ≥ 50% máy bắt 2.4G; ổ tăng bad sector / bị cảnh báo / ≥ 55°C, volume ≥ 85% hoặc sắp đầy trong 90 ngày, RAID suy giảm, lỗi nguồn/quạt, có bản DSM mới.
- Sửa: bấm "Xem thiết bị" ở tab Khách hàng rồi quay lại tab Tổng quan vẫn chỉ hiện thiết bị của khách đó. Giờ lọc theo khách kiểu này là lọc tạm, quay lại Tổng quan (hoặc nút Back) là hiện lại tất cả. Lọc chọn tay ở ô "Tất cả khách" thì vẫn giữ.

## 0.4.4 (30/11/2026)

- Sửa tiếp "mức cao nhất" cho từng AP, radio, SSID, ổ cứng: trước chỉ lấy thời điểm chính xác (có từ 0.4.2), giờ lấy cả số cao nhất trong ngày của chính phần đó (có từ 0.4.0).

## 0.4.3 (30/11/2026)

- Sửa báo cáo tháng: "mức cao nhất" chỉ lấy theo thời điểm chính xác (có từ 0.4.2) nên bỏ sót các ngày/giờ trước đó (vd. client Wi-Fi cùng lúc ra 165 thay vì 200). Giờ gom cả 3 nguồn (thời điểm chính xác, theo giờ, theo ngày), lấy số lớn nhất, rồi ghi lúc nào theo nguồn chính xác nhất có được.

## 0.4.2 (30/11/2026)

- **Báo cáo tháng cho từng khách** (`app/report.py`, trang `/report?customer=<id>&month=YYYY-MM`). Nút **Báo cáo tháng** ở thẻ khách (tab Khách hàng) mở trang khổ A4; bấm **In / Lưu PDF** trong Chrome để ra PDF gửi khách. Nội dung:
  - Đầu trang: logo và thông tin công ty, tên khách, địa chỉ, kỳ báo cáo, một câu tóm tắt và 4 ô số chính.
  - Độ ổn định từng thiết bị, đường WAN và thiết bị router ping; **mức cao nhất trong tháng** (CPU, RAM, nhiệt độ, tốc độ, DHCP, client Wi-Fi, AP đông nhất, kênh nghẽn nhất, nhiệt ổ) kèm thiết bị nào, lúc nào; bảng sự cố có thời gian mất, lần rớt trong giờ bảo trì ghi riêng.
  - Từng router: dung lượng theo ngày, tốc độ theo giờ, giờ cao điểm, tài nguyên (trung bình / cao nhất / lúc nào), IP công cộng và số lần đổi, RouterOS, firmware, các cổng vật lý có cắm thiết bị.
  - Wi-Fi: client theo ngày và theo giờ, giờ đông, số máy khác nhau mỗi ngày, từng AP, radio nghẽn nhất, từng SSID, chia theo băng tần. AP không đọc được client (Ruijie) thì hiện băng thông và từng cổng/radio.
  - NAS: dung lượng và dự báo đầy, từng ổ (nhiệt, bad sector đầu/cuối tháng, sức khoẻ), RAID, nguồn, quạt.
  - Trang cuối: mục **Đề xuất** gõ thẳng trên trang (tự lưu theo khách + tháng) và thông tin liên hệ công ty.
  - So với tháng trước (mũi tên tăng/giảm) cho % online, dung lượng, số client.
  - Tài khoản chỉ xem của khách mở được báo cáo của chính khách đó (không sửa được phần Đề xuất).
- Tab Cài đặt: khung **Công ty trên báo cáo tháng** (tên đầy đủ, MST, địa chỉ, điện thoại, email, website, logo). Logo tự thu nhỏ trước khi lưu. API `GET/PUT /api/company`.
- `daily_parts` lưu thêm **thời điểm của mức cao nhất trong ngày** (`pk`) cho router (CPU, RAM, nhiệt, DHCP, client Wi-Fi, tốc độ), NAS/AP, từng ổ, từng AP, từng radio, từng SSID; `_hours` của router thêm RAM và nhiệt độ. Ngày chưa có `pk` thì báo cáo lấy theo giờ hoặc theo ngày.

## 0.4.1 (30/11/2026)

- Số liệu theo ngày của từng AP (`daily_parts`) khoá theo MAC thay vì tên AP, để đặt lại tên AP giữa tháng không bị tách thành 2 AP trong báo cáo. Tên AP (nếu đã đặt) lưu ở trường `name`. AP chưa đặt tên thì tên vốn là MAC nên số đã lưu từ 0.4.0 vẫn nối tiếp được.

## 0.4.0 (30/11/2026)

Bắt đầu v0.4 (báo cáo tháng). Bước 1: lưu ngầm thêm số liệu theo ngày mà bảng `daily` chưa có. Giao diện không đổi.

- **Bảng `daily_parts`** (`app/parts.py`): mỗi thiết bị, mỗi ngày, mỗi phần một dòng JSON. Cộng dồn ngay lúc đọc, khoảng 1 phút ghi xuống DB một lần; khởi động lại thì nạp số của hôm nay lên cộng tiếp; `docker stop` thì ghi nốt rồi mới thoát.
  - Router: phiên bản RouterOS và firmware đầu/cuối ngày, có bản firmware mới không, các IP công cộng trong ngày và số lần đổi IP, số lần khởi động lại; từng cổng (tỉ lệ thời gian lên, dung lượng tải lên/xuống, tốc độ TB/cao nhất, số lần rớt link).
  - NAS: từng ổ (nhiệt TB/cao nhất, bad sector đầu/cuối ngày, trạng thái, sức khoẻ), từng RAID, từng volume (dung lượng đầu/cuối ngày), lỗi hệ thống/nguồn/quạt, bản DSM, có bản cập nhật không; từng cổng.
  - AP Wi-Fi: từng AP (online, client, CPU, RAM, dung lượng, khởi động lại), từng radio (kênh đã dùng, độ nghẽn, noise, client, công suất), từng SSID (client, chia theo băng tần), client theo băng tần, số máy khác nhau trong ngày (chỉ giữ mã băm của MAC); AP hãng khác lưu từng cổng.
  - Theo từng giờ trong ngày (`_hours`): băng thông, CPU, DHCP, client Wi-Fi, độ nghẽn — để tìm giờ cao điểm.
- API xem thô (chỉ admin): `GET /api/daily_parts?kind=router|nas&id=&from=YYYY-MM-DD&to=YYYY-MM-DD&part=if:`.
- Giữ cùng hạn với bảng `daily` (`DAILY_RETENTION_DAYS`). Xoá thiết bị thì xoá luôn dòng của nó.

## 0.3.16 (30/11/2026)

- **Form AP tự sinh lệnh mở cổng SNMP trên router khách** (mục "AP ở nhà khách?"): chọn router của khách, nhập IP nội bộ của AP/VC IP → app điền Địa chỉ (DDNS hoặc IP đường hầm của router) và cổng ngoài còn trống (16161, 16162…), rồi sinh đoạn lệnh dstnat + masquerade + forward accept. Router API-SSL giới hạn theo address-list `RosPatrol`; router WireGuard khớp theo IP đường hầm. Dán lại nhiều lần không bị trùng rule (xoá rule cùng tên trước). Chạy được trên RouterOS v6 và v7.

## 0.3.15 (30/11/2026)

- **Bộ đọc riêng cho AP Ruijie RGOS** (thử với AP810-L, AP_RGOS 11.9(6)W5B9P2): CPU (trung bình 1 phút), RAM, model, firmware, số serial qua nhánh 1.3.6.1.4.1.4881.1.1.10.2; băng thông Wi-Fi cộng từ 2 radio (Dot11radio 1/0 = 2.4G, 2/0 = 5G) thay vì cổng LAN. Bảng cổng chỉ còn cổng LAN và 2 radio.
  - Firmware này không đưa số client, SSID, kênh qua SNMP (không có trong nhánh 4881, cũng không có IEEE802dot11-MIB), nên thẻ không hiện ô số client, khung chi tiết ghi rõ lý do.
- Thẻ AP nào không đọc được số client thì bỏ hẳn ô "– client".

## 0.3.14 (30/11/2026)

- Lưu thêm số máy nhận IP (DHCP) và số client Wi-Fi của router vào mỗi lần đọc (cột `dhcp`, `wifi` trong bảng `samples`), và tổng hợp theo ngày (`dhcp_avg/max`, `wifi_avg/max` trong `daily.extra`). Chỉ để làm báo cáo tháng, giao diện không đổi.

## 0.3.13 (30/11/2026)

- **Tổng hợp số liệu theo ngày** (`app/rollup.py`, bảng `daily`), chuẩn bị cho báo cáo tháng ở v0.4. Mỗi router, NAS, AP, thiết bị/WAN được ping mỗi ngày một dòng (theo giờ `TZ`): số mẫu, % online, số lần rớt, tổng thời gian mất, lần mất lâu nhất, CPU/RAM/nhiệt độ trung bình và cao nhất, băng thông trung bình và cao nhất, tổng dung lượng tải lên/xuống; thêm độ trễ (router), volume, nhiệt ổ, client, độ nghẽn, noise, số AP chạy (NAS/AP), RTT và mất gói (thiết bị ping).
  - Lần đầu chạy tự dồn từ lịch sử chi tiết còn giữ (mặc định 14 ngày). Sau đó mỗi giờ tính lại hôm nay, sang ngày mới chốt ngày cũ.
  - Giữ `DAILY_RETENTION_DAYS` ngày (mặc định 1100, khoảng 3 năm). Xoá thiết bị thì xoá luôn số liệu ngày của nó.
  - API `GET /api/daily?kind=router|nas|target&id=&from=YYYY-MM-DD&to=YYYY-MM-DD` (quản trị).

## 0.3.12 (30/11/2026)

- Tổng quan: khung khách nhỏ phía sau được kéo lên lấp chỗ trống cuối hàng (`grid-auto-flow: dense`), không còn lỗ hổng khi khách có số thiết bị khác nhau. Khung trên cùng một hàng cao bằng nhau, thẻ bên trong giãn theo.
- Phiên bản Aruba chỉ lấy số bản: "8.10.0.24-8.10.0.24_97188 LSR" → "8.10.0.24".

## 0.3.11 (30/11/2026)

- Thẻ router có nhãn **Router** đứng đầu, giống nhãn NAS và AP.

## 0.3.10 (30/11/2026)

- Thẻ AP chỉ hiện số client, bỏ danh sách tên Wi-Fi (xem theo SSID trong chi tiết).
- Phiên bản Aruba không lặp nữa: "6.5.4.24-6.5.4.24_84938" → "6.5.4.24".

## 0.3.9 (30/11/2026)

- **Sửa đọc Aruba Instant 6.5** (thử với dữ liệu SNMP thật của AP-325 chạy 6.5.4.24):
  - Số client (tổng, theo SSID, theo radio, theo AP) đếm từ bảng client. Bản 6.5 không có cột số client của radio và SSID nên trước đây hiện 0 hết.
  - Trạng thái SSID: `aiSSIDStatus` 0 là bật, 1 là tắt (trước hiểu ngược, nên chấm xám hết).
  - Kênh bản 6.5 trả dạng số: 8 bit thấp là kênh, phần trên là cờ ghép kênh (405 = 256 + 149 → `149+`, đúng như giao diện Aruba).
- Khung "Client đang kết nối" có số client ngay trên tiêu đề.

## 0.3.8 (30/11/2026)

- Nút **⤢** ở đầu bảng chi tiết router/NAS/AP: xem toàn màn hình, chữ to hơn chút (10%); bấm **⤡** để thu lại. Trình duyệt nhớ lựa chọn. Màn hình hẹp (điện thoại) vốn đã toàn màn hình nên không có nút này.
- AP chưa đặt Virtual Controller IP (Aruba trả 0.0.0.0) thì ô VC IP ghi "chưa đặt".

## 0.3.7 (30/11/2026)

- **Bố cục Tổng quan theo khung từng khách.** Mỗi khách là một khung riêng có viền, nền xám nhạt; viền trên xanh/vàng/đỏ theo tình trạng chung. Tiêu đề khung có tên khách, nhãn Ổn / x cảnh báo / x mất kết nối, địa chỉ (lấy từ ô Địa điểm của các thiết bị), người liên hệ, số router/NAS/AP.
- Mọi thiết bị của khách cùng một địa chỉ thì thẻ không ghi lại địa chỉ, chỉ còn model.
- Trong khung, thẻ xếp cố định: router → NAS → AP, cùng loại theo tên; không nhảy chỗ khi trạng thái đổi.
- Khách ít thiết bị vẫn nằm cạnh nhau trên một hàng; điện thoại xếp dọc.

## 0.3.6 (30/11/2026)

- **Theo dõi AP Wi-Fi qua SNMP.** **+ Thêm thiết bị → AP Wi-Fi**. Thẻ AP nằm chung nhóm khách với router và NAS, có biểu đồ, cảnh báo, bảo trì, bản tin sáng như các thiết bị khác.
  - **Aruba Instant** (AI-AP-MIB): nhập VC IP là có cả cụm. Thẻ hiện số client, client theo SSID, CPU/RAM, độ nghẽn kênh, băng thông. Chi tiết có bảng AP trong cụm (client, kênh, công suất, độ bận, noise từng radio 2.4G/5G/6G, băng thông, CPU, uptime), bảng SSID, bảng client đang kết nối (tên, IP, AP, SSID, băng tần, SNR, tốc độ, thời gian nối) có ô tìm. Biểu đồ: số client, băng thông, độ nghẽn kênh, CPU/RAM.
  - **Hãng khác** (Ruijie, Aerohive, UniFi, TP-Link…): MIB chuẩn, có uptime, CPU/RAM nếu AP trả, băng thông cổng uplink. Nút **Xuất dữ liệu SNMP** tải về file system + IF-MIB + nhánh riêng của hãng để viết thêm bộ đọc.
  - Cảnh báo: AP mất kết nối/có lại/khởi động lại; AP trong cụm rớt, mất khỏi cụm, khởi động lại; AP quá đông (`AP_CLIENT_ALERT`, mặc định 60 client); radio nghẽn (`AP_UTIL_ALERT`, mặc định 80%); CPU AP cao; đang hỏi AP thường thay vì VC. Đông, nghẽn, CPU phải kéo dài 3 lần đọc. Virtual Controller đổi con thì ghi nhật ký, không báo.
  - Chưa chạy với AP thật, mới thử với agent SNMP giả lập kiểu Aruba Instant và Ruijie.

## 0.3.5 (30/11/2026)

- Nút **Back** ở tab Khách hàng, Nhật ký, Cài đặt quay về tab Tổng quan thay vì rời trang. Chuyển qua lại giữa các tab đó rồi bấm Back cũng chỉ một lần là về Tổng quan. Đang mở form trong tab thì Back đóng form trước.

## 0.3.4 (30/11/2026)

- Cảnh báo ổ NAS theo đúng đánh giá của DSM. Trước đây cứ có bad sector là báo "có dấu hiệu sắp hỏng", kể cả khi DSM vẫn báo Healthy. Giờ chỉ báo khi DSM đánh giá ổ Cảnh báo / Nghiêm trọng / Sắp hỏng / Hỏng. Bad sector thì chỉ báo khi số lượng **tăng** so với lần đọc trước (vd "tăng bad sector: 8 → 12"); số bad sector vẫn hiện trong bảng ổ cứng.
- Ngưỡng nhiệt độ NAS mặc định (`NAS_TEMP_ALERT`) nâng từ 60 lên 70°C. Nhiệt độ hệ thống Synology như DS918+ chạy 55–65°C là bình thường, 60°C báo nhầm liên tục.

## 0.3.3 (29/11/2026)

- **Tài khoản chỉ xem cho khách.** Tab Khách hàng → **Tài khoản xem**: tạo tên đăng nhập, mật khẩu tự tạo, nút **Chép** ra sẵn đoạn gửi khách qua Zalo. Đặt lại mật khẩu, khoá, xoá được. Khách đăng nhập chỉ thấy router và NAS của mình (thẻ, chi tiết, lịch sử, nhật ký), không có nút sửa, bảo trì, thêm; không thấy địa chỉ IP quản trị, user API, ghi chú nội bộ. Đổi mật khẩu hoặc khoá là phiên cũ của khách hết hiệu lực.
- **Banner thông tin KTV.** Tab Cài đặt → **Thông tin KTV hiện cho khách**: tên công ty, KTV phụ trách, số điện thoại, Zalo, lời nhắn. Khách thấy ở đầu trang với nút Gọi và Zalo.
- Trang đăng nhập có thêm ô **Tên đăng nhập**. Quản trị để trống (hoặc gõ `admin`) như cũ.
- **Cài lên điện thoại như app (PWA).** Có icon, mở toàn màn hình không thanh địa chỉ. Chrome Android hiện nút **Cài app** ở góc trên. Số liệu vẫn luôn lấy mới từ máy chủ, chỉ phần giao diện được lưu để mở nhanh khi mạng chập chờn.
- **Router tự gửi số liệu về.** Kiểu kết nối thứ tư khi thêm router: **Ở xa: tự gửi về**. Dán một đoạn lệnh vào router khách, router chạy script `rospatrol-push` theo lịch và gửi CPU, RAM, nhiệt độ, uptime, băng thông WAN, IP công cộng, DHCP, Wi-Fi, firmware về qua HTTPS. Ping thiết bị vẫn chạy (chỉ có/không phản hồi). Quá 2,5 chu kỳ không nhận được gì thì tính là lỗi. Cần điền địa chỉ RosPatrol nhìn từ Internet ở tab Cài đặt.

## 0.3.2 (29/11/2026)

- Bấm nút **Back** của điện thoại (hoặc trình duyệt) sẽ đóng bảng chi tiết router/NAS và các form đang mở, không thoát khỏi trang nữa. Đang mở form Sửa trên bảng chi tiết thì Back lần đầu đóng form, lần hai đóng bảng. Đóng bằng ✕ hoặc Esc thì lịch sử tự lùi theo, nên Back sau đó vẫn hoạt động bình thường.

## 0.3.1 (29/11/2026)

- Gộp 2 nút **+ NAS** và **+ Thêm router** thành một nút **+ Thêm thiết bị**, bấm vào chọn Router MikroTik hoặc NAS. Trên điện thoại nút ghi gọn **+ Thêm** và nằm cùng hàng ô tìm kiếm, bớt một hàng.

## 0.3.0 (29/11/2026)

- **Theo dõi NAS qua SNMP v2c.** Nút **+ NAS** ở trang Tổng quan. Thẻ NAS nằm chung nhóm khách với router, có CPU, RAM, nhiệt độ, thanh dung lượng volume, băng thông, số ổ còn tốt. Trang chi tiết NAS có bảng ổ cứng (trạng thái, sức khoẻ, nhiệt độ, bad sector, tuổi thọ SSD), bảng Storage Pool / Volume, cổng mạng và biểu đồ.
  - Synology: đọc thêm MIB riêng (ổ, RAID, quạt, nguồn, bản DSM). NAS Linux khác đọc phần chung: CPU, RAM, dung lượng, mạng.
  - Cảnh báo mới: ổ hỏng hoặc sắp hỏng, mất ổ, RAID suy giảm/hỏng, volume sắp đầy, NAS nóng, ổ nóng, quạt/nguồn lỗi, NAS rớt hoặc khởi động lại. Bảo trì theo khách áp dụng cả NAS.
  - Bản tin sáng có thêm NAS.
  - Biến môi trường mới: `NAS_TEMP_ALERT` (60), `DISK_TEMP_ALERT` (55), `VOLUME_ALERT` (90).
  - Client SNMP tự viết bằng thư viện chuẩn (`app/snmp.py`), dùng GETBULK nên một lần đọc NAS chỉ mất vài chục ms.
- **Vẽ lại biểu đồ trong trang chi tiết.**
  - Dải **Online** mới: số ô cố định theo khoảng xem (1 giờ = 60 ô × 1 phút, 24 giờ = 96 ô × 15 phút, 7 ngày = 84 ô × 2 giờ). Ô xám là chưa có số liệu, vàng là có lúc mất, đỏ là mất phần lớn. Phía trên ghi % online, số lần mất kết nối và tổng thời gian mất; phía dưới liệt kê các lần mất (giờ bắt đầu → giờ có lại).
  - Băng thông vẽ 2 chiều: tải xuống phía trên, tải lên phía dưới trục 0. Dưới biểu đồ có trung bình và cao nhất.
  - Trục thời gian cố định theo khoảng xem, chỗ mất số liệu để trống thay vì nối liền. Mốc giờ tròn (03:00, 06:00…), qua ngày thì hiện ngày.
  - Rê chuột (hoặc chạm trên điện thoại) ở một biểu đồ thì mọi biểu đồ cùng hiện đường dọc ở mốc đó, tooltip liệt kê đủ các đường. Chú thích phía trên mỗi biểu đồ hiện giá trị mới nhất, rê chuột thì đổi theo mốc đang chỉ.
  - Đường ngưỡng cảnh báo (CPU, nhiệt độ, volume đầy) vẽ nét đứt. Biểu đồ nhiệt độ không còn bắt đầu từ 0°C.
  - Thêm khoảng xem **14 ngày**. Biểu đồ vẽ lại đúng kích thước khi đổi cỡ cửa sổ, chữ không còn bị kéo giãn.
  - Màu đường đã kiểm tra cho người mù màu, cả nền sáng lẫn nền tối. CPU/RAM đổi sang tím/xanh ngọc, không còn dùng màu đỏ (đỏ để dành cho lỗi).
- Tab **Router** đổi tên thành **Tổng quan**.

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
