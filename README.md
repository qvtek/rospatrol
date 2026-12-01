# RosPatrol

Web tự host để giám sát nhiều router MikroTik (RouterOS) cùng lúc, dành cho người lắp đặt và quản lý mạng cho nhiều khách. Không cần Grafana hay Prometheus, không cài script lên router: app đọc router qua API bằng một user chỉ đọc.

*English summary at the bottom.*

## Tính năng

- Trang tổng quan chia theo **khách hàng**: router nào đang chạy, rớt, chập chờn.
- Mỗi router: CPU, RAM, nhiệt độ, uptime, băng thông WAN, IP công cộng, DDNS, số máy DHCP, client Wi-Fi, trạng thái từng cổng, biểu đồ 1 giờ đến 14 ngày.
- **Ping thiết bị sau router** (camera, đầu ghi, AP…) và **từng đường WAN**. Router tự ping, không cần script.
- Đọc mục **Netwatch** đã cấu hình sẵn trên router.
- **Router tự gửi số liệu về** cho router sau NAT nhà mạng: dán một đoạn lệnh, không cần mở cổng hay dựng VPN.
- **Tài khoản chỉ xem cho khách**: khách chỉ thấy thiết bị của mình, đầu trang có thông tin KTV để gọi hoặc nhắn Zalo.
- **Cài lên điện thoại như app** (PWA).
- **Theo dõi NAS qua SNMP v2c**: CPU, RAM, nhiệt độ, dung lượng từng volume, băng thông. Với Synology còn đọc được tình trạng từng ổ (sức khoẻ, bad sector, nhiệt độ), RAID, quạt, nguồn và bản DSM. NAS khác (TrueNAS, OpenMediaVault…) đọc được phần chung.
- **Theo dõi AP Wi-Fi qua SNMP v2c**: với Aruba Instant, chỉ cần VC IP là có cả cụm: từng AP, từng radio (kênh, công suất, độ nghẽn, noise), SSID, danh sách client (tên, IP, AP, băng tần, SNR, tốc độ). AP hãng khác (Ruijie, Aerohive, UniFi…) đọc được uptime, CPU/RAM, băng thông cổng; có nút xuất dữ liệu SNMP thô để thêm hãng mới.
- **Cảnh báo** qua Telegram và/hoặc Gotify khi:
  - router mất kết nối hoặc có lại
  - router tự khởi động lại
  - CPU hoặc nhiệt độ cao
  - WAN rớt
  - thiết bị không phản hồi
  - firmware bo mạch cũ hơn RouterOS
  - NAS: ổ hỏng hoặc sắp hỏng, mất ổ, RAID suy giảm/hỏng, volume sắp đầy, NAS nóng, ổ nóng, quạt hoặc nguồn lỗi
  - AP: AP trong cụm rớt hoặc khởi động lại, AP quá đông client, sóng nghẽn, CPU AP cao
- Mỗi khách có thể có **nhóm Telegram riêng**.
- **Chế độ bảo trì**: tạm tắt cảnh báo khi đang sửa ở chỗ khách. Hết giờ mà router vẫn rớt thì nhắn bù.
- **Bản tin sáng**: tổng hợp sự cố 24 giờ qua.
- Giao diện tiếng Việt, xem tốt trên điện thoại, có nền tối.
- Một container duy nhất, chỉ dùng thư viện chuẩn của Python, dữ liệu trong một file SQLite. Chạy được trên amd64, arm64, armv7.

## Cài đặt

### 1. Chạy container

Tạo một thư mục, đặt file `compose.yaml` của repo này vào, rồi tạo file `.env` cạnh nó:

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

Chạy:

```bash
docker compose up -d
```

Mở `http://IP-máy-chủ:8080`.

Muốn xem thử giao diện với router giả trước:

```bash
docker run --rm -p 8080:8080 -e ROSPATROL_DEMO=1 ghcr.io/qvtek/rospatrol:latest
```

