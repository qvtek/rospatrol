"""Sinh khoá WireGuard và ráp lệnh RouterOS để đưa router ở xa về qua đường hầm.

Khoá WireGuard là Curve25519 (X25519, RFC 7748). Thư viện chuẩn Python không có sẵn,
nên cài đặt trực tiếp theo RFC (đã đối chiếu test vector trong RFC 7748 mục 5.2 và 6.1).
"""
import base64
import ipaddress
import os
import re
import unicodedata

_P = 2 ** 255 - 19
_A24 = 121665


def _x25519(k: bytes, u: bytes) -> bytes:
    kb = bytearray(k)
    kb[0] &= 248
    kb[31] &= 127
    kb[31] |= 64
    k_int = int.from_bytes(kb, "little")
    x1 = int.from_bytes(u, "little") & ((1 << 255) - 1)
    x2, z2, x3, z3 = 1, 0, x1, 1
    swap = 0
    for t in reversed(range(255)):
        kt = (k_int >> t) & 1
        swap ^= kt
        if swap:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = kt
        a = (x2 + z2) % _P
        aa = a * a % _P
        b = (x2 - z2) % _P
        bb = b * b % _P
        e = (aa - bb) % _P
        c = (x3 + z3) % _P
        d = (x3 - z3) % _P
        da = d * a % _P
        cb = c * b % _P
        x3 = (da + cb) ** 2 % _P
        z3 = x1 * (da - cb) ** 2 % _P
        x2 = aa * bb % _P
        z2 = e * (aa + _A24 * e) % _P
    if swap:
        x2, x3, z2, z3 = x3, x2, z3, z2
    return (x2 * pow(z2, _P - 2, _P) % _P).to_bytes(32, "little")


def public_from_private(priv: bytes) -> bytes:
    return _x25519(priv, (9).to_bytes(32, "little"))


def generate_keypair():
    """Trả về (private_b64, public_b64) dạng WireGuard/RouterOS dùng."""
    priv = bytearray(os.urandom(32))
    priv[0] &= 248
    priv[31] &= 127
    priv[31] |= 64
    pub = public_from_private(bytes(priv))
    return base64.b64encode(bytes(priv)).decode(), base64.b64encode(pub).decode()


def valid_key(s):
    try:
        return len(base64.b64decode(s, validate=True)) == 32
    except Exception:  # noqa: BLE001
        return False


# ---------------- cấu hình router trung tâm ----------------
DEFAULT_SETTINGS = {
    "hub_pubkey": "",          # public key interface WireGuard trên router trung tâm
    "hub_endpoint": "",        # IP công cộng hoặc DDNS của router trung tâm
    "hub_port": 51820,
    "hub_interface": "wg-server",
    "subnet": "10.11.12.0/24",
    "hub_ip": "10.11.12.1",    # IP của router trung tâm trong đường hầm
    "monitor_ip": "",          # IP máy chạy RosPatrol, như router ở xa nhìn thấy
    "pool_start": 101,
    "remote_interface": "wg-rospatrol",
}


def clean_settings(body):
    s = dict(DEFAULT_SETTINGS)
    for k in DEFAULT_SETTINGS:
        if k in body and body[k] not in (None, ""):
            s[k] = body[k]
    s["hub_pubkey"] = str(s["hub_pubkey"]).strip()
    if s["hub_pubkey"] and not valid_key(s["hub_pubkey"]):
        raise ValueError("Public key của router trung tâm không đúng dạng (44 ký tự, kết thúc bằng =)")
    s["hub_endpoint"] = str(s["hub_endpoint"]).strip()
    if s["hub_endpoint"] and not re.match(r"^[A-Za-z0-9.\-]+$", s["hub_endpoint"]):
        raise ValueError("Địa chỉ router trung tâm chỉ gồm chữ, số, dấu chấm, gạch ngang")
    s["hub_port"] = int(s["hub_port"])
    s["pool_start"] = int(s["pool_start"])
    for k in ("hub_interface", "remote_interface"):
        s[k] = str(s[k]).strip()
        if not re.match(r"^[A-Za-z0-9_.\-]{1,40}$", s[k]):
            raise ValueError(f"Tên interface '{s[k]}' không hợp lệ")
    try:
        net = ipaddress.ip_network(str(s["subnet"]).strip(), strict=False)
        hub = ipaddress.ip_address(str(s["hub_ip"]).strip())
        if s["monitor_ip"]:
            ipaddress.ip_address(str(s["monitor_ip"]).strip())
    except ValueError as e:
        raise ValueError(f"Địa chỉ IP không hợp lệ: {e}") from None
    if hub not in net:
        raise ValueError("IP router trung tâm phải nằm trong dải đường hầm")
    s["subnet"] = str(net)
    s["hub_ip"] = str(hub)
    s["monitor_ip"] = str(s["monitor_ip"]).strip()
    return s


def missing_settings(s):
    need = {"hub_pubkey": "public key router trung tâm", "hub_endpoint": "địa chỉ/DDNS router trung tâm",
            "monitor_ip": "IP máy chạy RosPatrol"}
    return [label for k, label in need.items() if not s.get(k)]


def next_free_ip(s, used_hosts):
    net = ipaddress.ip_network(s["subnet"])
    used = {str(h) for h in used_hosts} | {s["hub_ip"]}
    for i, ip in enumerate(net.hosts(), start=1):
        if i < s["pool_start"]:
            continue
        if str(ip) not in used:
            return str(ip)
    raise ValueError("Hết IP trống trong dải đường hầm")


