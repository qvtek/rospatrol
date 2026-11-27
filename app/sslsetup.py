"""Thêm router ở xa qua API-SSL (cổng 8729): chỉ một đoạn lệnh dán vào router khách,
router nhà không phải đụng gì. Chạy được cả RouterOS v6 và v7."""
import re

from wireguard import _q

DEFAULT_SETTINGS = {
    "home_addr": "",   # IP công cộng hoặc DDNS của nơi đặt máy RosPatrol (router khách chỉ cho địa chỉ này vào)
}


def clean_settings(body):
    s = dict(DEFAULT_SETTINGS)
    v = str(body.get("home_addr") or "").strip()
    if v and not re.match(r"^[A-Za-z0-9.\-]+$", v):
        raise ValueError("IP/DDNS nhà chỉ gồm chữ, số, dấu chấm, gạch ngang")
    s["home_addr"] = v
    return s


def missing_settings(s):
    return [] if s.get("home_addr") else ["IP công cộng hoặc DDNS nhà"]


def check_api_user(name):
    if name.lower() == "admin":
        raise ValueError("User API không được là admin: đoạn lệnh sẽ đổi mật khẩu và hạ quyền user này. "
                         "Đổi biến ROUTER_USER sang tên khác (vd rospatrol).")


def remote_script(s, router_name, api_user, api_pass):
    """Lệnh dán vào router khách. Dán lại nhiều lần vẫn được."""
    name = _q(router_name)
    home = s["home_addr"]
    return f"""# RosPatrol - dan vao Terminal cua router "{name}" (API-SSL, router nha khong can lam gi)
{{
:local cur [/ip service get api-ssl certificate]
:if (($cur = "none") || ([:len $cur] = 0)) do={{
  :if ([:len [/certificate find name="rospatrol-api"]] = 0) do={{
    /certificate add name="rospatrol-api" common-name="rospatrol-api" days-valid=3650 key-size=2048
    /certificate sign "rospatrol-api"
  }}
  :local n 0
  :do {{ :while ((![/certificate get "rospatrol-api" private-key]) && ($n < 60)) do={{ :delay 1s; :set n ($n + 1) }} }} on-error={{ :delay 5s }}
  /ip service set api-ssl certificate="rospatrol-api"
}}
/ip service set api-ssl disabled=no
:if ([:len [/user group find name="rospatrol"]] = 0) do={{
  /user group add name="rospatrol" policy=api,read,test comment="RosPatrol (chi doc)"
}}
:if ([:len [/user find name="{api_user}"]] = 0) do={{
  /user add name="{api_user}" group="rospatrol" password="{api_pass}" comment="RosPatrol"
}} else={{
  /user set [find name="{api_user}"] group="rospatrol" password="{api_pass}"
  :local ua [/user get [find name="{api_user}"] address]
  :if ([:len $ua] > 0) do={{ :put "CHU Y: user {api_user} chi cho dang nhap tu $ua. Xoa gioi han do (IP nha thay doi) thi RosPatrol moi vao duoc." }}
}}
/ip firewall address-list remove [find list="RosPatrol"]
/ip firewall address-list add list="RosPatrol" address={home} comment="RosPatrol: IP nha"
/ip firewall filter remove [find comment="RosPatrol"]
:local port [:tostr [/ip service get api-ssl port]]
:local drop [/ip firewall filter find chain=input action=drop disabled=no]
:if ([:len $drop] > 0) do={{
  /ip firewall filter add chain=input protocol=tcp dst-port=$port src-address-list="RosPatrol" action=accept comment="RosPatrol" place-before=[:pick $drop 0]
}}
:local only [/ip service get api-ssl address]
:if ([:len $only] > 0) do={{ :put "CHU Y: api-ssl dang chi cho $only vao. Xoa gioi han do hoac them IP nha, khong thi RosPatrol khong vao duoc." }}
:put ("RosPatrol: xong. API-SSL cong " . $port . ". Bam Kiem tra ket noi.")
}}"""
