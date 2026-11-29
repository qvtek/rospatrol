"""Chế độ router tự gửi số liệu về.

Dùng khi router khách không mở được cổng và không muốn dựng WireGuard: một script trên router
chạy theo lịch, đọc số liệu rồi /tool fetch POST về RosPatrol qua HTTPS. RosPatrol trả lại danh
sách thiết bị cần ping, script ping ở lần chạy sau và gửi kết quả kèm theo.

Thân gói tin là các dòng key=value (không cần mã hoá URL, identity có dấu cách hay & vẫn đúng).
Chạy được RouterOS v6.43+ và v7."""
import re
import secrets
import time
from urllib.parse import urlparse

from collector import parse_uptime

SCRIPT_NAME = "rospatrol-push"


def new_token():
    return secrets.token_hex(16)


def clean_settings(body):
    url = str(body.get("public_url") or "").strip().rstrip("/")
    if url and not re.match(r"^https?://[A-Za-z0-9.\-]+(:\d+)?(/[A-Za-z0-9._\-/]*)?$", url):
        raise ValueError("Địa chỉ RosPatrol không hợp lệ, vd https://ros.example.com")
    return {"public_url": url}


def missing_settings(s):
    return [] if s.get("public_url") else ["địa chỉ RosPatrol nhìn từ Internet"]


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def remote_script(public_url, token, wan, interval):
    """Đoạn lệnh dán vào Terminal router khách."""
    url = f"{public_url}/api/ingest/{token}"
    wan = re.sub(r"[^A-Za-z0-9._\-]", "", wan or "")
    https = urlparse(public_url).scheme == "https"
    src = r'''
:global rpTargets
:local url "@URL@"
:local wan "@WAN@"
:local b ""
:local r [/system resource get]
:set b ("cpu=" . ($r->"cpu-load") . "\ncpuc=" . ($r->"cpu-count") . "\nmemt=" . ($r->"total-memory") . "\nmemf=" . ($r->"free-memory"))
:set b ($b . "\nhddt=" . ($r->"total-hdd-space") . "\nhddf=" . ($r->"free-hdd-space") . "\nup=" . ($r->"uptime"))
:set b ($b . "\nver=" . ($r->"version") . "\nboard=" . ($r->"board-name") . "\narch=" . ($r->"architecture-name"))
:do { :local rb [[:parse ":return [/system routerboard get]"]]; :set b ($b . "\nserial=" . ($rb->"serial-number") . "\nfw=" . ($rb->"current-firmware") . "\nfwu=" . ($rb->"upgrade-firmware")) } on-error={}
:local t ""
:do { :set t [[:parse ":local t \"\"; :foreach h in=[/system health find where name~\"temperature\"] do={ :if (\$t = \"\") do={ :set t [/system health get \$h value] } }; :return \$t"]] } on-error={}
:if ([:len [:tostr $t]] = 0) do={ :do { :set t [[:parse ":return [/system health get temperature]"]] } on-error={} }
:if ([:len [:tostr $t]] = 0) do={ :do { :set t [[:parse ":return [/system health get cpu-temperature]"]] } on-error={} }
:set b ($b . "\ntemp=" . [:tostr $t])
:do { :set b ($b . "\npip=" . [/ip cloud get public-address] . "\ndns=" . [/ip cloud get dns-name]) } on-error={}
:do { :set b ($b . "\ndhcp=" . [:len [/ip dhcp-server lease find where status="bound"]]) } on-error={}
:local wc 0
:do { :set wc ($wc + [[:parse ":return [:len [/interface wireless registration-table find]]"]]) } on-error={}
:do { :set wc ($wc + [[:parse ":return [:len [/interface wifi registration-table find]]"]]) } on-error={}
:do { :set wc ($wc + [[:parse ":return [:len [/interface wifiwave2 registration-table find]]"]]) } on-error={}
:set b ($b . "\nwifi=" . $wc)
:if ($wan = "") do={ :do { :local g [:tostr [/ip route get [find where dst-address="0.0.0.0/0" active] immediate-gw]]; :local k [:find $g "%"]; :if ([:typeof $k] = "num") do={ :set wan [:pick $g ($k + 1) [:len $g]] } } on-error={} }
:if ($wan = "") do={ :do { :local g [:tostr [/ip route get [find where dst-address="0.0.0.0/0" active] gateway]]; :if ([:len [/interface find where name=$g]] > 0) do={ :set wan $g } } on-error={} }
:if ($wan = "") do={ :do { :local g [:tostr [/ip route get [find where dst-address="0.0.0.0/0" active] gateway-status]]; :local k [:find $g "via "]; :if ([:typeof $k] = "num") do={ :set g [:pick $g ($k + 4) [:len $g]]; :while ([:pick $g 0 1] = " ") do={ :set g [:pick $g 1 [:len $g]] }; :local e [:find $g " "]; :if ([:typeof $e] = "num") do={ :set g [:pick $g 0 $e] }; :set wan $g } } on-error={} }
:if ($wan != "") do={ :do { :local i [/interface find where name=$wan]; :set b ($b . "\nwan=" . $wan . "\nrx=" . [/interface get $i rx-byte] . "\ntx=" . [/interface get $i tx-byte] . "\nwanup=" . [/interface get $i running]) } on-error={} }
:local tr ""
:if ([:typeof $rpTargets] = "str") do={
  :local s $rpTargets
  :local p [:find $s ";"]
  :while ([:typeof $p] = "num") do={
    :local it [:pick $s 0 $p]
    :set s [:pick $s ($p + 1) [:len $s]]
    :local a [:find $it "|"]
    :local tid [:pick $it 0 $a]
    :set it [:pick $it ($a + 1) [:len $it]]
    :set a [:find $it "|"]
    :local addr [:pick $it 0 $a]
    :set it [:pick $it ($a + 1) [:len $it]]
    :set a [:find $it "|"]
    :local ifc [:pick $it 0 $a]
    :local tbl [:pick $it ($a + 1) [:len $it]]
    :local n 0
    :do {
      :if ($ifc != "") do={ :set n [/ping $addr count=3 interval=200ms interface=$ifc] } else={
        :if ($tbl != "") do={ :set n [/ping $addr count=3 interval=200ms routing-table=$tbl] } else={ :set n [/ping $addr count=3 interval=200ms] } }
    } on-error={ :set n 0 }
    :set tr ($tr . $tid . ":" . $n . ",")
    :set p [:find $s ";"]
  }
}
:set b ($b . "\nping=" . $tr . "\nid=" . [/system identity get name])
:do {
  :local res [/tool fetch url=$url http-method=post http-data=$b http-header-field="Content-Type: text/plain"@CERT@ output=user as-value]
  :if (($res->"status") = "finished") do={ :set rpTargets ($res->"data") }
} on-error={}
'''.replace("@URL@", url).replace("@WAN@", wan).replace("@CERT@", " check-certificate=no" if https else "")
    return (
        f"# RosPatrol push -> {public_url}\n"
        f"/system scheduler remove [find name={SCRIPT_NAME}]\n"
        f"/system script remove [find name={SCRIPT_NAME}]\n"
        f"/system script add name={SCRIPT_NAME} policy=ftp,read,write,policy,test source={{{src}}}\n"
        f"/system scheduler add name={SCRIPT_NAME} interval={int(interval)}s start-time=startup "
        f"policy=ftp,read,write,policy,test on-event=\"/system script run {SCRIPT_NAME}\"\n"
        f"/system script run {SCRIPT_NAME}\n"
    )