### 2. Chuẩn bị từng router

Trên mỗi router (WinBox → New Terminal), tạo user chỉ đọc, chỉ cho máy chạy RosPatrol đăng nhập. Thay `IP_MAY_CHU` và mật khẩu:

```
/user group add name=monitor policy=api,read,test
/user add name=rospatrol group=monitor password=MAT_KHAU address=IP_MAY_CHU/32
```

- Quyền `test` để router chạy được lệnh ping thiết bị.
- API (cổng 8728) phải bật và máy chủ phải tới được cổng đó. Xem bằng `/ip service print where name=api`:
  - Cột address trống nghĩa là mọi IP đều gọi được.
  - Có IP trong cột address thì thêm IP máy chủ vào, giữ nguyên IP cũ:
    `/ip service set api address=IP_CU,IP_MAY_CHU/32`
- Router có firewall chặn chain input thì thêm rule cho phép **đặt trên** các rule drop:

```
/ip firewall filter add chain=input protocol=tcp dst-port=8728 src-address=IP_MAY_CHU action=accept comment="RosPatrol" place-before=0
```

Kiểm tra từ máy chủ: `nc -zv -w 3 IP_ROUTER 8728`. Báo `succeeded` là được.

### 3. Thêm router trên web

Bấm **+ Thêm thiết bị → Router MikroTik**, nhập tên và IP của router. Để trống User/Mật khẩu thì app dùng `ROUTER_USER` / `ROUTER_PASS`. Bấm **Thử kết nối** trước khi lưu.

Router ở mạng khác (nhà khách, chi nhánh) thì dùng phần **Router ở xa (WireGuard)** bên dưới.

## Router ở xa qua WireGuard

Router nằm sau modem nhà mạng, IP động, không mở cổng được. Cách làm là cho nó tự quay về một **router trung tâm**, là router MikroTik có WireGuard server và đi được tới máy chạy RosPatrol. RosPatrol đi ngược qua đường hầm đó để đọc router.

1. Tab **Cài đặt** → **Đường hầm WireGuard**, điền một lần:
   - public key của interface WireGuard trên router trung tâm (`/interface wireguard print`)
   - IP công cộng hoặc DDNS của router trung tâm
   - dải đường hầm, mặc định `10.11.12.0/24`
   - IP máy chạy RosPatrol
2. **+ Thêm thiết bị → Router MikroTik** → chọn **Router ở xa (WireGuard)**, nhập tên và khách → **Tạo lệnh**. App tự làm mấy việc sau:
   - chọn IP đường hầm còn trống
   - tạo cặp khoá WireGuard cho router đó
   - tạo user API chỉ đọc với mật khẩu riêng
   - đưa ra 2 đoạn lệnh
3. Dán đoạn 1 vào Terminal của router ở xa, đoạn 2 vào Terminal của router trung tâm. Bấm **Kiểm tra kết nối**.

Lệnh viết để dán lại nhiều lần cũng không sao: thứ gì đã có thì sửa, chưa có thì tạo. Danh sách IP được phép gọi API trên router (nếu đã có) được giữ nguyên, chỉ thêm IP máy giám sát. Rule firewall được đặt trên cùng để không nằm sau rule drop.

Khoá riêng của router chỉ hiện một lần, app không lưu. Lỡ mất thì mở router → **Lệnh WireGuard** để tạo khoá mới, rồi dán lại cả 2 đoạn.

Router trung tâm không được NAT (masquerade) gói tin đi vào đường hầm. Router ở xa phải thấy đúng IP máy chạy RosPatrol thì user API mới cho đăng nhập.

## Router tự gửi số liệu về

Dùng khi router khách nằm sau NAT nhà mạng, không mở được cổng, mà cũng không muốn dựng WireGuard. Router chạy một script theo lịch, đọc số liệu rồi gửi về RosPatrol qua HTTPS. RosPatrol phải mở ra Internet (sau reverse proxy có HTTPS).

