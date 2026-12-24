<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="app/static/icons/logo-dark.svg">
    <img src="app/static/icons/logo.svg" alt="Logo RosPatrol" width="96">
  </picture>
</p>

# RosPatrol

Web tự host để theo dõi router MikroTik, NAS và AP Wi-Fi của nhiều khách cùng lúc, cuối tháng xuất báo cáo gửi khách. Viết cho người làm lắp đặt, bảo trì mạng cho nhiều chỗ: một trang thấy hết router của khách nào đang rớt, cảnh báo đẩy về Telegram hoặc Gotify, khách có tài khoản xem riêng.

Không cần Grafana hay Prometheus, không cài script hay agent lên router. App đọc router qua RouterOS API bằng một user chỉ đọc, đọc NAS và AP qua SNMP v2c. Chạy trong một container, dữ liệu nằm trong một file SQLite.

*English summary at the bottom.*

![Trang Tổng quan](docs/img/tong-quan.png)

## Mục lục

- [Tính năng](#tính-năng)
- [Cài đặt](#cài-đặt)
- [Thêm router](#thêm-router)
- [Router ở xa](#router-ở-xa)
- [Thiết bị và đường WAN](#thiết-bị-và-đường-wan)
- [NAS](#nas)
- [AP Wi-Fi](#ap-wi-fi)
- [Cảnh báo](#cảnh-báo)
- [Báo cáo tháng](#báo-cáo-tháng)
- [Tài khoản xem cho khách](#tài-khoản-xem-cho-khách)
- [Tài khoản kỹ thuật](#tài-khoản-kỹ-thuật)
- [Biến môi trường](#biến-môi-trường)
- [Cập nhật, sao lưu, bảo mật](#cập-nhật-sao-lưu-bảo-mật)

## Tính năng

**Giám sát**

- Trang Tổng quan chia khung theo **khách hàng**. Mỗi khung có địa chỉ, người liên hệ, trạng thái chung, rồi tới router, NAS, AP của khách đó.
- **Router MikroTik:** CPU, RAM, nhiệt độ, uptime, băng thông WAN, IP công cộng, DDNS, số máy DHCP, client Wi-Fi, từng cổng mạng, firmware. Biểu đồ từ 1 giờ tới 14 ngày, dải online có % và danh sách sự cố.
- **Ping từ router:** router tự ping camera, đầu ghi, switch… và từng đường WAN, không cần script. Đọc luôn Netwatch có sẵn trên router.
- **NAS qua SNMP v2c:** CPU, RAM, nhiệt độ, volume, băng thông. Synology đọc thêm từng ổ (sức khoẻ, bad sector, nhiệt độ, tuổi thọ SSD), RAID, quạt, nguồn, bản DSM mới.
- **AP Wi-Fi qua SNMP v2c:** Aruba Instant chỉ cần VC IP là đọc được cả cụm: từng AP, từng radio (kênh, công suất, độ nghẽn, nhiễu), SSID, danh sách client. Ruijie đọc CPU, RAM, băng thông. Hãng khác đọc phần chung, có nút xuất dữ liệu SNMP để thêm hãng mới.
- **Router ở xa** đi được 3 đường: API-SSL (một đoạn lệnh dán vào router khách), WireGuard về router trung tâm, hoặc router tự gửi số liệu về qua HTTPS (đang thử nghiệm).

<p>
  <img src="docs/img/chi-tiet-router.png" alt="Chi tiết router" width="49%">
  <img src="docs/img/cum-aruba.png" alt="Cụm Aruba Instant" width="49%">
</p>

**Cảnh báo**

- Gửi qua Telegram, Gotify hoặc cả hai. Mỗi khách có thể có nhóm Telegram riêng.
- Rớt và có lại (kèm thời gian rớt), khởi động lại, CPU hoặc nhiệt cao, WAN rớt, thiết bị ping không phản hồi, firmware cũ hơn RouterOS, ổ NAS hỏng hoặc bị DSM cảnh báo, RAID suy giảm, volume sắp đầy, AP trong cụm rớt, AP quá đông, kênh nghẽn.
- **Gom tin khi cúp điện:** cả chỗ rớt cùng lúc thì nhận 1 tin, không phải chục tin.
- Khởi động lại RosPatrol giữa chừng vẫn nhớ thiết bị nào đang rớt, nên tin có lại vẫn tới đủ.
- **Bảo trì:** tạm tắt cảnh báo khi đang làm ở chỗ khách. Hết giờ mà vẫn rớt thì nhắn bù.
- **Báo khi cấu hình router bị đổi:** thêm user, sửa firewall, NAT, scheduler, VPN, bật SOCKS… kèm tên người đổi và giờ đổi.
- **Bản tin sáng** tóm tắt 24 giờ qua.

**Báo cáo tháng**

- Trang khổ A4 cho từng khách, bấm In → Lưu PDF. Đầu trang có logo, tên, MST, địa chỉ công ty.
- Độ ổn định, sự cố, mức cao nhất (lúc nào, thiết bị nào), dung lượng Internet, giờ cao điểm, từng cổng, Wi-Fi, NAS.
- **Đề xuất** tự soạn theo số liệu, sửa hoặc xoá từng dòng trước khi in.
- **Quét bảo mật** router mỗi ngày (firewall hở, DNS mở ra Internet, còn bật telnet, user admin, UPnP…) và nhắc nâng RouterOS theo mốc tự đặt. Kết quả vào phần Đề xuất.
- **Công việc đã thực hiện:** ghi việc đã làm ở khách trong tháng, báo cáo tự đưa vào.
- Ngày 1 hằng tháng nhắn link báo cáo của từng khách về kênh Telegram/Gotify của quản trị.

**Khác**

- **Tài khoản xem cho khách:** khách chỉ thấy thiết bị và báo cáo của mình, không thấy IP quản trị hay mật khẩu.
- Cài lên điện thoại như app (PWA), giao diện tiếng Việt, có nền tối.
- Widget cho [Homepage](https://gethomepage.dev).
- Chỉ dùng thư viện chuẩn của Python, chạy trên amd64, arm64, armv7.

## Cài đặt

### Chạy container

Tạo một thư mục, chép file [`compose.yaml`](compose.yaml) của repo vào, tạo file `.env` cạnh nó:

```env
ROSPATROL_PASSWORD=mat-khau-vao-web
ROUTER_USER=rospatrol
ROUTER_PASS=mat-khau-user-api-tren-router
# chọn một hoặc cả hai kênh thông báo
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
GOTIFY_URL=
GOTIFY_TOKEN=
```

```bash
docker compose up -d
```

Mở `http://IP-máy-chủ:8080`.

Nên ghi cố định số phiên bản trong `compose.yaml` (vd. `ghcr.io/qvtek/rospatrol:0.4.18`) thay cho `latest`, để biết mình đang chạy bản nào và chỉ lên bản mới khi muốn. Xem các bản ở [CHANGELOG.md](CHANGELOG.md).

Muốn xem thử giao diện với thiết bị giả trước:

```bash
docker run --rm -p 8080:8080 -e ROSPATROL_DEMO=1 ghcr.io/qvtek/rospatrol:latest
```

### Thông báo

- **Telegram:**
  1. Nhắn @BotFather, gõ `/newbot` để tạo bot và lấy token.
  2. Nhắn cho bot vừa tạo một tin bất kỳ.
  3. Mở `https://api.telegram.org/bot<TOKEN>/getUpdates`, số ở `"chat":{"id":…` là `TELEGRAM_CHAT_ID`.
  4. Muốn khách nhận cảnh báo trong nhóm riêng: thêm bot vào nhóm, nhắn một tin trong nhóm, lấy Chat ID của nhóm (số âm) ở link trên, điền vào ô **Chat ID nhóm Telegram riêng** của khách đó.
- **Gotify:** tạo **Application** trong Gotify rồi lấy token của nó. Không dùng token của Client.

Đặt cả hai thì mỗi tin gửi cùng lúc qua cả hai. Tab **Cài đặt** có nút gửi thử thông báo, xem trước bản tin sáng và gửi thử tin báo cáo tháng.

### Thông tin công ty

Tab **Cài đặt**:

- **Công ty trên báo cáo tháng:** tên đầy đủ, MST, địa chỉ, điện thoại, email, website và logo (PNG, JPG, WebP hoặc SVG). In ở đầu và cuối báo cáo.
- **Thông tin KTV hiện cho khách:** khung ở đầu trang của tài khoản xem, có nút gọi và nhắn Zalo.

## Thêm router

### Tạo user chỉ đọc trên router

Trên router (WinBox → New Terminal), thay `IP_MAY_CHU` và mật khẩu:

```
/user group add name=monitor policy=api,read,test
/user add name=rospatrol group=monitor password=MAT_KHAU address=IP_MAY_CHU/32
```

- Quyền `test` để router chạy được lệnh ping thiết bị.
- Không dùng user `admin`.
- Tab **Cài đặt** → **Lệnh tạo user trên router** có sẵn đoạn lệnh này với tên user lấy từ `ROUTER_USER`. Mật khẩu thì tự sửa cho trùng `ROUTER_PASS`.

### Router trong cùng mạng

API (cổng 8728) phải bật và máy chủ phải vào được cổng đó. Xem bằng `/ip service print where name=api`:

- Cột address trống nghĩa là IP nào cũng gọi được.
- Có IP trong cột address thì thêm IP máy chủ vào, giữ IP cũ: `/ip service set api address=IP_CU,IP_MAY_CHU/32`.

Router có firewall chặn chain input thì thêm rule cho phép, đặt **trên** các rule drop:

```
/ip firewall filter add chain=input protocol=tcp dst-port=8728 src-address=IP_MAY_CHU action=accept comment="RosPatrol" place-before=0
```

Kiểm tra từ máy chủ: `nc -zv -w 3 IP_ROUTER 8728`, báo `succeeded` là được.

Trên web bấm **+ Thêm thiết bị → Router MikroTik**, nhập tên, IP, chọn khách. Để trống User/Mật khẩu thì app dùng `ROUTER_USER` / `ROUTER_PASS`. Bấm **Thử kết nối** rồi mới lưu.

## Router ở xa

Router ở nhà khách, chi nhánh, chỗ khác mạng với máy chạy RosPatrol. Có 3 cách, chọn theo mạng bên khách:

| Cách | Dùng khi | Phải làm |
|---|---|---|
| **API-SSL** (nên dùng) | router khách có IP công cộng hoặc DDNS, mở được cổng | dán 1 đoạn lệnh vào router khách |
| **WireGuard** | router khách sau NAT nhà mạng, không mở cổng được | dán 1 đoạn vào router khách, 1 đoạn vào router trung tâm |
| **Tự gửi về** (thử nghiệm) | như trên nhưng không muốn dựng VPN | dán 1 đoạn vào router khách, RosPatrol phải mở ra Internet |

### API-SSL

Router khách mở cổng API-SSL (8729) nhưng chỉ cho địa chỉ nơi đặt máy RosPatrol vào. Router ở nơi đặt máy RosPatrol không phải đụng gì.

1. Tab **Cài đặt** → **Router ở xa qua API-SSL**: điền IP công cộng hoặc DDNS nơi đặt máy RosPatrol (vd. tên IP Cloud của router nhà `xxxx.sn.mynetname.net`).
2. **+ Thêm thiết bị → Router MikroTik** → **Ở xa: API-SSL**, nhập tên, khách, địa chỉ router khách (IP công cộng hoặc DDNS) → **Tạo lệnh**.
3. Dán đoạn lệnh vào Terminal router khách rồi bấm **Kiểm tra kết nối**.

Đoạn lệnh chạy được trên RouterOS v6 và v7. Nó tạo chứng chỉ tự ký, user API chỉ đọc với mật khẩu riêng, address-list `RosPatrol` chứa địa chỉ đó, và rule cho phép đặt trên rule drop đầu tiên. Dán lại nhiều lần cũng không sao. Đang ở Safe Mode thì nhấn Ctrl+X thoát ra trước, kẻo đóng WinBox là router hoàn tác hết.

### WireGuard

Router khách tự quay về một **router trung tâm** (MikroTik có WireGuard server, đi được tới máy chạy RosPatrol). RosPatrol đi ngược qua đường hầm để đọc router.

1. Tab **Cài đặt** → **Đường hầm WireGuard**, điền một lần: public key interface WireGuard của router trung tâm (`/interface wireguard print`), IP công cộng hoặc DDNS của router trung tâm, dải đường hầm (mặc định `10.11.12.0/24`), IP máy chạy RosPatrol.
2. **+ Thêm thiết bị → Router MikroTik** → **Ở xa: WireGuard**, nhập tên, khách → **Tạo lệnh**. App tự chọn IP đường hầm còn trống, tạo khoá, tạo user API riêng.
3. Dán đoạn 1 vào router khách, đoạn 2 vào router trung tâm, bấm **Kiểm tra kết nối**.

Khoá riêng của router chỉ hiện một lần, app không lưu. Lỡ mất thì mở router → **Lệnh WireGuard** tạo khoá mới rồi dán lại cả 2 đoạn. Router trung tâm không được masquerade gói đi vào đường hầm, vì router khách phải thấy đúng IP máy RosPatrol thì user API mới cho đăng nhập.

### Tự gửi về (thử nghiệm)

Cách này **đang thử nghiệm**, chưa chạy với router khách thật nào; nên ưu tiên API-SSL hoặc WireGuard. Router chạy một script theo lịch, đọc số liệu rồi gửi về RosPatrol qua HTTPS. RosPatrol phải mở ra Internet sau reverse proxy có HTTPS.

1. Tab **Cài đặt** → **Router tự gửi số liệu về**: điền địa chỉ RosPatrol nhìn từ Internet (vd. `https://ros.example.com`).
2. **+ Thêm thiết bị → Router MikroTik** → **Ở xa: tự gửi về**, nhập tên, khách, cổng WAN (để trống thì script tự dò) → **Tạo lệnh**.
3. Dán vào router khách. Lệnh tạo script `rospatrol-push` chạy mỗi `POLL_INTERVAL` giây.

Mỗi router có một mã riêng trong đường dẫn gửi về. Lộ mã thì mở router → **Lệnh tự gửi** tạo mã mới. Cách này thiếu bảng cổng và Netwatch. Ping thiết bị vẫn có nhưng chỉ biết có phản hồi hay không, không có độ trễ.

## Thiết bị và đường WAN

Mở router → **Thiết bị & đường WAN** → **+ Thêm**:

- **Thiết bị trong mạng:** IP switch, đầu ghi, NAS, máy chấm công, AP không đọc SNMP được… Để trống Interface để router tự tìm đường.
- **Đường Internet:** địa chỉ 8.8.8.8. Line PPPoE thì điền Interface (`pppoe-out1`, `pppoe-out2`). Line ether/DHCP trong dual-WAN thì điền Routing table của line đó. Router 1 WAN để trống cả hai.

Chỉ thêm thiết bị mà rớt là phải đi xử lý. Điện thoại, laptop, máy nhân viên tắt là "rớt", sẽ báo liên tục. Thiết bị nhận IP động thì đặt IP cố định trên DHCP trước. Chỗ có chục camera thì ping đầu ghi là đủ. Mỗi chỗ tầm 3–8 IP là vừa.

Mỗi chu kỳ router ping 3 gói. Mất hết 3 gói trong 2 lần liên tiếp thì báo. Thiết bị trả lời mất khoảng 1 giây, thiết bị rớt khoảng 3 giây, nên router ping nhiều thì tăng `POLL_INTERVAL`.

## NAS

**+ Thêm thiết bị → NAS**, nhập IP và community SNMP, bấm **Thử kết nối**.

Bật SNMP trên Synology: **Control Panel → Terminal & SNMP → SNMP**, tick **SNMPv1, SNMPv2c**, đặt community riêng (đừng để `public`). Trong **Control Panel → Security → Firewall**, chỉ cho IP máy RosPatrol vào UDP 161.

RosPatrol chỉ nói SNMP v2c, vì v3 cần mã hoá AES/DES mà thư viện chuẩn của Python không có. Community v2c đi dạng chữ thường trên mạng, nên giới hạn bằng firewall như trên. NAS ở xa thì đi qua VPN hoặc NAT có giới hạn IP nguồn.

Cảnh báo ổ cứng bám theo đánh giá sức khoẻ của DSM: DSM còn báo Healthy thì RosPatrol không tự kết luận ổ hỏng. Bad sector chỉ báo khi số đó tăng. Dung lượng volume lấy số 64-bit, volume trên 8 TB vẫn đúng.

## AP Wi-Fi

**+ Thêm thiết bị → AP Wi-Fi**, nhập IP và community SNMP, bấm **Thử kết nối**.

- **Aruba Instant:** bật SNMP ở **Configuration → System → Show advanced → Monitoring** (hoặc SSH: `configure terminal`, `snmp-server community <tên>`, `exit`, `commit apply`). Nhập **VC IP** của cụm (**Configuration → System → General → Virtual Controller IP**). VC IP luôn đi theo con đang làm VC nên AP nào chết cũng không mất số liệu cả cụm. AP chưa đặt tên thì RosPatrol gọi theo model + IP, vd. "325 · 192.168.10.21". Aruba Instant On không có SNMP.
- **Ruijie (RGOS):** đọc CPU, RAM, firmware, băng thông 2.4G/5G. Ruijie không đưa số client, SSID, kênh qua SNMP, phần đó xem trên Ruijie Cloud. Ruijie bắt community phức tạp, có chữ hoa.
- **Hãng khác:** đọc uptime, CPU/RAM (nếu AP trả), băng thông cổng. Muốn thêm số client, kênh, độ nghẽn thì mở chi tiết AP, bấm **Xuất dữ liệu SNMP**, gửi file đó kèm ảnh giao diện quản lý AP để thêm hãng.
- **AP ở mạng khách** (sau router MikroTik đã có trong RosPatrol): trong form AP mở **Tạo lệnh mở cổng trên router khách**, chọn router, nhập IP nội bộ của AP (hoặc VC IP). App điền sẵn địa chỉ và cổng ngoài (16161, 16162…) và sinh lệnh NAT dán vào router khách. Router đi API-SSL thì chỉ address-list `RosPatrol` vào được, router đi WireGuard thì đi qua đường hầm.

## Cảnh báo

Ngưỡng đặt bằng biến môi trường (xem bảng ở dưới). CPU, độ nghẽn, số client phải vượt 3 lần đọc liên tiếp mới báo, để khỏi báo vì một đợt tăng ngắn.

**Gom tin.** Trong `ALERT_GROUP_S` giây (mặc định 60), các tin rớt của cùng một khách gộp thành một tin, tin có lại và khởi động lại cũng vậy:

```
🔴 Công ty An Phát: 3 thiết bị mất kết nối cùng lúc
Rớt gần như cùng lúc, có thể do cúp điện hoặc đứt đường mạng chung.
• Router kho: Mất kết nối: timed out
• Aruba tầng 2: AP mất kết nối: timeout
• Đường WAN VNPT không phản hồi
```

Chỉ có một tin thì gửi như bình thường, trễ khoảng một phút. CPU, nhiệt, ổ, nghẽn kênh vẫn gửi ngay. Nhật ký vẫn ghi từng dòng. Đặt `ALERT_GROUP_S=0` để tắt gom.

**Mạng chỗ đặt RosPatrol mất.** Lúc đó mọi router, AP ở xa cùng không đọc được, nhưng chúng không rớt. Mỗi lần đọc lỗi, RosPatrol thử kết nối tới 1.1.1.1, 8.8.8.8, 9.9.9.9 (cổng 443). Không tới được cái nào thì bỏ qua lần đọc đó, không báo rớt, chỉ gửi một tin "RosPatrol mất Internet" và một tin khi có lại. Thiết bị trong LAN mà rớt đúng lúc đó thì có mạng lại mới báo. Máy không cho ra Internet thì tính năng này tự tắt. Đổi địa chỉ thử bằng `NETCHECK_HOSTS`, tắt bằng `NETCHECK_HOSTS=off`.

**Đổi cấu hình.** 15 phút một lần RosPatrol so user, scheduler, script, rule firewall/NAT, dịch vụ quản trị, tài khoản VPN, WireGuard, SOCKS, UPnP, SNMP của từng router với lần trước. Mỗi ngày so thêm IP, route, DNS, interface, phiên bản. Có khác thì nhắn về kênh quản trị, kèm người đổi và giờ đổi lấy từ log của router:

```
🔧 Router kho đổi cấu hình (kythuat, 14:32 23/12)
• thêm user hacker (nhóm full)
• scheduler ddns: đổi nội dung
• bật SOCKS
```

Đổi thứ tự rule hay mục dynamic thì không báo. Không đọc mật khẩu hay khoá; nội dung script chỉ lưu mã băm. Router đang bảo trì thì để dành, hết bảo trì gửi một tin tóm tắt.

**Bảo trì.** Mở thiết bị → **Bảo trì**, chọn thời gian. Trong lúc bảo trì không gửi cảnh báo, báo cáo tháng ghi lần rớt đó là bảo trì, không tính là sự cố.

## Báo cáo tháng

Tab **Khách hàng** → **Báo cáo tháng** ở thẻ khách. Trang mở trong tab mới, chọn tháng ở thanh trên cùng, bấm **In / Lưu PDF** rồi chọn Lưu dưới dạng PDF trong Chrome. Nên dùng Chrome hoặc Edge trên máy tính để in.

<p>
  <img src="docs/img/bao-cao.png" alt="Báo cáo tháng, trang đầu" width="49%">
  <img src="docs/img/bao-cao-de-xuat.png" alt="Báo cáo tháng, công việc và đề xuất" width="49%">
</p>

Nội dung:

- Đầu thư công ty, khách, địa chỉ, kỳ báo cáo, số thiết bị, một câu tóm tắt và 4 ô: online, số lần rớt, tổng thời gian mất, dung lượng Internet.
- **Độ ổn định** từng thiết bị và từng đường WAN/thiết bị ping, kèm so với tháng trước.
- **Mức cao nhất trong tháng:** CPU, RAM, nhiệt, băng thông, client Wi-Fi… kèm thiết bị và giờ:phút xảy ra.
- **Sự cố:** từng lần rớt, mất bao lâu, lần nào do bảo trì.
- Từng router: dung lượng theo ngày, tốc độ theo giờ, giờ cao điểm, tài nguyên, cổng vật lý đang cắm.
- Wi-Fi: client theo ngày và giờ, từng AP, kênh nghẽn nhất (tính thời gian bận trên 50%), SSID, băng tần.
- NAS: volume và dự báo ngày đầy, ổ cứng, RAID, nguồn, quạt.
- **Công việc đã thực hiện** và **Đề xuất** ở trang cuối, kèm ô ghi chú thêm.

**Đề xuất** tự soạn theo luật trong app (router rớt nhiều, WAN chập chờn, kênh nghẽn lâu, ổ nóng, volume sắp đầy, firmware cũ…), xưng "bên em", gọi khách "anh". Mỗi dòng có **Giữ / Sửa / Xoá**. Dòng mới phát sinh tô vàng. Dòng xoá không in ra. Tháng không có gì đáng nói thì chỉ có một dòng hệ thống chạy ổn định.

**Quét bảo mật.** Mỗi router được quét một lần mỗi ngày, bằng chính user chỉ đọc dùng để giám sát (quyền `api,read,test` là đủ). RosPatrol đọc firewall, dịch vụ quản trị, user, DNS, SNMP, Wi-Fi, chứng chỉ… rồi xét 23 luật. Lỗi tìm được thành dòng Đề xuất, lỗi nặng lên đầu:

```
Router moc-q9 chưa chặn truy cập từ Internet vào chính router trên đường pppoe-out2.
Ai dò ra IP cũng thấy được các cổng quản trị như Winbox, SSH và thử mật khẩu được.
Bên em sẽ thêm rule chặn, chỉ chừa máy quản trị.
```

Rule chặn theo cổng WAN (`in-interface=pppoe-out1`, `in-interface-list=WAN`) tính là đã chặn, router nhiều WAN thì từng đường phải được chặn. TCP và UDP xét riêng. Không đọc mật khẩu hay khoá nào. Router v6 thiếu mục nào thì luật đó bỏ qua.

**Nhắc nâng RouterOS.** Tab **Cài đặt** → **Nhắc nâng RouterOS**, nhập bản tối thiểu cho dòng 6 và dòng 7. Router thấp hơn mốc của dòng mình thì có dòng đề xuất nâng và một mục trong bản tin sáng. Chỉ nhắc trong cùng dòng, không bao giờ nhắc từ 6 lên 7. Để trống thì không nhắc.

**Công việc.** Tab **Khách hàng** → **Công việc** ở thẻ khách, ghi ngày và việc đã làm (thay switch, đổi kênh, nâng firmware…). Báo cáo tháng đó tự đưa vào mục Công việc đã thực hiện. Tháng không ghi gì thì mục này không hiện.

**Tin nhắc ngày 1.** Sáng ngày 1, sau bản tin sáng, RosPatrol gửi về kênh Telegram/Gotify chung (không gửi nhóm khách) link báo cáo tháng trước của từng khách có thiết bị. Link lấy theo địa chỉ quản trị hay dùng để mở RosPatrol, ưu tiên tên miền. Muốn chỉ định thì đặt `ROSPATROL_PUBLIC_URL`.

Báo cáo đọc từ bảng tổng hợp theo ngày, giữ `DAILY_RETENTION_DAYS` ngày (mặc định khoảng 3 năm), nên xem lại báo cáo cũ vẫn được dù lịch sử chi tiết chỉ giữ `RETENTION_DAYS` ngày.

## Tài khoản xem cho khách

Tab **Khách hàng** → **Tài khoản xem** → nhập tên đăng nhập → **Tạo tài khoản**. Mật khẩu để trống thì app tự tạo. Bấm **Chép** để gửi khách qua Zalo: link, tên đăng nhập, mật khẩu. Cần đặt `ROSPATROL_PASSWORD` trước.

Khách đăng nhập chỉ thấy thiết bị của mình, lịch sử, nhật ký và nút **Báo cáo tháng**. Khách không sửa được gì, không thấy IP quản trị, user API, ghi chú nội bộ, không sửa được phần Đề xuất. Quản trị đăng nhập thì để trống ô tên đăng nhập (hoặc gõ `admin`).

<img src="docs/img/dien-thoai.png" alt="RosPatrol trên điện thoại" width="280" align="right">

**Cài lên điện thoại:** mở RosPatrol bằng Chrome trên Android → **Cài app** (hoặc menu ⋮ → **Thêm vào màn hình chính**). iPhone: Safari → Chia sẻ → **Thêm vào MH chính**. Cần mở qua HTTPS.

<br clear="right">

## Tài khoản kỹ thuật

Cho kỹ thuật viên đi công trình, dùng trên web hoặc trong app TKP Tools (mục RosPatrol). Tab **Cài đặt** → **Tài khoản kỹ thuật** → nhập tên đăng nhập, tên, số điện thoại → **Tạo**. Mật khẩu để trống thì tự tạo, bấm **Chép** để gửi.

| Việc | Admin | Kỹ thuật | Khách |
|---|---|---|---|
| Xem thiết bị, sự cố, biểu đồ | mọi khách | mọi khách | của mình |
| Bật/tắt bảo trì, đọc lại thiết bị | có | có | không |
| Ghi công việc đã thực hiện | có | có (sửa dòng mình ghi) | không |
| Thêm, sửa, xoá router, khách, tài khoản | có | không | không |
| Cài đặt thông báo, WireGuard, công ty | có | không | không |

Nhật ký ghi tên kỹ thuật viên khi họ bật/tắt bảo trì. Khoá tài khoản thì phiên đăng nhập đang mở cũng hết hiệu lực ngay.

## Biến môi trường

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `ROSPATROL_PASSWORD` | | **bắt buộc**: mật khẩu vào web. Không đặt thì RosPatrol không chạy (trừ chế độ demo) |
| `ROUTER_USER` / `ROUTER_PASS` | | user API dùng chung cho router nhập tay |
| `POLL_INTERVAL` | 30 | giây giữa 2 lần đọc |
| `DOWN_AFTER` | 2 | số lần đọc lỗi liên tiếp mới báo mất kết nối |
| `CPU_ALERT` | 90 | ngưỡng CPU % |
| `TEMP_ALERT` | 75 | ngưỡng nhiệt độ router °C |
| `NAS_TEMP_ALERT` | 70 | ngưỡng nhiệt độ NAS °C |
| `DISK_TEMP_ALERT` | 55 | ngưỡng nhiệt độ từng ổ °C |
| `VOLUME_ALERT` | 90 | báo khi volume dùng quá bao nhiêu % |
| `AP_UTIL_ALERT` | 80 | báo khi một radio bận quá bao nhiêu % |
| `NETCHECK_HOSTS` | `1.1.1.1:443,8.8.8.8:443,9.9.9.9:443` | địa chỉ thử xem máy chạy RosPatrol còn Internet không; mất thì tạm không báo rớt thiết bị. `off` để tắt |
| `AP_CLIENT_ALERT` | 60 | báo khi một AP quá bao nhiêu client; 0 = tắt |
| `ALERT_GROUP_S` | 60 | giây gom tin rớt/có lại của cùng khách; 0 = tắt |
| `RETENTION_DAYS` | 14 | số ngày giữ lịch sử chi tiết |
| `DAILY_RETENTION_DAYS` | 1100 | số ngày giữ số liệu theo ngày cho báo cáo tháng |
| `DIGEST_TIME` | 08:00 | giờ gửi bản tin sáng (và tin nhắc báo cáo ngày 1); trống thì tắt |
| `TZ` | Asia/Ho_Chi_Minh | múi giờ |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | | kênh Telegram chung |
| `GOTIFY_URL` / `GOTIFY_TOKEN` | | kênh Gotify |
| `ROSPATROL_PUBLIC_URL` | trống | địa chỉ web của RosPatrol cho link trong tin nhắn; trống thì tự lấy |
| `ROSPATROL_WIDGET_TOKEN` | trống | khoá cho widget Homepage; trống thì tắt |
| `ROSPATROL_SECRET` | trống | chuỗi bí mật làm khoá mã hoá, thay cho file `secret.key` |
| `ROSPATROL_DEMO` | | đặt `1` để chạy với thiết bị giả |

### Widget cho Homepage

Đặt một chuỗi ngẫu nhiên vào `ROSPATROL_WIDGET_TOKEN` (vd. `openssl rand -hex 24`) rồi khởi động lại container. Endpoint chỉ trả số đếm, không có tên thiết bị hay IP:

```
GET /api/widget   (header Authorization: Bearer <khoá>)
{"total": 12, "online": 11, "down": 1, "warning": 2, "targets_down": 1}
```

Trong `services.yaml` của Homepage:

```yaml
- RosPatrol:
    icon: mikrotik.svg
    href: https://rospatrol.example.com
    widget:
      type: customapi
      url: http://rospatrol:8080/api/widget
      refreshInterval: 30000
      headers:
        Authorization: Bearer {{HOMEPAGE_VAR_ROSPATROL_KEY}}
      mappings:
        - field: online
          label: Online
        - field: down
          label: Offline
        - field: warning
          label: Warning
```

## Cập nhật, sao lưu, bảo mật

**Lên bản mới:** sửa số phiên bản trong `compose.yaml`, rồi chạy

```bash
docker compose pull && docker compose up -d
```

Xong nhấn Ctrl+F5 trên trình duyệt. Bản đang chạy hiện ở tab Cài đặt hoặc `/healthz`. Trước khi tắt, RosPatrol ghi lại số liệu đang dở và trạng thái cảnh báo, nên cập nhật giữa chừng không mất tin có lại.

**Theo dõi chính RosPatrol:** RosPatrol chết thì không còn ai gửi cảnh báo, nên cần một công cụ khác (Uptime Kuma, Healthchecks…) gọi `/healthz` mỗi phút, tốt nhất chạy ở máy khác. Bình thường `/healthz` trả `200`. Quá 3 chu kỳ đọc (ít nhất 90 giây) mà vòng đọc không chạy, hoặc không thiết bị nào đọc xong, thì trả `503` kèm lý do, vd. `{"ok": false, "error": "không thiết bị nào đọc xong đã 140 giây", ...}`. Docker cũng dựa vào đó để đánh dấu container `unhealthy`. Với Uptime Kuma: chọn kiểu HTTP(s), địa chỉ `http://<máy chạy RosPatrol>:<cổng>/healthz`, không cần đăng nhập.

**Sao lưu:** dữ liệu nằm trong thư mục `/data` của container, gồm `rospatrol.db` và `secret.key`. Sao lưu cả hai. Mật khẩu router mã hoá bằng `secret.key`, mất file này thì phải nhập lại mật khẩu từng router.

**Bảo mật:**

- User trên router chỉ có quyền `api,read,test`, lộ mật khẩu cũng không sửa được cấu hình router.
- `ROSPATROL_PASSWORD` là bắt buộc. Mở ra ngoài LAN thì để RosPatrol sau reverse proxy có HTTPS. Sai mật khẩu 5 lần thì khoá đăng nhập 5 phút theo IP. IP lấy từ header `X-Real-IP` / `X-Forwarded-For` chỉ khi kết nối tới từ mạng riêng (proxy trong LAN hay mạng Docker); kết nối từ Internet thì dùng IP thật, không tin header.
- Không mở đăng ký tài khoản công khai. Ai muốn dùng thì tự chạy container của mình.

## Giấy phép

[AGPL-3.0](LICENSE). Dùng, sửa, chạy thoải mái. Ai sửa code rồi cho người khác dùng qua mạng thì phải công khai mã nguồn phần đã sửa.

---

## English summary

RosPatrol is a self-hosted web app for installers who look after the networks of many customers. It monitors MikroTik RouterOS devices through the RouterOS API (a read-only user, no agent or script on the routers), NAS boxes and Wi-Fi access points over SNMP v2c, groups everything by customer, and produces a monthly report per customer.

- Routers: resources, WAN traffic and public IP, interfaces, DHCP and Wi-Fi clients, firmware, pings to devices and to each WAN line run by the router itself, Netwatch. Remote routers via API-SSL (one script pasted on the customer router), WireGuard back to a hub router, or push over HTTPS (experimental).
- NAS: CPU, RAM, temperature, volumes, traffic; Synology disks, RAID, fans, power and DSM updates in detail.
- Wi-Fi: Aruba Instant clusters in full (per-AP radios, channel utilisation and busy time, SSIDs, clients); Ruijie and other vendors via standard MIBs, with an SNMP dump button to add new vendors.
- Alerts to Telegram and/or Gotify: down/up with outage length, reboot, high CPU/temperature, WAN down, device unreachable, outdated firmware, failing disk, degraded RAID, volume almost full, AP down in a cluster, busy channel. Alerts from one customer within a minute are grouped into one message (power cuts), alert state survives restarts, maintenance windows, daily digest.
- Monthly report: printable A4 page with company letterhead, uptime, incidents, peaks with time and device, traffic, ports, Wi-Fi, NAS, a log of work done and auto-written recommendations you can keep, edit or delete. A link to each customer's report is sent on the 1st of the month.
- Monitoring host offline: when the RosPatrol host itself loses Internet, remote devices are not reported as down; one notice is sent instead (`NETCHECK_HOSTS`).
- Configuration change alerts: snapshot every 15 minutes of users, scheduler, scripts, firewall/NAT, services, VPN accounts, WireGuard peers, SOCKS/UPnP/SNMP (daily for addresses, routes, DNS, interfaces, packages), compared with the previous one; who and when taken from the router log. No secrets are read.
- Daily read-only security scan of each router (firewall gaps per WAN line, open DNS resolver, plaintext services, default admin, UPnP, SOCKS, PPTP, SNMP, Wi-Fi, certificates), works on RouterOS v6 and v7; findings go into the report's recommendations. Reminder to upgrade RouterOS within the same major version, against minimums you set.
- Read-only customer accounts, PWA, Homepage widget.

Single container, Python standard library only, SQLite storage, amd64/arm64/armv7. The UI and the report are in Vietnamese.

A password (`ROSPATROL_PASSWORD`) is required except in demo mode. Quick start: `docker run --rm -p 8080:8080 -e ROSPATROL_DEMO=1 ghcr.io/qvtek/rospatrol:latest`