def targets_reply(targets):
    """Danh sách thiết bị gửi lại cho router: id|địa chỉ|interface|routing-table;"""
    clean = lambda v: re.sub(r"[|;\s]", "", str(v or ""))  # noqa: E731
    return "".join(f"{t['id']}|{clean(t['address'])}|{clean(t.get('interface'))}|{clean(t.get('routing_table'))};"
                   for t in targets)


_prev = {}


def forget(rid):
    _prev.pop(rid, None)


def parse(rid, body, now=None):
    """Thân gói tin → dict cùng dạng với collector.poll_router."""
    now = now or time.time()
    kv = {}
    for line in body.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()
    n = lambda k: _num(kv.get(k))  # noqa: E731
    memt, memf, hddt, hddf = n("memt"), n("memf"), n("hddt"), n("hddf")
    rx, tx = n("rx"), n("tx")
    rx_bps = tx_bps = None
    prev = _prev.get(rid)
    if prev and rx is not None and tx is not None and prev[1] is not None:
        dt = now - prev[0]
        if 0 < dt < 600 and rx >= prev[1] and tx >= prev[2]:
            rx_bps, tx_bps = (rx - prev[1]) * 8 / dt, (tx - prev[2]) * 8 / dt
    _prev[rid] = (now, rx, tx)
    targets = {}
    for part in (kv.get("ping") or "").split(","):
        if ":" in part:
            tid, cnt = part.split(":", 1)
            try:
                tid, cnt = int(tid), int(_num(cnt) or 0)
            except ValueError:
                continue
            targets[tid] = {"ok": cnt > 0, "rtt": None, "loss": round((3 - min(cnt, 3)) * 100 / 3, 1),
                            "error": None if cnt else "không phản hồi"}
    fw, fwu = kv.get("fw") or None, kv.get("fwu") or None
    wifi = n("wifi")
    return {
        "ok": True, "ts": now, "latency_ms": None, "pushed": True,
        "identity": kv.get("id"), "board": kv.get("board"), "model": kv.get("board"), "model_code": None,
        "serial": kv.get("serial") or None, "firmware": fw, "version": kv.get("ver"), "arch": kv.get("arch"),
        "uptime_s": parse_uptime(kv.get("up")), "cpu": n("cpu"), "cpu_count": int(n("cpuc") or 1),
        "mem_total": memt, "mem_used": memt - memf if memt and memf is not None else None,
        "hdd_total": hddt, "hdd_used": hddt - hddf if hddt and hddf is not None else None,
        "temp": n("temp"), "voltage": None,
        "wan_iface": kv.get("wan") or None,
        "wan_running": None if "wanup" not in kv else kv["wanup"] in ("true", "yes"),
        "rx_bps": rx_bps, "tx_bps": tx_bps,
        "public_ip": kv.get("pip") or None, "dns_name": kv.get("dns") or None,
        "dhcp_leases": int(n("dhcp")) if n("dhcp") is not None else None,
        "wifi_clients": int(wifi) if wifi else None,
        "fw_upgrade": fwu if fw and fwu and fw != fwu else None,
        "interfaces": [], "targets": targets, "netwatch": [],
    }