1. Tab **Cài đặt** → **Router tự gửi số liệu về**: điền địa chỉ RosPatrol nhìn từ Internet (vd `https://ros.example.com`).
2. **+ Thêm thiết bị → Router MikroTik** → chọn **Ở xa: tự gửi về**, nhập tên, khách, cổng WAN (vd `pppoe-out1`; để trống thì script tự dò) → **Tạo lệnh**.
3. Dán đoạn lệnh vào Terminal router khách. Lệnh tạo script `rospatrol-push` và lịch chạy mỗi `POLL_INTERVAL` giây, chạy luôn một lần.

Mỗi router có một mã riêng nằm trong đường dẫn gửi về. Lỡ lộ mã thì mở router → **Lệnh tự gửi** để tạo mã mới rồi dán lại. Quá 2,5 chu kỳ không nhận được gói nào thì tính là một lần đọc lỗi, như router đọc qua API.

So với đọc qua API thì thiếu bảng cổng mạng và Netwatch. Ping thiết bị vẫn có (router ping ở lần chạy sau rồi gửi kết quả về), nhưng chỉ biết có phản hồi hay không, không có độ trễ.

## Tài khoản xem cho khách

Tab **Khách hàng** → **Tài khoản xem** → nhập tên đăng nhập → **Tạo tài khoản**. Mật khẩu để trống thì app tự tạo. Bấm **Chép** để gửi khách qua Zalo: link, tên đăng nhập, mật khẩu.

Khách đăng nhập chỉ thấy router và NAS của mình, kèm lịch sử và nhật ký. Không sửa được gì, không thấy địa chỉ IP quản trị, user API hay ghi chú nội bộ. Quản trị đăng nhập thì để trống ô tên đăng nhập (hoặc gõ `admin`). Cần đặt `ROSPATROL_PASSWORD` trước.

Thông tin công ty và KTV phụ trách điền ở tab **Cài đặt** → **Thông tin KTV hiện cho khách**. Khách sẽ thấy khung này ở đầu trang, bấm gọi hoặc nhắn Zalo được ngay.

## Cài lên điện thoại

Mở RosPatrol bằng Chrome trên Android → nút **Cài app** ở góc trên (hoặc menu ⋮ → **Thêm vào màn hình chính**). iPhone: Safari → Chia sẻ → **Thêm vào MH chính**. Cần mở qua HTTPS. Mở bằng icon thì không còn thanh địa chỉ, giống một app riêng. Khách có tài khoản xem cũng cài được.

## Thiết bị và đường WAN

Mở router → **Thiết bị & đường WAN** → **+ Thêm**:

- **Thiết bị trong mạng:** nhập IP camera, đầu ghi, AP… **Để trống Interface** để router tự tìm đường.
- **Đường Internet:** để địa chỉ 8.8.8.8.
  - Line PPPoE: điền Interface (`pppoe-out1`, `pppoe-out2`).
  - Line ether/DHCP trong dual-WAN: điền Routing table của line đó.

Mỗi chu kỳ router ping 3 gói. Mất hết 3 gói trong 2 lần liên tiếp thì báo. Mỗi thiết bị mất khoảng 1 giây (thiết bị rớt khoảng 3 giây). Router có nhiều thiết bị thì tăng `POLL_INTERVAL`.

## NAS

Bấm **+ Thêm thiết bị → NAS** ở trang Tổng quan, nhập IP và community SNMP rồi bấm **Thử kết nối**.

Bật SNMP trên Synology: **Control Panel → Terminal & SNMP → SNMP**, tick **SNMPv1, SNMPv2c**, đặt community riêng (đừng để `public`). Trong **Control Panel → Security → Firewall**, chỉ cho IP máy chạy RosPatrol vào UDP 161.

RosPatrol chỉ nói được SNMP v2c, vì v3 cần mã hoá AES/DES mà thư viện chuẩn của Python không có. Community v2c đi dạng chữ thường trên mạng, nên giới hạn bằng firewall như trên là đủ trong LAN. NAS ở xa thì đi qua VPN.