def check_tunnel_ip(s, ip, used_hosts):
    net = ipaddress.ip_network(s["subnet"])
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        raise ValueError("IP đường hầm không hợp lệ") from None
    if addr not in net or addr in (net.network_address, net.broadcast_address):
        raise ValueError(f"IP đường hầm phải nằm trong {net}")
    if str(addr) == s["hub_ip"] or str(addr) in {str(h) for h in used_hosts}:
        raise ValueError(f"IP {addr} đã có router khác dùng")
    return str(addr)


def random_password(n=20):
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    return "".join(alphabet[b % len(alphabet)] for b in os.urandom(n))


def _q(s):
    """Chuỗi an toàn để đặt trong ngoặc kép của RouterOS: bỏ dấu tiếng Việt, bỏ ký tự đặc biệt."""
    s = str(s).replace("đ", "d").replace("Đ", "D")
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    s = s.encode("ascii", "ignore").decode()
    return re.sub(r'["\\$\r\n;{}\[\]]', "", s).strip()[:60]


def remote_listen_port(tunnel_ip):
    """Cổng nghe riêng cho đường hầm RosPatrol trên router ở xa, để không đụng cổng
    13231 mặc định mà đường hầm WireGuard có sẵn của khách thường dùng."""
    return 40000 + int(ipaddress.ip_address(tunnel_ip)) % 20000


def remote_script(s, router_name, tunnel_ip, priv_key, api_user, api_pass):
    """Lệnh dán vào router ở xa. Dán lại nhiều lần vẫn được (đã có thì sửa)."""
    net = ipaddress.ip_network(s["subnet"])
    wg = s["remote_interface"]
    mon = s["monitor_ip"]
    name = _q(router_name)
    return f"""# RosPatrol - dan vao Terminal cua router "{name}"
{{
:if ([:len [/interface wireguard find name="{wg}"]] = 0) do={{
  /interface wireguard add name="{wg}" listen-port={remote_listen_port(tunnel_ip)} private-key="{priv_key}" comment="RosPatrol"
}} else={{
  /interface wireguard set [find name="{wg}"] private-key="{priv_key}"
}}
/interface wireguard peers remove [find interface="{wg}"]
/interface wireguard peers add interface="{wg}" public-key="{s['hub_pubkey']}" endpoint-address={s['hub_endpoint']} endpoint-port={s['hub_port']} allowed-address={s['hub_ip']}/32,{mon}/32 persistent-keepalive=25s comment="RosPatrol"
/ip address remove [find interface="{wg}"]
/ip address add address={tunnel_ip}/{net.prefixlen} interface="{wg}" comment="RosPatrol"
/ip route remove [find comment="RosPatrol"]
/ip route add dst-address={mon}/32 gateway="{wg}" comment="RosPatrol"
:if ([:len [/user group find name="rospatrol"]] = 0) do={{
  /user group add name="rospatrol" policy=api,read,test comment="RosPatrol (chi doc)"
}}
:if ([:len [/user find name="{api_user}"]] = 0) do={{
  /user add name="{api_user}" group="rospatrol" password="{api_pass}" address={mon}/32 comment="RosPatrol"
}} else={{
  /user set [find name="{api_user}"] group="rospatrol" password="{api_pass}" address={mon}/32
}}
/ip service set api disabled=no
:local apiAddr [/ip service get api address]
:if ([:len $apiAddr] > 0) do={{
  :if ([:typeof [:find $apiAddr {mon}/32]] = "nil") do={{ /ip service set api address=($apiAddr, {mon}/32) }}
}}
/ip firewall filter remove [find comment="RosPatrol"]
:local fw [/ip firewall filter find dynamic=no]
:if ([:len $fw] > 0) do={{
  /ip firewall filter add chain=input in-interface="{wg}" src-address={mon} action=accept comment="RosPatrol" place-before=[:pick $fw 0]
}} else={{
  /ip firewall filter add chain=input in-interface="{wg}" src-address={mon} action=accept comment="RosPatrol"
}}
:put "RosPatrol: xong buoc 1. Dan tiep doan lenh thu 2 vao router trung tam."
}}"""


def hub_script(s, router_id, router_name, tunnel_ip, pub_key):
    """Lệnh dán vào router trung tâm (nơi có interface WireGuard server)."""
    tag = f"RosPatrol #{router_id} {_q(router_name)}"
    mon = s["monitor_ip"]
    net = s["subnet"]
    return f"""# RosPatrol - dan vao Terminal cua router TRUNG TAM
{{
/interface wireguard peers remove [find comment="{tag}"]
/interface wireguard peers add interface="{s['hub_interface']}" public-key="{pub_key}" allowed-address={tunnel_ip}/32 comment="{tag}"
:if ([:len [/ip firewall filter find chain=forward src-address={mon} dst-address={net} action=accept]] = 0) do={{
  :local fw [/ip firewall filter find dynamic=no]
  :if ([:len $fw] > 0) do={{
    /ip firewall filter add chain=forward src-address={mon} dst-address={net} action=accept comment="RosPatrol: may giam sat -> router xa" place-before=[:pick $fw 0]
  }} else={{
    /ip firewall filter add chain=forward src-address={mon} dst-address={net} action=accept comment="RosPatrol: may giam sat -> router xa"
  }}
}}
:put "RosPatrol: xong buoc 2. Cho khoang 30 giay roi bam Kiem tra."
}}"""