Synology đọc được thêm (MIB riêng `1.3.6.1.4.1.6574`): tình trạng và sức khoẻ từng ổ, bad sector, tuổi thọ SSD, RAID/Storage Pool, quạt, nguồn, có bản DSM mới hay không. Dung lượng volume lấy từ bảng RAID (số 64-bit), nên volume lớn hơn 8 TB vẫn đúng.

## AP Wi-Fi

Bấm **+ Thêm thiết bị → AP Wi-Fi**, nhập IP và community SNMP rồi bấm **Thử kết nối**.

- **Aruba Instant:** bật SNMP ở **Configuration → System → Show advanced → Monitoring** (hoặc SSH: `configure terminal`, `snmp-server community <tên>`, `exit`, `commit apply`). Nhập **VC IP** của cụm (đặt ở **Configuration → System → General → Virtual Controller IP**): Virtual Controller giữ số liệu của cả cụm, và VC IP luôn đi theo con đang làm VC nên AP nào chết cũng không mất. Nhập IP của một AP thường thì RosPatrol sẽ báo. Aruba Instant On không có SNMP.
- **Hãng khác:** bật SNMP v2c trong trang quản lý AP. Hiện đọc được uptime, CPU/RAM (nếu AP trả), băng thông cổng uplink. Số client, kênh, độ nghẽn cần MIB riêng: mở chi tiết AP, bấm **Xuất dữ liệu SNMP**, gửi file đó để thêm hãng.
- AP ở mạng khách (sau router MikroTik đã thêm vào RosPatrol): trong form AP mở mục **Tạo lệnh mở cổng trên router khách**, chọn router, nhập IP nội bộ của AP (VC IP). App điền sẵn Địa chỉ/Cổng (16161, 16162… cho mỗi AP) và sinh đoạn lệnh NAT để dán vào router khách. Router đi API-SSL thì chỉ address-list `RosPatrol` (DDNS nhà) vào được; router đi WireGuard thì đi qua đường hầm.

Ngưỡng cảnh báo: `AP_UTIL_ALERT` (độ nghẽn kênh của một radio, mặc định 80%) và `AP_CLIENT_ALERT` (số client trên một AP, mặc định 60, đặt 0 để tắt). Cả hai phải vượt 3 lần đọc liên tiếp mới báo.

## Thông báo

- **Telegram:**
  1. Tạo bot bằng @BotFather để lấy token.
  2. Nhắn cho bot một tin.
  3. Mở `https://api.telegram.org/bot<TOKEN>/getUpdates` để lấy `chat.id`.
  4. Muốn gửi vào nhóm riêng của khách: thêm bot vào nhóm, lấy Chat ID của nhóm (số âm), điền vào khách đó.
- **Gotify:** tạo **Application** trong Gotify rồi lấy token của nó. Không dùng token của Client.

Tab **Cài đặt** có nút gửi thử thông báo và xem trước bản tin sáng.

## Biến môi trường

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `ROSPATROL_PASSWORD` | trống | mật khẩu vào web; trống thì không hỏi (chỉ nên dùng trong LAN) |
| `ROUTER_USER` / `ROUTER_PASS` | | user API dùng chung cho mọi router |
| `POLL_INTERVAL` | 30 | giây giữa 2 lần đọc |
| `DOWN_AFTER` | 2 | số lần đọc lỗi liên tiếp mới báo mất kết nối |
| `CPU_ALERT` | 90 | ngưỡng CPU %, phải vượt 3 lần liên tiếp |
| `TEMP_ALERT` | 75 | ngưỡng nhiệt độ router °C |
| `NAS_TEMP_ALERT` | 70 | ngưỡng nhiệt độ NAS °C |
| `DISK_TEMP_ALERT` | 55 | ngưỡng nhiệt độ từng ổ cứng °C |
| `VOLUME_ALERT` | 90 | báo khi volume dùng quá bao nhiêu % |
| `DAILY_RETENTION_DAYS` | 1100 | số ngày giữ số liệu tổng hợp theo ngày (dùng cho báo cáo tháng) |
| `AP_UTIL_ALERT` | 80 | báo khi một radio của AP bận quá bao nhiêu % |
| `AP_CLIENT_ALERT` | 60 | báo khi một AP có quá bao nhiêu client; 0 = tắt |
| `RETENTION_DAYS` | 14 | số ngày giữ lịch sử |
| `DIGEST_TIME` | 08:00 | giờ gửi bản tin sáng; trống thì tắt |
| `TZ` | Asia/Ho_Chi_Minh | múi giờ |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | | kênh Telegram chung |
| `GOTIFY_URL` / `GOTIFY_TOKEN` | | kênh Gotify |
| `ROSPATROL_WIDGET_TOKEN` | trống | khoá cho widget Homepage (`/api/widget`); trống thì tắt |
| `ROSPATROL_SECRET` | trống | chuỗi bí mật dùng làm khoá mã hoá, thay cho file `secret.key` |
| `ROSPATROL_DEMO` | | đặt `1` để chạy với router giả |

## Widget cho Homepage

Đưa 3 số Đang chạy / Mất kết nối / Cảnh báo lên [Homepage](https://gethomepage.dev) bằng widget `customapi`. Đặt một chuỗi ngẫu nhiên vào `ROSPATROL_WIDGET_TOKEN` (vd. `openssl rand -hex 24`) rồi khởi động lại container. Endpoint chỉ trả về con số, không có tên thiết bị hay IP:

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

Số đếm giống ô tóm tắt trên Tổng quan: router + NAS + AP đang bật; Cảnh báo là thiết bị chưa rớt mà đang chập chờn, CPU/nhiệt cao, WAN rớt, thiết bị ping không phản hồi, hoặc NAS/AP có lỗi.

## Dữ liệu và bảo mật

- Dữ liệu nằm trong thư mục `/data` của container: `rospatrol.db` và `secret.key`. **Sao lưu cả hai.** Mật khẩu router được mã hoá bằng `secret.key`, mất file này thì phải nhập lại mật khẩu từng router.
- User trên router chỉ có quyền `api,read,test`. Lộ mật khẩu cũng không sửa được cấu hình router.
- Đặt mật khẩu vào web, và nên để app sau reverse proxy có HTTPS nếu mở ra ngoài LAN. Sai mật khẩu 5 lần thì app khoá đăng nhập 5 phút.

## Giấy phép

[AGPL-3.0](LICENSE). Dùng, sửa, chạy thoải mái. Ai sửa code rồi cho người khác dùng qua mạng thì phải công khai mã nguồn phần đã sửa.

---

## English summary

RosPatrol is a self-hosted web app that monitors a fleet of MikroTik RouterOS devices through the RouterOS API, with no agent or script on the routers. It shows resources, WAN traffic, interfaces, DHCP and Wi-Fi clients, pings devices and WAN lines from each router, monitors NAS boxes over SNMP v2c (Synology disks, RAID and volumes in detail; generic Linux NAS for CPU, RAM, storage and traffic) and Wi-Fi access points (Aruba Instant clusters in full: per-AP radios, channel utilisation, SSIDs and clients; other vendors via standard MIBs), groups everything by customer, and sends alerts to Telegram or Gotify (down/up, reboot, high CPU/temperature, WAN down, device unreachable, outdated firmware, failing disk, degraded RAID, volume almost full), with maintenance windows and a daily digest. Single container, Python standard library only, SQLite storage, amd64/arm64/armv7. The UI is currently in Vietnamese.

Quick start: `docker run -p 8080:8080 -e ROSPATROL_DEMO=1 ghcr.io/qvtek/rospatrol:latest`
