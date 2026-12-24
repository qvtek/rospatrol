"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const S = {
  routers: [], nas: [], customers: [], info: {}, filter: "all", search: "", cust: "", open: null, openKind: "router",
  range: 24, tab: "routers",
  editing: null, editingCust: null, editingTarget: null, skew: 0, conn: "direct", wgRouterId: null,
};
const now = () => Date.now() / 1000 + S.skew;

// ---------------- định dạng ----------------
function fmtBps(v) {
  if (v == null) return "–";
  const u = ["bps", "Kbps", "Mbps", "Gbps"];
  let i = 0;
  while (v >= 1000 && i < u.length - 1) { v /= 1000; i++; }
  return (v >= 100 || i === 0 ? v.toFixed(0) : v.toFixed(1)) + " " + u[i];
}
function fmtBytes(v) {
  if (v == null) return "–";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return (v >= 100 ? v.toFixed(0) : v.toFixed(1)) + " " + u[i];
}
function fmtDur(s) {
  if (s == null) return "–";
  s = Math.max(0, Math.floor(s));
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  if (d) return `${d} ngày ${h} giờ`;
  if (h) return `${h} giờ ${m} phút`;
  if (m) return `${m} phút`;
  return `${s} giây`;
}
function fmtAgo(ts) {
  if (!ts) return "chưa";
  const s = now() - ts;
  if (s < 60) return "vừa xong";
  return fmtDur(s) + " trước";
}
const p2 = (n) => String(n).padStart(2, "0");
function fmtTime(ts, withDate = true) {
  const d = new Date(ts * 1000);
  const t = `${p2(d.getHours())}:${p2(d.getMinutes())}`;
  return withDate ? `${p2(d.getDate())}/${p2(d.getMonth() + 1)} ${t}` : t;
}
const pct = (a, b) => (a != null && b ? (a * 100) / b : null);
// % online: đúng 100 mới ghi "100%", còn lại cắt (không làm tròn lên) 1 số lẻ, dấu phẩy: 99,8%
// Dòng phụ dưới tên thiết bị: dòng 1 khách · địa điểm, dòng 2 "Kết nối: host:port (kiểu) · Identity/Tên máy/Cụm"
// (tài khoản chỉ xem không có host nên không hiện dòng 2)
function setSub(top, conn, extra) {
  const l1 = top.filter(Boolean).join(" · ");
  const l2 = conn ? ["Kết nối: " + conn, extra].filter(Boolean).join(" · ") : "";
  $("#dSub").innerHTML = esc(l1) + (l2 ? `<div class="sub2">${esc(l2)}</div>` : "");
}
const upPct = (v) => (v == null ? "–" : v >= 99.99995 ? "100%" : String(Math.floor(v * 10) / 10).replace(".", ",") + "%");
const fmtMs = (v) => (v == null ? "–" : v < 10 ? v.toFixed(1) + " ms" : Math.round(v) + " ms");
const inMaint = (r) => (r.maint_until || 0) > now();
const custName = (id) => S.customers.find((c) => c.id === id)?.name;
const isNas = (x) => x?._kind === "nas";          // NAS hoặc AP (thiết bị SNMP, chung API /api/nas)
const isAp = (x) => isNas(x) && x.kind === "ap";
const isViewer = () => S.info.role === "viewer";
const isTech = () => S.info.role === "tech";
const items = () => [...S.routers, ...S.nas];
function fmtSize(b) {
  if (b == null) return "–";
  const u = ["B", "KB", "MB", "GB", "TB", "PB"];
  let i = 0;
  while (b >= 1000 && i < u.length - 1) { b /= 1000; i++; }
  return (b >= 100 || i === 0 ? b.toFixed(0) : b.toFixed(1)) + " " + u[i];
}

// ---------------- API ----------------
async function api(method, url, body) {
  const headers = { "X-RosPatrol": "1" };
  if (body) headers["Content-Type"] = "application/json";
  const r = await fetch(url, { method, headers, body: body ? JSON.stringify(body) : undefined, credentials: "same-origin" });
  if (r.status === 401 && url !== "/api/login") { showLogin(); throw new Error("cần đăng nhập"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `lỗi ${r.status}`);
  return data;
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.add("hidden"), 2600);
}

// ---------------- trạng thái ----------------
function problems(r) {
  const st = r.state || {};
  const out = [];
  if (isNas(r)) {
    if (st.status === "down") out.push("down");
    if (st.status === "warn") out.push("flap");
    if (st.status === "online") for (const f of st.flags || []) out.push(f.level);
    return out;
  }
  if (st.status === "down") out.push("down");
  if (st.status === "warn") out.push("flap");
  if (st.cpu_alerted) out.push("cpu");
  if (st.temp_alerted) out.push("temp");
  if (st.wan_ok === false) out.push("wan");
  if (r.targets_down) out.push("target");
  return out;
}
function statusInfo(r) {
  const st = r.state || {};
  switch (st.status) {
    case "online": return { cls: "online", text: "Đang chạy" };
    case "down": return { cls: "down", text: "Mất kết nối · " + fmtDur(now() - (st.down_since || st.last_try)) };
    case "warn": return { cls: "warn", text: "Chập chờn" };
    case "disabled": return { cls: "disabled", text: "Tạm tắt" };
    default: return { cls: "unknown", text: "Đang chờ" };
  }
}
const ORDER = { down: 0, warn: 1, online: 2, unknown: 3, disabled: 4 };
function sortRouters(list) {
  return [...list].sort((a, b) => {
    const pa = problems(a).length ? 0 : 1, pb = problems(b).length ? 0 : 1;
    return (ORDER[a.state?.status] ?? 5) - (ORDER[b.state?.status] ?? 5) || pa - pb || a.name.localeCompare(b.name, "vi");
  });
}

// ---------------- tổng quan ----------------
function renderSummary() {
  const rs = items().filter((r) => r.enabled);
  const nNas = S.nas.filter((n) => n.enabled).length;
  const kinds = countLabel(rs);
  const on = rs.filter((r) => r.state?.status === "online").length;
  const down = rs.filter((r) => r.state?.status === "down").length;
  const warn = rs.filter((r) => problems(r).length && r.state?.status !== "down").length;
  const tDown = rs.reduce((a, r) => a + (r.state?.status === "online" ? r.targets_down || 0 : 0), 0);
  $("#summary").innerHTML = `
    <div class="stat" data-f="all"><div class="v">${rs.length}</div><div class="l">${nNas ? kinds : "Router đang giám sát"}</div></div>
    <div class="stat ok" data-f="all"><div class="v">${on}</div><div class="l">Đang chạy</div></div>
    <div class="stat ${down ? "bad" : ""}" data-f="bad"><div class="v">${down}</div><div class="l">Mất kết nối</div></div>
    <div class="stat ${warn ? "warn" : ""}" data-f="bad"><div class="v">${warn}</div><div class="l">Cảnh báo${tDown ? ` · ${tDown} thiết bị rớt` : ""}</div></div>`;
}

function meter(label, value, max, unit, hi, crit) {
  const p = value == null ? 0 : Math.min(100, (value * 100) / max);
  const cls = value == null ? "" : value >= crit ? "crit" : value >= hi ? "hi" : "";
  return `<div class="m"><div class="ml">${label}</div>
    <div class="mv">${value == null ? "–" : Math.round(value) + unit}</div>
    <div class="bar"><i class="${cls}" style="width:${p}%"></i></div></div>`;
}

function cardHTML(r, showCust, hideSite) {
  const st = r.state || {};
  const d = st.data || {};
  const si = statusInfo(r);
  const memP = pct(d.mem_used, d.mem_total);
  const stale = st.status === "down" ? " stale" : "";
  const sub = [showCust ? custName(r.customer_id) : null, hideSite ? null : r.site, d.model].filter(Boolean).join(" · ") || r.host;
  const tempHi = S.info.temp_alert || 75;
  const up24 = upPct(r.uptime_24h);
  const badges = [`<span class="badge kind">Router</span>`];
  if (inMaint(r)) badges.push(`<span class="badge maint">Bảo trì đến ${fmtTime(r.maint_until, false)}</span>`);
  if (!r.alerts && !isViewer()) badges.push(`<span class="badge">Tắt cảnh báo</span>`);
  if (r.targets_total) {
    const unk = st.status !== "online";
    const ok = r.targets_total - (r.targets_down || 0);
    badges.push(`<span class="badge ${!unk && r.targets_down ? "bad" : ""}">Thiết bị ${unk ? "?" : ok}/${r.targets_total}</span>`);
  }
  if (r.via === "wireguard") badges.push(`<span class="badge">WireGuard</span>`);
  if (r.via === "ssl") badges.push(`<span class="badge">API-SSL</span>`);
  if (r.via === "push") badges.push(`<span class="badge">Tự gửi về</span>`);
  if (d.fw_upgrade) badges.push(`<span class="badge warn">Firmware cũ</span>`);
  if (r.password_error) badges.push(`<span class="badge bad">Lỗi giải mã mật khẩu</span>`);
  return `<article class="card s-${si.cls}" data-id="${r.id}" data-kind="router">
    <div class="c-head">
      <div class="grow"><div class="c-name">${esc(r.name)}</div><div class="c-sub">${esc(sub)}</div></div>
      <span class="pill p-${si.cls}">${esc(si.text)}</span>
    </div>
    ${badges.length ? `<div class="badges">${badges.join("")}</div>` : ""}
    ${st.status === "down" || st.status === "warn" ? `<div class="c-err">${esc(st.error || "")}${r.conn_type === "wireguard" && !st.last_seen ? "<br>Chưa kết nối được lần nào. Đã dán đủ 2 đoạn lệnh WireGuard chưa?" : ""}${r.conn_type === "ssl" && !st.last_seen ? "<br>Chưa kết nối được lần nào. Đã dán lệnh API-SSL vào router chưa?" : ""}</div>` : ""}
    <div class="c-metrics${stale}">
      ${meter("CPU", d.cpu, 100, "%", 70, S.info.cpu_alert || 90)}
      ${meter("RAM", memP, 100, "%", 80, 92)}
      ${meter("Nhiệt độ", d.temp, 100, "°C", tempHi - 10, tempHi)}
    </div>
    <div class="c-traffic${stale}">
      <span class="dn">↓ ${fmtBps(d.rx_bps)}</span><span class="up">↑ ${fmtBps(d.tx_bps)}</span>
      ${d.wan_running === false ? `<span class="wan-bad">WAN rớt</span>` : ""}
    </div>
    <div class="c-foot">
      <span>Uptime <b>${fmtDur(d.uptime_s)}</b></span>
      <span>DHCP <b>${d.dhcp_leases ?? "–"}</b></span>
      ${d.wifi_clients != null ? `<span>Wi-Fi <b>${d.wifi_clients}</b></span>` : ""}
      <span>24h <b>${up24}</b></span>
      ${d.version ? `<span>v${esc(String(d.version).replace(/\s*\(.*\)/, ""))}</span>` : ""}
    </div>
  </article>`;
}

function nasCardHTML(n, showCust, hideSite) {
  const st = n.state || {};
  const d = st.data || {};
  const si = statusInfo(n);
  const memP = pct(d.mem_used, d.mem_total);
  const stale = st.status === "down" ? " stale" : "";
  const sub = [showCust ? custName(n.customer_id) : null, hideSite ? null : n.site, d.model || "NAS"].filter(Boolean).join(" · ");
  const up24 = upPct(n.uptime_24h);
  const badges = [`<span class="badge kind">NAS</span>`];
  if (inMaint(n)) badges.push(`<span class="badge maint">Bảo trì đến ${fmtTime(n.maint_until, false)}</span>`);
  if (!n.alerts && !isViewer()) badges.push(`<span class="badge">Tắt cảnh báo</span>`);
  const flags = st.status === "online" ? st.flags || [] : [];
  const raidBad = flags.filter((f) => /^(Storage Pool|Volume|Pool|RAID)/i.test(f.text) && f.level === "down").length;
  const diskBad = flags.filter((f) => f.text.startsWith("Ổ ") || f.text.startsWith("Không thấy ổ")).length;
  if (raidBad) badges.push(`<span class="badge bad">RAID lỗi</span>`);
  if (diskBad) badges.push(`<span class="badge ${flags.some((f) => f.level === "down" && f.text.startsWith("Ổ")) ? "bad" : "warn"}">${diskBad} ổ cần xem</span>`);
  if (d.upgrade) badges.push(`<span class="badge">Có bản DSM mới</span>`);
  const disks = d.disks || [];
  const vols = (d.volumes || []).slice(0, 2);
  const va = S.info.vol_alert || 90;
  const volHTML = vols.map((v) => {
    const p = (v.used * 100) / v.total;
    return `<div class="vol"><div class="vl"><span>${esc(v.name)}</span><span><b>${Math.round(p)}%</b> · ${fmtSize(v.used)} / ${fmtSize(v.total)}</span></div>
      <div class="bar"><i class="${p >= va ? "crit" : p >= va - 10 ? "hi" : ""}" style="width:${Math.min(100, p)}%"></i></div></div>`;
  }).join("");
  const other = flags.filter((f) => !f.text.startsWith("Ổ ") && !/sắp đầy/.test(f.text));
  return `<article class="card s-${si.cls}" data-id="${n.id}" data-kind="nas">
    <div class="c-head">
      <div class="grow"><div class="c-name">${esc(n.name)}</div><div class="c-sub">${esc(sub)}</div></div>
      <span class="pill p-${si.cls}">${esc(si.text)}</span>
    </div>
    <div class="badges">${badges.join("")}</div>
    ${st.status === "down" || st.status === "warn" ? `<div class="c-err">${esc(st.error || "")}${!st.last_seen ? "<br>Chưa đọc được lần nào. Đã bật SNMP v2c trên NAS và đúng community chưa?" : ""}</div>` : ""}
    ${other.length ? `<div class="c-err">${other.slice(0, 2).map((f) => esc(f.text)).join("<br>")}</div>` : ""}
    <div class="c-metrics${stale}">
      ${meter("CPU", d.cpu, 100, "%", 70, 90)}
      ${meter("RAM", memP, 100, "%", 80, 92)}
      ${meter("Nhiệt độ", d.temp, 80, "°C", (S.info.nas_temp_alert || 70) - 8, S.info.nas_temp_alert || 70)}
    </div>
    ${volHTML ? `<div class="vols${stale}">${volHTML}</div>` : ""}
    <div class="c-traffic${stale}">
      <span class="dn">↓ ${fmtBps(d.rx_bps)}</span><span class="up">↑ ${fmtBps(d.tx_bps)}</span>
    </div>
    <div class="c-foot">
      <span>Uptime <b>${fmtDur(d.uptime_s)}</b></span>
      ${disks.length ? `<span>Ổ <b>${disks.length - diskBad}/${disks.length}</b> tốt</span>` : ""}
      <span>24h <b>${up24}</b></span>
      ${d.os ? `<span>${esc(String(d.os).replace(/-\d+.*$/, ""))}</span>` : ""}
    </div>
  </article>`;
}
const anyCard = (x, showCust, hideSite) => (isAp(x) ? apCardHTML(x, showCust, hideSite) : isNas(x) ? nasCardHTML(x, showCust, hideSite) : cardHTML(x, showCust, hideSite));

// ---------------- thẻ AP Wi-Fi ----------------
// "6.5.4.24-6.5.4.24_84938" → "6.5.4.24" (Aruba lặp số bản và gắn số build)
function apVer(v) {
  const s = String(v || "").trim();
  const m = s.match(/^(\d+(?:\.\d+)+)/);   // Aruba: "8.10.0.24-8.10.0.24_97188 LSR" → "8.10.0.24"
  return m ? m[1] : s.replace(/_\d+$/, "");
}
function apCardHTML(n, showCust, hideSite) {
  const st = n.state || {};
  const d = st.data || {};
  const si = statusInfo(n);
  const stale = st.status === "down" ? " stale" : "";
  const sub = [showCust ? custName(n.customer_id) : null, hideSite ? null : n.site, d.vendor_name || "AP Wi-Fi",
    d.cluster_name && d.aps_total > 1 ? null : d.model].filter(Boolean).join(" · ");
  const up24 = upPct(n.uptime_24h);
  const badges = [`<span class="badge kind">AP</span>`];
  if (d.aps_total > 1) badges.push(`<span class="badge">Cụm ${d.aps_total} AP</span>`);
  if (d.aps_total && d.aps_up < d.aps_total) badges.push(`<span class="badge bad">${d.aps_total - d.aps_up} AP rớt</span>`);
  if (inMaint(n)) badges.push(`<span class="badge maint">Bảo trì đến ${fmtTime(n.maint_until, false)}</span>`);
  if (!n.alerts && !isViewer()) badges.push(`<span class="badge">Tắt cảnh báo</span>`);
  const flags = st.status === "online" ? (st.flags || []).filter((f) => !/ rớt\.$|Không thấy AP/.test(f.text)) : [];
  const ua = S.info.ap_util_alert || 80;
  return `<article class="card s-${si.cls}" data-id="${n.id}" data-kind="nas">
    <div class="c-head">
      <div class="grow"><div class="c-name">${esc(n.name)}</div><div class="c-sub">${esc(sub)}</div></div>
      <span class="pill p-${si.cls}">${esc(si.text)}</span>
    </div>
    <div class="badges">${badges.join("")}</div>
    ${st.status === "down" || st.status === "warn" ? `<div class="c-err">${esc(st.error || "")}${!st.last_seen ? "<br>Chưa đọc được lần nào. Đã bật SNMP v2c trên AP và đúng community chưa?" : ""}</div>` : ""}
    ${flags.length ? `<div class="c-err">${flags.slice(0, 2).map((f) => esc(f.text)).join("<br>")}</div>` : ""}
    ${d.clients == null ? "" : `<div class="ap-clients${stale}">
      <div class="big">${d.clients}<small>client</small></div>
    </div>`}
    <div class="c-metrics${stale}">
      ${meter("CPU", d.cpu, 100, "%", 70, 90)}
      ${meter("RAM", d.mem_pct, 100, "%", 80, 92)}
      ${d.util != null ? meter("Nghẽn kênh", d.util, 100, "%", ua - 15, ua) : ""}
    </div>
    <div class="c-traffic${stale}">
      <span class="dn">↓ ${fmtBps(d.rx_bps)}</span><span class="up">↑ ${fmtBps(d.tx_bps)}</span>
    </div>
    <div class="c-foot">
      <span>Uptime <b>${fmtDur(d.uptime_s)}</b></span>
      ${d.aps_total ? `<span>AP <b>${d.aps_up}/${d.aps_total}</b></span>` : ""}
      <span>24h <b>${up24}</b></span>
      ${d.os ? `<span>${esc(apVer(d.os))}</span>` : ""}
    </div>
  </article>`;
}

function filteredRouters() {
  const q = S.search.trim().toLowerCase();
  let list = items();
  if (S.cust) list = list.filter((r) => String(r.customer_id || "none") === S.cust);
  if (S.filter === "bad") list = list.filter((r) => r.enabled && problems(r).length);
  if (q) list = list.filter((r) => [r.name, r.site, r.host, custName(r.customer_id), r.state?.data?.identity, r.state?.data?.public_ip, r.state?.data?.model, isAp(r) ? "ap wifi " + (r.state?.data?.vendor_name || "") : isNas(r) ? "nas" : ""]
    .some((x) => String(x || "").toLowerCase().includes(q)));
  return list;
}

function renderGroups() {
  const list = filteredRouters();
  const grouped = S.customers.length > 0 && !S.cust;
  let html = "";
  if (!grouped) {
    html = `<div class="grid">${sortRouters(list).map((r) => anyCard(r, !S.cust)).join("")}</div>`;
  } else {
    const groups = new Map();
    for (const r of list) {
      const k = r.customer_id || 0;
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(r);
    }
    const keys = [...groups.keys()].sort((a, b) => {
      const ba = groups.get(a).some((r) => problems(r).length && r.enabled) ? 0 : 1;
      const bb = groups.get(b).some((r) => problems(r).length && r.enabled) ? 0 : 1;
      if (!a) return 1;
      if (!b) return -1;
      return ba - bb || (custName(a) || "").localeCompare(custName(b) || "", "vi");
    });
    for (const k of keys) {
      const rs = groups.get(k);
      const c = S.customers.find((x) => x.id === k);
      const down = rs.filter((r) => r.enabled && r.state?.status === "down").length;
      const bad = rs.filter((r) => r.enabled && problems(r).length && r.state?.status !== "down").length;
      // địa chỉ của khách: các địa điểm khác nhau của thiết bị trong nhóm, nhiều nhất lên trước
      const sites = new Map();
      for (const r of rs) if (r.site) sites.set(r.site, (sites.get(r.site) || 0) + 1);
      const siteList = [...sites.entries()].sort((a, b) => b[1] - a[1]).map(([x]) => x);
      const oneSite = siteList.length === 1 && rs.every((r) => !r.site || r.site === siteList[0]);
      const contact = c ? [c.contact, c.phone].filter(Boolean).join(" ") : "";
      const st = down ? `<span class="g-st bad">${down} mất kết nối</span>` : bad ? `<span class="g-st warn">${bad} cảnh báo</span>`
        : rs.some((r) => r.enabled && r.state?.status === "online") ? `<span class="g-st ok">Ổn</span>` : "";
      html += `<section class="group box ${down ? "g-bad" : bad ? "g-warn" : ""}" data-n="${rs.length}">
        <div class="g-head">
          <div class="g-title"><h3>${c ? esc(c.name) : "Chưa gán khách"}</h3>${st}</div>
          <div class="g-meta">
            ${siteList.length ? `<span class="g-addr">📍 ${esc(siteList.join(" · "))}</span>` : ""}
            ${contact ? `<span>☎ ${esc(contact)}</span>` : ""}
            <span>${countLabel(rs)}</span>
          </div>
        </div>
        <div class="grid">${sortGroup(rs).map((r) => anyCard(r, false, oneSite)).join("")}</div></section>`;
    }
  }
  $("#groups").classList.toggle("flow", grouped);
  $("#groups").innerHTML = html;
  fitGroups();
  $("#empty").classList.toggle("hidden", items().length > 0);
}
// trong một khách: router → NAS → AP, cùng loại thì theo tên; vị trí thẻ cố định, không nhảy theo trạng thái
const KIND_ORDER = (r) => (isAp(r) ? 2 : isNas(r) ? 1 : 0);
function sortGroup(list) {
  return [...list].sort((a, b) => KIND_ORDER(a) - KIND_ORDER(b) || (a.enabled ? 0 : 1) - (b.enabled ? 0 : 1)
    || a.name.localeCompare(b.name, "vi"));
}
function countLabel(rs) {
  const a = rs.filter(isAp).length, n = rs.filter(isNas).length - a, r = rs.length - n - a;
  return [r ? `${r} router` : "", n ? `${n} NAS` : "", a ? `${a} AP` : ""].filter(Boolean).join(" · ");
}

// Mỗi nhóm khách chiếm đúng số cột bằng số router của nó (tối đa cả hàng),
// nhờ vậy các khách ít router nằm nối tiếp nhau trên cùng một hàng.
function fitGroups() {
  const box = $("#groups");
  if (!box.classList.contains("flow")) return;
  const tpl = getComputedStyle(box).gridTemplateColumns;
  if (!tpl || tpl === "none") return; // đang ẩn (tab khác): lần vẽ sau sẽ tính
  const cols = tpl.split(" ").filter(Boolean).length || 1;
  for (const g of box.querySelectorAll(".group")) {
    const n = Math.min(+g.dataset.n || 1, cols);
    g.style.gridColumn = n >= cols ? "1 / -1" : `span ${n}`;
    g.querySelector(".grid").style.gridTemplateColumns = `repeat(${n}, minmax(0, 1fr))`;
  }
}
addEventListener("resize", fitGroups);

function renderCustSelects() {
  const opts = S.customers.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("");
  for (const id of ["#custFilter", "#evCust"]) {
    const el = $(id), v = el.value;
    el.innerHTML = `<option value="">Tất cả khách</option>${opts}${id === "#custFilter" && S.customers.length ? `<option value="none">Chưa gán khách</option>` : ""}`;
    el.value = v;
  }
  $("#custFilter").classList.toggle("hidden", !S.customers.length);
}

async function loadOverview() {
  try {
    const d = await api("GET", "/api/overview");
    S.routers = d.routers.map((r) => ({ ...r, _kind: "router" }));
    S.nas = (d.nas || []).map((n) => ({ ...n, _kind: "nas" }));
    S.customers = d.customers;
    S.skew = d.now - Date.now() / 1000;
    renderCustSelects();
    renderSummary();
    renderGroups();
    if (S.tab === "customers") renderCustomers();
  } catch (e) { console.warn(e); }
}

// ---------------- khách hàng ----------------
function renderCustomers() {
  $("#custEmpty").classList.toggle("hidden", S.customers.length > 0);
  $("#custList").innerHTML = S.customers.map((c) => {
    const rs = items().filter((r) => r.customer_id === c.id && r.enabled);
    const on = rs.filter((r) => r.state?.status === "online").length;
    const down = rs.filter((r) => r.state?.status === "down").length;
    const maint = rs.some(inMaint);
    return `<article class="cust" data-id="${c.id}">
      <div class="c-head"><div class="grow"><div class="c-name">${esc(c.name)}</div>
        <div class="c-sub">${esc([c.contact, c.phone].filter(Boolean).join(" · ") || "Chưa có liên hệ")}</div></div>
        ${down ? `<span class="pill p-down">${down} rớt</span>` : rs.length ? `<span class="pill p-online">${on}/${rs.length} chạy</span>` : ""}
      </div>
      <div class="badges">
        <span class="badge">${c.router_count} router</span>${c.nas_count ? `<span class="badge">${c.nas_count} NAS</span>` : ""}${c.ap_count ? `<span class="badge">${c.ap_count} AP</span>` : ""}
        ${c.tg_chat ? `<span class="badge">Nhóm Telegram riêng</span>` : ""}
        ${maint ? `<span class="badge maint">Đang bảo trì</span>` : ""}
      </div>
      ${c.notes ? `<div class="muted small notes" style="margin-top:6px">${esc(c.notes)}</div>` : ""}
      <div class="row gap wrap" style="margin-top:10px">
        <button class="btn small" data-act="view">Xem thiết bị</button>
        <button class="btn small" data-act="maint">${maint ? "Tắt bảo trì" : "Bảo trì 2 giờ"}</button>
        <button class="btn small" data-act="work">Công việc</button>
        <button class="btn small" data-act="report">Báo cáo tháng</button>
        <button class="btn small admin-only" data-act="viewers">Tài khoản xem</button>
        <button class="btn small ghost admin-only" data-act="edit">Sửa</button>
      </div>
    </article>`;
  }).join("");
}

$("#custList").onclick = async (e) => {
  const b = e.target.closest("button[data-act]");
  if (!b) return;
  const id = +b.closest(".cust").dataset.id;
  const c = S.customers.find((x) => x.id === id);
  if (b.dataset.act === "edit") openCustForm(c);
  if (b.dataset.act === "viewers") openViewers(c);
  if (b.dataset.act === "work") openWork(c);
  if (b.dataset.act === "report") window.open(`/report?customer=${id}`, "_blank");
  // lọc tạm theo khách: lần sau quay lại tab Tổng quan thì hiện lại tất cả thiết bị
  if (b.dataset.act === "view") { S.cust = String(id); $("#custFilter").value = S.cust; setTab("routers"); S.custTemp = true; renderGroups(); }
  if (b.dataset.act === "maint") {
    const on = items().some((r) => r.customer_id === id && inMaint(r));
    try {
      const r = await api("POST", `/api/customers/${id}/maintenance`, { minutes: on ? 0 : 120 });
      toast(on ? "Đã tắt bảo trì" : `Bảo trì ${r.routers} thiết bị tới ${fmtTime(r.maint_until, false)}`);
      loadOverview();
    } catch (err) { toast(err.message); }
  }
};

function openCustForm(c) {
  S.editingCust = c || null;
  const f = $("#custForm");
  f.reset();
  $("#cTitle").textContent = c ? `Sửa ${c.name}` : "Thêm khách hàng";
  $("#cDelete").classList.toggle("hidden", !c);
  $("#cTest").classList.toggle("hidden", !c?.tg_chat);
  $("#cResult").textContent = "";
  if (c) for (const k of ["name", "contact", "phone", "tg_chat", "notes"]) f.elements[k].value = c[k] || "";
  $("#custModal").classList.remove("hidden");
  setTimeout(() => f.elements.name.focus(), 30);
}
$("#addCustBtn").onclick = () => openCustForm();
$$("[data-cclose]").forEach((b) => b.onclick = () => $("#custModal").classList.add("hidden"));
$("#custForm").onsubmit = async (e) => {
  e.preventDefault();
  const f = e.target, o = {};
  for (const k of ["name", "contact", "phone", "tg_chat", "notes"]) o[k] = f.elements[k].value.trim();
  try {
    if (S.editingCust) await api("PUT", `/api/customers/${S.editingCust.id}`, o);
    else await api("POST", "/api/customers", o);
    $("#custModal").classList.add("hidden");
    toast("Đã lưu");
    loadOverview();
  } catch (err) { $("#cResult").className = "test-line bad"; $("#cResult").textContent = err.message; }
};
$("#cDelete").onclick = async () => {
  const c = S.editingCust;
  if (!c || !confirm(`Xoá khách "${c.name}"? Router của khách này vẫn giữ, chỉ bỏ gán khách.`)) return;
  await api("DELETE", `/api/customers/${c.id}`);
  $("#custModal").classList.add("hidden");
  loadOverview();
};
$("#cTest").onclick = async () => {
  const out = $("#cResult");
  try {
    const r = await api("POST", "/api/notify-test", { customer_id: S.editingCust.id });
    out.className = "test-line ok";
    out.textContent = Object.entries(r).map(([k, v]) => `${k}: ${v}`).join(" · ");
  } catch (err) { out.className = "test-line bad"; out.textContent = err.message; }
};

// ---------------- biểu đồ ----------------
const RANGES = [[1, "1 giờ"], [6, "6 giờ"], [24, "24 giờ"], [168, "7 ngày"], [336, "14 ngày"]];
const cssVar = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const fmtPct = (v) => (v < 10 && v % 1 ? v.toFixed(1) : Math.round(v)) + "%";
const fmtDeg = (v) => Math.round(v) + "°C";

function historyPanelHTML(blocks) {
  const ranges = RANGES.filter(([h]) => h <= (S.info.retention_days || 14) * 24)
    .map(([h, l]) => `<button data-range="${h}" class="${S.range === h ? "on" : ""}">${l}</button>`).join("");
  return `<div class="panel" id="dCharts">
    <div class="panel-head"><h2 class="grow">Lịch sử</h2><div class="seg" id="rangeSeg">${ranges}</div></div>
    <div class="cblock">
      <div class="cb-head"><h3>Online</h3><span class="small" id="uSum"></span></div>
      <div class="uchart" id="cUp"></div>
      <div class="incidents small" id="uInc"></div>
    </div>
    ${blocks.map((b) => `<div class="cblock" id="w-${b.id}">
      <div class="cb-head"><h3>${b.title}</h3><div class="legend" id="lg-${b.id}"></div></div>
      <div class="chart${b.short ? " short" : ""}" id="c-${b.id}"></div>
      ${b.note ? `<div class="muted small cb-note">${b.note}</div>` : ""}</div>`).join("")}
  </div>`;
}

/* blocks: [{id, title, series:[{key,name,color,area,down}], fmt, yMax, thresholds, short, need}] */
function renderHistory(hist, blocks) {
  Charts.reset();
  const rows = hist.rows || [];
  const bucket = hist.bucket || 60;
  const t1 = now(), domain = [t1 - S.range * 3600, t1];
  Charts.uptime($("#cUp"), { rows, bucket, domain, summary: $("#uSum"), incidents: $("#uInc"), fmtDur });
  for (const b of blocks) {
    const has = rows.some((r) => b.series.some((s) => r[s.key] != null));
    const wrap = $("#w-" + b.id);
    if (b.optional && !has) { wrap.classList.add("hidden"); continue; }
    wrap.classList.remove("hidden");
    if (!has) {
      $("#c-" + b.id).innerHTML = `<p class="muted small chart-empty">Chưa có số liệu trong khoảng này.</p>`;
      $("#lg-" + b.id).textContent = "";
      continue;
    }
    Charts.line($("#c-" + b.id), { rows, bucket, domain, series: b.series, fmt: b.fmt, yMax: b.yMax,
      yMinMax: b.yMinMax, autoMin: b.autoMin, thresholds: b.thresholds, legend: $("#lg-" + b.id) });
  }
  const traffic = blocks.find((b) => b.id === "traffic");
  if (traffic) {
    const st = (k) => {
      const v = rows.map((r) => r[k]).filter((x) => x != null);
      return v.length ? { avg: v.reduce((a, x) => a + x, 0) / v.length, max: Math.max(...v) } : null;
    };
    const rx = st("rx"), tx = st("tx");
    const note = $("#w-traffic .cb-note");
    if (note) note.textContent = rx && tx
      ? `Trung bình ↓ ${fmtBps(rx.avg)} ↑ ${fmtBps(tx.avg)} · Cao nhất ↓ ${fmtBps(rx.max)} ↑ ${fmtBps(tx.max)}` : "";
  }
}

function routerBlocks() {
  return [
    { id: "traffic", title: "Băng thông WAN", fmt: fmtBps, yMinMax: 1000, note: " ", series: [
      { key: "rx", name: "Tải xuống", color: cssVar("--rx"), area: true },
      { key: "tx", name: "Tải lên", color: cssVar("--tx"), area: true, down: true }] },
    { id: "cpu", title: "CPU / RAM", fmt: fmtPct, yMax: 100, short: true,
      thresholds: [{ v: S.info.cpu_alert || 90, label: `Ngưỡng CPU ${S.info.cpu_alert || 90}%`, cls: "bad" }], series: [
      { key: "cpu", name: "CPU", color: cssVar("--s-cpu"), area: true },
      { key: "mem", name: "RAM", color: cssVar("--s-mem") }] },
    { id: "temp", title: "Nhiệt độ", fmt: fmtDeg, short: true, optional: true, autoMin: true,
      thresholds: [{ v: S.info.temp_alert || 75, label: `Ngưỡng ${S.info.temp_alert || 75}°C`, cls: "warn" }], series: [
      { key: "temp", name: "Nhiệt độ", color: cssVar("--s-temp") }] },
  ];
}

function nasBlocks() {
  const va = S.info.vol_alert || 90, nt = S.info.nas_temp_alert || 70, dt = S.info.disk_temp_alert || 55;
  return [
    { id: "traffic", title: "Băng thông mạng", fmt: fmtBps, yMinMax: 1000, note: " ", series: [
      { key: "rx", name: "Vào NAS", color: cssVar("--rx"), area: true },
      { key: "tx", name: "Ra khỏi NAS", color: cssVar("--tx"), area: true, down: true }] },
    { id: "cpu", title: "CPU / RAM", fmt: fmtPct, yMax: 100, short: true, series: [
      { key: "cpu", name: "CPU", color: cssVar("--s-cpu"), area: true },
      { key: "mem", name: "RAM", color: cssVar("--s-mem") }] },
    { id: "temp", title: "Nhiệt độ", fmt: fmtDeg, short: true, optional: true, autoMin: true,
      thresholds: [{ v: nt, label: `Ngưỡng NAS ${nt}°C`, cls: "warn" }, { v: dt, label: `Ngưỡng ổ ${dt}°C`, cls: "warn" }], series: [
      { key: "temp", name: "NAS", color: cssVar("--s-temp") },
      { key: "dtemp", name: "Ổ nóng nhất", color: cssVar("--s-dtemp") }] },
    { id: "vol", title: "Dung lượng đã dùng", fmt: fmtPct, yMax: 100, short: true, optional: true,
      thresholds: [{ v: va, label: `Báo đầy ${va}%`, cls: "bad" }], series: [
      { key: "vol", name: "Volume đầy nhất", color: cssVar("--rx"), area: true }] },
  ];
}

const fmtCount = (v) => String(Math.round(v));
const fmtDbm = (v) => "−" + Math.abs(Math.round(v)) + " dBm";
function apBlocks() {
  const ua = S.info.ap_util_alert || 80;
  return [
    { id: "clients", title: "Số client (cả cụm)", fmt: fmtCount, short: true, optional: true, series: [
      { key: "clients", name: "Trung bình", color: cssVar("--rx"), area: true },
      { key: "clients_max", name: "Cao nhất", color: cssVar("--s-mem") }] },
    { id: "traffic", title: "Băng thông Wi-Fi", fmt: fmtBps, yMinMax: 1000, note: " ", series: [
      { key: "rx", name: "Client tải xuống", color: cssVar("--rx"), area: true },
      { key: "tx", name: "Client tải lên", color: cssVar("--tx"), area: true, down: true }] },
    { id: "util", title: "Độ nghẽn kênh (radio bận nhất)", fmt: fmtPct, yMax: 100, short: true, optional: true,
      thresholds: [{ v: ua, label: `Báo nghẽn ${ua}%`, cls: "warn" }], series: [
      { key: "util", name: "Bận", color: cssVar("--tx"), area: true }] },
    { id: "cpu", title: "CPU / RAM (AP cao nhất)", fmt: fmtPct, yMax: 100, short: true, optional: true, series: [
      { key: "cpu", name: "CPU", color: cssVar("--s-cpu"), area: true },
      { key: "mem", name: "RAM", color: cssVar("--s-mem") }] },
  ];
}

// ---------------- chi tiết router / NAS ----------------
async function openDrawer(id, kind = "router") {
  S.open = id;
  S.openKind = kind;
  $("#drawer").classList.remove("hidden");
  $("#maintMenu").classList.add("hidden");
  // hiện ngay tên thiết bị đang có sẵn trong danh sách, khỏi màn hình trống trong lúc chờ tải
  const o = (kind === "nas" ? S.nas : S.routers).find((x) => x.id === id);
  $("#dBody").innerHTML = `<p class="muted">Đang tải…</p>`;
  $("#dTitle").textContent = o ? o.name : "";
  $("#dSub").textContent = o ? [custName(o.customer_id), o.site].filter(Boolean).join(" · ") : "";
  await refreshDrawer(true);
}
// nút ⤢: bảng chi tiết chiếm toàn màn hình (nhớ lựa chọn trên trình duyệt này)
function setDrawerFull(on) {
  $("#drawer").classList.toggle("full", on);
  const b = $("#dWide");
  b.textContent = on ? "⤡" : "⤢";
  b.title = on ? "Thu nhỏ lại" : "Xem toàn màn hình";
  try { localStorage.setItem("rp_drawer_full", on ? "1" : ""); } catch (e) { /* không lưu được thì thôi */ }
}
$("#dWide").onclick = () => setDrawerFull(!$("#drawer").classList.contains("full"));
try { setDrawerFull(localStorage.getItem("rp_drawer_full") === "1"); } catch (e) { setDrawerFull(false); }

function closeDrawer() { S.open = null; Charts.reset(); $("#drawer").classList.add("hidden"); }
const openObj = () => (S.openKind === "nas" ? S.nas : S.routers).find((r) => r.id === S.open);
const apiBase = () => (S.openKind === "nas" ? `/api/nas/${S.open}` : `/api/routers/${S.open}`);

function bindRange() {
  $$("#rangeSeg button").forEach((b) => b.onclick = () => {
    S.range = +b.dataset.range;
    $$("#rangeSeg button").forEach((x) => x.classList.toggle("on", x === b));
    refreshDrawer(false, true);
  });
}

function targetsHTML(r) {
  const st = r.state || {};
  const nw = st.data?.netwatch || [];
  const rows = (r.targets || []).map((t) => {
    const ts = t.state || {};
    const s = ts.status;
    const color = s === "online" ? "--ok" : s === "down" ? "--bad" : s === "warn" ? "--warn" : "--off";
    const label = s === "warn" && ts.loss >= 100 ? "Không phản hồi (lần 1)"
      : { online: "Phản hồi", down: "Không phản hồi", warn: "Mất gói", disabled: "Tạm tắt" }[s] || (st.status !== "online" ? "Không rõ" : "Đang chờ");
    const since = ts.since && (s === "online" || s === "down") ? ` · ${fmtDur(now() - ts.since)}` : "";
    return `<tr class="click" data-tid="${t.id}">
      <td><span class="st-dot" style="background:var(${color})"></span>${esc(t.name)}${t.kind === "wan" ? ` <span class="badge">WAN</span>` : ""}${t.alerts ? "" : ` <span class="muted small">(tắt báo)</span>`}</td>
      <td class="muted">${esc(t.address)}${t.interface ? " qua " + esc(t.interface) : ""}${t.routing_table ? " · " + esc(t.routing_table) : ""}</td>
      <td class="r">${s === "online" || s === "warn" ? fmtMs(ts.rtt) : "–"}</td>
      <td class="r">${ts.loss == null || st.status !== "online" ? "" : Math.round(ts.loss) + "%<span class=\"m-only\"> mất gói</span>"}</td>
      <td class="${s === "down" ? "bad-t" : "muted"}">${label}${since}${s === "down" && ts.error ? " · " + esc(ts.error) : ""}</td></tr>`;
  }).join("");
  const nwRows = nw.map((n) => `<tr>
      <td><span class="st-dot" style="background:var(${n.status === "up" ? "--ok" : n.status === "down" ? "--bad" : "--off"})"></span>${esc(n.comment || n.host)} <span class="badge">Netwatch</span></td>
      <td class="muted">${esc(n.host)}</td><td></td><td></td>
      <td class="muted">${n.status === "up" ? "Up" : n.status === "down" ? "Down" : "Không rõ"}${n.since ? " từ " + esc(n.since) : ""}</td></tr>`).join("");
  const body = rows || nwRows
    ? `<div class="tbl-wrap"><table><thead><tr><th>Tên</th><th>Địa chỉ</th><th class="r">Độ trễ</th><th class="r">Mất gói</th><th>Trạng thái</th></tr></thead><tbody>${rows}${nwRows}</tbody></table></div>`
    : `<p class="muted small">Chưa có. Thêm camera, đầu ghi, AP… để router ping mỗi chu kỳ và báo khi thiết bị rớt. Thêm "Đường Internet" để kiểm tra từng line WAN. Mục <b>Netwatch</b> đã cấu hình sẵn trên router cũng tự hiện ở đây.</p>`;
  if (isViewer() && !(rows || nwRows)) return "";
  return `<div class="panel"><div class="panel-head"><h2 class="grow">Thiết bị & đường WAN</h2>
    <button class="btn small admin-only" id="addTarget">+ Thêm</button></div>${body}</div>`;
}

async function refreshDrawer(full, chartsOnly) {
  if (!S.open) return;
  if (S.openKind === "nas" && (S.nas.find((x) => x.id === S.open)?.kind === "ap" || S.openRouter?.kind === "ap" && S.openRouter.id === S.open))
    return refreshAp(full, chartsOnly);
  if (S.openKind === "nas") return refreshNas(full, chartsOnly);
  const id = S.open;
  let r, hist;
  try {
    [r, hist] = await Promise.all([api("GET", `/api/routers/${id}`), api("GET", `/api/routers/${id}/history?hours=${S.range}`)]);
  } catch (e) {
    // lần tự làm mới bị lỗi: giữ nội dung cũ, chỉ báo lỗi khi mở lần đầu
    if (full || !$("#dCharts")) $("#dBody").innerHTML = `<p class="err">${esc(e.message)}</p>`;
    return;
  }
  if (S.open !== id || S.openKind !== "router") return;
  S.openRouter = r;
  if (full || !$("#dCharts")) {
    $("#dBody").innerHTML = `
      <div id="dTop"></div>
      <div id="dTargets"></div>
      ${historyPanelHTML(routerBlocks())}
      <div class="panel"><div class="panel-head"><h2>Cổng mạng</h2><span class="muted small" id="ifCount"></span></div>
        <div class="tbl-wrap" id="ifTable"></div></div>
      <div class="panel"><div class="panel-head"><h2>Sự kiện gần đây</h2></div><div class="events" id="dEvents"></div></div>`;
    bindRange();
  }
  renderHistory(hist, routerBlocks());
  if (chartsOnly) return;
  const st = r.state || {}, d = st.data || {}, si = statusInfo(r);
  $("#dTitle").innerHTML = `${esc(r.name)} <span class="pill p-${si.cls}">${esc(si.text)}</span>${inMaint(r) ? ` <span class="badge maint">Bảo trì đến ${fmtTime(r.maint_until, false)}</span>` : ""}`;
  setSub([custName(r.customer_id), r.site],
    r.host ? `${r.host}:${r.port} (${r.via === "push" ? "tự gửi" : r.use_ssl ? "API-SSL" : r.via === "wireguard" ? "API qua WireGuard" : "API"})` : "",
    d.identity ? "Identity: " + d.identity : "");
  $("#dMaint").textContent = inMaint(r) ? "Đang bảo trì ▾" : "Bảo trì ▾";
  $("#dWg").classList.toggle("hidden", !["wireguard", "ssl", "push"].includes(r.conn_type) || isViewer() || isTech());
  $("#dWg").textContent = { ssl: "Lệnh API-SSL", push: "Lệnh tự gửi", wireguard: "Lệnh WireGuard" }[r.conn_type] || "";

  const info = [
    ["Model", d.model], ["RouterOS", d.version], ["Firmware", d.firmware ? d.firmware + (d.fw_upgrade ? ` (nên nâng lên ${d.fw_upgrade})` : "") : null], ["Serial", d.serial],
    ["Uptime", fmtDur(d.uptime_s)], ["CPU", d.cpu == null ? null : `${Math.round(d.cpu)}% · ${d.cpu_count || 1} nhân`],
    ["RAM", d.mem_total ? `${fmtBytes(d.mem_used)} / ${fmtBytes(d.mem_total)}` : null],
    ["Bộ nhớ trong", d.hdd_total ? `${fmtBytes(d.hdd_used)} / ${fmtBytes(d.hdd_total)}` : null],
    ["Nhiệt độ", d.temp == null ? null : Math.round(d.temp) + "°C"], ["Điện áp", d.voltage == null ? null : (+d.voltage).toFixed(1) + " V"],
    ["IP công cộng", d.public_ip], ["DDNS", d.dns_name],
    ["WAN", d.wan_iface ? `${d.wan_iface}${d.wan_running === false ? " (rớt)" : ""}` : null],
    ["DHCP đang cấp", d.dhcp_leases], ["Client Wi-Fi", d.wifi_clients],
    ["Phản hồi API", d.latency_ms == null ? null : d.latency_ms + " ms"],
    ["Lần đọc cuối", fmtAgo(st.last_seen)], ["Online 24h", (r.uptime_24h == null ? null : upPct(r.uptime_24h))],
  ].filter(([, v]) => v != null && v !== "");

  const ifs = (d.interfaces || []).filter((i) => !i.disabled || i.running);
  const ifRows = ifs.map((i) => `<tr>
      <td><span class="st-dot" style="background:var(${i.running ? "--ok" : "--off"})"></span>${esc(i.name)}</td>
      <td class="muted">${esc(i.comment)}</td><td class="muted">${esc(i.type)}</td>
      <td class="r dn">${i.running ? fmtBps(i.rx_bps) : "–"}</td><td class="r up">${i.running ? fmtBps(i.tx_bps) : "–"}</td>
      <td class="r ${i.link_downs ? "" : "muted"}">${i.link_downs}</td></tr>`).join("");

  $("#dTop").innerHTML = `${errBoxHTML(st)}
      <div class="info-grid">${info.map(([k, v]) => `<div><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`).join("")}</div>
      ${r.notes ? `<div class="panel"><div class="muted small">Ghi chú</div><div class="notes">${esc(r.notes)}</div></div>` : ""}`;
  $("#dTargets").innerHTML = targetsHTML(r);
  if (!isViewer() && !isTech()) {
    $("#addTarget").onclick = () => openTargetForm();
    $$("#dTargets tr[data-tid]").forEach((tr) => tr.onclick = () => openTargetForm(r.targets.find((t) => t.id === +tr.dataset.tid)));
  }
  $("#ifCount").textContent = `${ifs.length} cổng`;
  $("#ifTable").innerHTML = ifs.length
    ? `<table><thead><tr><th>Tên</th><th>Ghi chú</th><th>Loại</th><th class="r">↓ Vào</th><th class="r">↑ Ra</th><th class="r">Lần rớt</th></tr></thead><tbody>${ifRows}</tbody></table>`
    : `<p class="muted">Chưa có số liệu.</p>`;
  $("#dEvents").innerHTML = eventsHTML(r.events);
}

function errBoxHTML(st) {
  return st.status === "down" || st.status === "warn"
    ? `<div class="panel" style="border-color:var(--bad)"><b style="color:var(--bad)">Lỗi lần đọc cuối:</b> ${esc(st.error)}<div class="muted small">Đọc được lần cuối: ${st.last_seen ? fmtTime(st.last_seen) + " (" + fmtAgo(st.last_seen) + ")" : "chưa bao giờ"}</div></div>` : "";
}
function eventsHTML(evs) {
  return (evs || []).slice(0, 30).map((e) => `<div class="ev ev2">
      <span class="t">${fmtTime(e.ts)}</span><span class="msg"><i class="dot ${e.level}"></i>${esc(e.message)}</span></div>`).join("")
    || `<p class="muted">Chưa có sự kiện.</p>`;
}

const okText = (v, bad = "Lỗi") => (v == null ? null : v ? "Bình thường" : bad);
async function refreshNas(full, chartsOnly) {
  const id = S.open;
  let n, hist;
  try {
    [n, hist] = await Promise.all([api("GET", `/api/nas/${id}`), api("GET", `/api/nas/${id}/history?hours=${S.range}`)]);
  } catch (e) {
    if (full || !$("#dCharts")) $("#dBody").innerHTML = `<p class="err">${esc(e.message)}</p>`;
    return;
  }
  if (S.open !== id || S.openKind !== "nas") return;
  S.openRouter = { ...n, _kind: "nas" };
  if (full || !$("#dCharts")) {
    $("#dBody").innerHTML = `
      <div id="dTop"></div>
      <div id="dStorage"></div>
      ${historyPanelHTML(nasBlocks())}
      <div class="panel"><div class="panel-head"><h2>Cổng mạng</h2><span class="muted small" id="ifCount"></span></div>
        <div class="tbl-wrap" id="ifTable"></div></div>
      <div class="panel"><div class="panel-head"><h2>Sự kiện gần đây</h2></div><div class="events" id="dEvents"></div></div>`;
    bindRange();
  }
  renderHistory(hist, nasBlocks());
  if (chartsOnly) return;
  const st = n.state || {}, d = st.data || {}, si = statusInfo(n);
  $("#dTitle").innerHTML = `${esc(n.name)} <span class="badge kind">NAS</span> <span class="pill p-${si.cls}">${esc(si.text)}</span>${inMaint(n) ? ` <span class="badge maint">Bảo trì đến ${fmtTime(n.maint_until, false)}</span>` : ""}`;
  setSub([custName(n.customer_id), n.site], n.host ? `${n.host}:${n.port} (SNMP)` : "", d.sys_name ? "Tên máy: " + d.sys_name : "");
  $("#dMaint").textContent = inMaint(n) ? "Đang bảo trì ▾" : "Bảo trì ▾";
  $("#dWg").classList.add("hidden");

  const fans = d.fan_sys_ok == null && d.fan_cpu_ok == null ? null : (d.fan_sys_ok !== false && d.fan_cpu_ok !== false ? "Bình thường" : "Lỗi");
  const info = [
    ["Model", d.model], ["Hệ điều hành", d.os], ["Serial", d.serial], ["Uptime", fmtDur(d.uptime_s)],
    ["CPU", d.cpu == null ? null : `${Math.round(d.cpu)}%${d.cpu_count ? " · " + d.cpu_count + " nhân" : ""}`],
    ["RAM", d.mem_total ? `${fmtBytes(d.mem_used)} / ${fmtBytes(d.mem_total)}` : null],
    ["Tải hệ thống", d.load ? d.load.map((v) => (v == null ? "–" : v.toFixed(2))).join(" · ") : null],
    ["Nhiệt độ", d.temp == null ? null : Math.round(d.temp) + "°C"],
    ["Trạng thái hệ thống", d.sys_status == null ? null : d.sys_status === 1 ? "Bình thường" : "Lỗi"],
    ["Quạt", fans], ["Nguồn", okText(d.power_ok)],
    ["Cập nhật DSM", d.upgrade == null ? null : d.upgrade ? "Có bản mới" : "Đang mới nhất"],
    ["Phản hồi SNMP", d.latency_ms == null ? null : d.latency_ms + " ms"],
    ["Lần đọc cuối", fmtAgo(st.last_seen)], ["Online 24h", (n.uptime_24h == null ? null : upPct(n.uptime_24h))],
  ].filter(([, v]) => v != null && v !== "");
  const flags = st.status === "online" ? st.flags || [] : [];
  const flagBox = flags.length ? `<div class="panel flags"><div class="panel-head"><h2>Cần xử lý</h2></div>
    ${flags.map((f) => `<div class="flag"><i class="dot ${f.level === "down" ? "down" : "warn"}"></i>${esc(f.text)}</div>`).join("")}</div>` : "";
  $("#dTop").innerHTML = `${errBoxHTML(st)}${flagBox}
    <div class="info-grid">${info.map(([k, v]) => `<div><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`).join("")}</div>
    ${n.notes ? `<div class="panel"><div class="muted small">Ghi chú</div><div class="notes">${esc(n.notes)}</div></div>` : ""}`;

  const va = S.info.vol_alert || 90, dta = S.info.disk_temp_alert || 55;
  const vols = (d.volumes || []).map((v) => {
    const p = (v.used * 100) / v.total;
    return `<div class="vol big"><div class="vl"><b>${esc(v.name)}</b><span><b>${p.toFixed(1)}%</b> · đã dùng ${fmtSize(v.used)} / ${fmtSize(v.total)} · còn trống ${fmtSize(v.total - v.used)}</span></div>
      <div class="bar"><i class="${p >= va ? "crit" : p >= va - 10 ? "hi" : ""}" style="width:${Math.min(100, p)}%"></i></div></div>`;
  }).join("");
  const raids = (d.raids || []).map((x) => {
    const cls = [11, 12].includes(x.status) ? "--bad" : x.status === 1 ? "--ok" : "--warn";
    return `<tr><td><span class="st-dot" style="background:var(${cls})"></span>${esc(x.name)}</td>
      <td class="${cls === "--bad" ? "bad-t" : cls === "--warn" ? "warn-t" : ""}">${esc(x.status_text)}</td>
      <td class="r">${x.total ? fmtSize(x.total - x.free) + " / " + fmtSize(x.total) : ""}</td></tr>`;
  }).join("");
  const disks = (d.disks || []).map((k) => {
    const bad = [4, 5].includes(k.status) || [3, 4].includes(k.health);
    const warn = !bad && k.health === 2;
    const cls = bad ? "--bad" : warn ? "--warn" : "--ok";
    const hot = k.temp != null && k.temp >= dta;
    return `<tr><td><span class="st-dot" style="background:var(${cls})"></span>${esc(k.id)}</td>
      <td class="muted">${esc(k.model)}</td><td class="muted">${esc(k.type)}</td>
      <td class="${bad ? "bad-t" : ""}">${esc(k.status_text)}</td>
      <td class="${bad ? "bad-t" : warn ? "warn-t" : ""}">${esc(k.health_text || "–")}</td>
      <td class="r ${hot ? "warn-t" : ""}">${k.temp == null ? "–" : Math.round(k.temp) + "°C"}</td>
      <td class="r ${k.bad_sectors ? "warn-t" : "muted"}">${k.bad_sectors ?? "–"}</td>
      ${d.disks.some((x) => x.remain_life != null) ? `<td class="r">${k.remain_life == null ? "–" : k.remain_life + "%"}</td>` : ""}</tr>`;
  }).join("");
  const life = (d.disks || []).some((x) => x.remain_life != null) ? `<th class="r">Tuổi thọ còn</th>` : "";
  $("#dStorage").innerHTML = `<div class="panel"><div class="panel-head"><h2>Dung lượng</h2></div>
      ${vols || `<p class="muted small">Chưa đọc được volume nào.</p>`}
      ${raids ? `<div class="tbl-wrap" style="margin-top:12px"><table><thead><tr><th>Pool / Volume</th><th>Trạng thái</th><th class="r">Đã dùng</th></tr></thead><tbody>${raids}</tbody></table></div>` : ""}
    </div>
    ${disks ? `<div class="panel"><div class="panel-head"><h2>Ổ cứng</h2><span class="muted small">${d.disks.length} ổ</span></div>
      <div class="tbl-wrap"><table><thead><tr><th>Ổ</th><th>Model</th><th>Loại</th><th>Trạng thái</th><th>Sức khoẻ</th><th class="r">Nhiệt độ</th><th class="r">Bad sector</th>${life}</tr></thead><tbody>${disks}</tbody></table></div></div>`
    : d.vendor === "generic" ? `<div class="panel"><p class="muted small">NAS này không phải Synology nên chỉ đọc được CPU, RAM, dung lượng và mạng. Tình trạng từng ổ cần MIB riêng của hãng.</p></div>` : ""}`;

  const ifs = d.interfaces || [];
  $("#ifCount").textContent = `${ifs.length} cổng`;
  $("#ifTable").innerHTML = ifs.length
    ? `<table><thead><tr><th>Tên</th><th>Trạng thái</th><th class="r">↓ Vào</th><th class="r">↑ Ra</th></tr></thead><tbody>${ifs.map((i) => `<tr>
      <td><span class="st-dot" style="background:var(${i.up ? "--ok" : "--off"})"></span>${esc(i.name)}${i.agg ? ` <span class="badge">tính tổng</span>` : ""}</td>
      <td class="muted">${i.up ? "Đang chạy" : "Không cắm"}</td>
      <td class="r dn">${i.up ? fmtBps(i.rx_bps) : "–"}</td><td class="r up">${i.up ? fmtBps(i.tx_bps) : "–"}</td></tr>`).join("")}</tbody></table>`
    : `<p class="muted">Chưa có số liệu.</p>`;
  $("#dEvents").innerHTML = eventsHTML(n.events);
}

async function refreshAp(full, chartsOnly) {
  const id = S.open;
  let n, hist;
  try {
    [n, hist] = await Promise.all([api("GET", `/api/nas/${id}`), api("GET", `/api/nas/${id}/history?hours=${S.range}`)]);
  } catch (e) {
    if (full || !$("#dCharts")) $("#dBody").innerHTML = `<p class="err">${esc(e.message)}</p>`;
    return;
  }
  if (S.open !== id || S.openKind !== "nas") return;
  S.openRouter = { ...n, _kind: "nas" };
  if (full || !$("#dCharts")) {
    $("#dBody").innerHTML = `
      <div id="dTop"></div>
      <div id="dAps"></div>
      ${historyPanelHTML(apBlocks())}
      <div id="dClients"></div>
      <div id="dIfs"></div>
      <div class="panel"><div class="panel-head"><h2>Sự kiện gần đây</h2></div><div class="events" id="dEvents"></div></div>`;
    bindRange();
  }
  renderHistory(hist, apBlocks());
  if (chartsOnly) return;
  const st = n.state || {}, d = st.data || {}, si = statusInfo(n);
  $("#dTitle").innerHTML = `${esc(n.name)} <span class="badge kind">AP</span> <span class="pill p-${si.cls}">${esc(si.text)}</span>${inMaint(n) ? ` <span class="badge maint">Bảo trì đến ${fmtTime(n.maint_until, false)}</span>` : ""}`;
  setSub([custName(n.customer_id), n.site], n.host ? `${n.host}:${n.port} (SNMP)` : "", d.cluster_name ? "Cụm: " + d.cluster_name : "");
  $("#dMaint").textContent = inMaint(n) ? "Đang bảo trì ▾" : "Bảo trì ▾";
  $("#dWg").classList.add("hidden");

  const rc = d.radios_count || {};
  const info = [
    ["Hãng", d.vendor_name], ["Tên cụm", d.cluster_name], ["Model", d.aps_total > 1 ? null : d.model], ["Số serial", d.serial],
    ["Phiên bản", d.os ? apVer(d.os) : null], ["VC IP", d.vc_ip && d.vc_ip !== "0.0.0.0" ? d.vc_ip : (d.aps_total ? "chưa đặt" : null)], ["Đang làm Virtual Controller", d.conductor ? `${d.conductor}${d.conductor_ip ? " (" + d.conductor_ip + ")" : ""}` : null],
    ["Số AP", d.aps_total ? `${d.aps_up}/${d.aps_total} đang chạy` : null],
    ["Client", d.clients == null ? null : String(d.clients)],
    ["Radio đang phát", d.aps_total ? ["2.4G", "5G", "6G"].filter((b) => rc[b]).map((b) => `${rc[b]} × ${b}`).join(" · ") : null],
    ["Uptime", fmtDur(d.uptime_s)],
    ["CPU", d.cpu == null ? null : `${Math.round(d.cpu)}%${d.aps_total > 1 ? " (AP cao nhất)" : ""}`],
    ["RAM", d.mem_pct == null ? null : `${Math.round(d.mem_pct)}%${d.aps_total > 1 ? " (AP cao nhất)" : ""}`],
    ["Phản hồi SNMP", d.latency_ms == null ? null : d.latency_ms + " ms"],
    ["Lần đọc cuối", fmtAgo(st.last_seen)], ["Online 24h", (n.uptime_24h == null ? null : upPct(n.uptime_24h))],
  ].filter(([, v]) => v != null && v !== "");
  const flags = st.status === "online" ? st.flags || [] : [];
  const flagBox = flags.length ? `<div class="panel flags"><div class="panel-head"><h2>Cần xử lý</h2></div>
    ${flags.map((f) => `<div class="flag"><i class="dot ${f.level === "down" ? "down" : "warn"}"></i>${esc(f.text)}</div>`).join("")}</div>` : "";
  const generic = d.vendor === "ruijie" ? `<div class="panel"><p class="muted small">Ruijie (RGOS) không cho đọc số client, SSID, kênh qua SNMP, nên ở đây có CPU, RAM, băng thông từng radio. Số client xem trên Ruijie Cloud.</p></div>`
    : d.vendor === "generic" ? `<div class="panel"><p class="muted small">AP ${esc(d.vendor_name || "này")} chưa có bộ đọc riêng nên mới có uptime, CPU/RAM (nếu AP trả) và băng thông cổng mạng. Số client, kênh, độ nghẽn cần MIB riêng của hãng.${isViewer() ? "" : ` Bấm <b>Xuất dữ liệu SNMP</b> rồi gửi file cho người viết RosPatrol để thêm hãng này.`}</p>
    ${isViewer() ? "" : `<a class="btn small" href="/api/nas/${n.id}/dump" download>Xuất dữ liệu SNMP</a>`}</div>` : "";
  $("#dTop").innerHTML = `${errBoxHTML(st)}${flagBox}
    <div class="info-grid">${info.map(([k, v]) => `<div><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`).join("")}</div>
    ${generic}
    ${n.notes ? `<div class="panel"><div class="muted small">Ghi chú</div><div class="notes">${esc(n.notes)}</div></div>` : ""}`;

  // AP trong cụm + radio
  const ua = S.info.ap_util_alert || 80;
  const radioCell = (a, band) => {
    const r = (a.radios || []).find((x) => x.band === band);
    if (!r) return `<td class="muted" data-l="${band}">–</td>`;
    if (!r.up) return `<td class="muted" data-l="${band}">tắt</td>`;
    const hot = r.util != null && r.util >= ua;
    return `<td data-l="${band}"><b>${esc(r.channel)}</b> <span class="muted">${r.power != null ? r.power + " dBm" : ""}</span><br>
      <span class="${hot ? "warn-t" : "muted"}">bận ${r.util == null ? "–" : r.util + "%"}</span>
      <span class="muted">· ${r.clients} cl${r.noise != null ? " · " + fmtDbm(r.noise) : ""}</span></td>`;
  };
  const aps = d.aps || [];
  const has6 = aps.some((a) => (a.radios || []).some((r) => r.band === "6G"));
  const apRows = aps.map((a) => `<tr>
      <td><span class="st-dot" style="background:var(${a.up ? "--ok" : "--bad"})"></span><b>${esc(a.name)}</b>${a.conductor ? ` <span class="badge">VC</span>` : ""}
        ${(() => { const sub = [a.model, a.ip].filter(Boolean).join(" · ");
          return sub && sub !== a.name ? `<div class="muted small">${esc(sub)}</div>` : `<div class="muted small">${esc(a.mac || "")}</div>`; })()}</td>
      <td class="r" data-l="Client"><b>${a.up ? a.clients : "–"}</b></td>
      ${radioCell(a, "2.4G")}${radioCell(a, "5G")}${has6 ? radioCell(a, "6G") : ""}
      <td class="r" data-l="Băng thông"><span class="dn">↓ ${fmtBps(a.rx_bps)}</span><br><span class="up">↑ ${fmtBps(a.tx_bps)}</span></td>
      <td class="r" data-l="CPU">${a.cpu == null ? "–" : Math.round(a.cpu) + "%"}<br><span class="muted">${a.mem_pct == null ? "" : "RAM " + Math.round(a.mem_pct) + "%"}</span></td>
      <td class="r muted" data-l="Uptime">${a.up ? fmtDur(a.uptime_s) : "rớt"}</td></tr>`).join("");
  const ssidRows = (d.ssids || []).map((x) => `<tr><td><span class="st-dot" style="background:var(${x.up ? "--ok" : "--off"})"></span>${esc(x.name)}${x.hidden ? ` <span class="badge">ẩn</span>` : ""}</td><td class="r"><b>${x.clients}</b></td></tr>`).join("");
  $("#dAps").innerHTML = (aps.length ? `<div class="panel"><div class="panel-head"><h2>AP trong cụm</h2><span class="muted small">${d.aps_up}/${d.aps_total} đang chạy</span></div>
      <div class="tbl-wrap"><table class="ap-tbl"><thead><tr><th>AP</th><th class="r">Client</th><th>2.4G</th><th>5G</th>${has6 ? "<th>6G</th>" : ""}<th class="r">Băng thông</th><th class="r">CPU</th><th class="r">Uptime</th></tr></thead><tbody>${apRows}</tbody></table></div></div>` : "")
    + (ssidRows ? `<div class="panel"><div class="panel-head"><h2>SSID</h2></div><div class="tbl-wrap"><table><thead><tr><th>Tên mạng</th><th class="r">Client</th></tr></thead><tbody>${ssidRows}</tbody></table></div></div>` : "");

  // client đang kết nối
  const cl = d.clients_list || [];
  if (!$("#clSearch")) {
    $("#dClients").innerHTML = cl.length || d.vendor === "aruba-instant" ? `<div class="panel"><div class="panel-head wrap"><h2 class="grow">Client đang kết nối <span class="cl-count" id="clCount"></span></h2>
      <input id="clSearch" class="small-input" placeholder="Tìm tên, IP, MAC…"></div><div class="tbl-wrap" id="clTable"></div></div>` : "";
    const inp = $("#clSearch");
    if (inp) inp.oninput = () => renderClients(S.apClients || [], S.apClientsMore);
  }
  S.apClients = cl; S.apClientsMore = d.clients_more;
  if ($("#clCount")) $("#clCount").textContent = String(cl.length + (d.clients_more || 0));
  if ($("#clTable")) renderClients(cl, d.clients_more);

  const ifs = d.interfaces || [];
  $("#dIfs").innerHTML = ifs.length ? `<div class="panel"><div class="panel-head"><h2>Cổng mạng</h2><span class="muted small">${ifs.length} cổng</span></div>
    <div class="tbl-wrap"><table><thead><tr><th>Tên</th><th>Trạng thái</th><th class="r">↓ Vào</th><th class="r">↑ Ra</th></tr></thead><tbody>${ifs.map((i) => `<tr>
      <td><span class="st-dot" style="background:var(${i.up ? "--ok" : "--off"})"></span>${esc(i.name)}${i.agg ? ` <span class="badge">tính tổng</span>` : ""}</td>
      <td class="muted">${i.up ? "Đang chạy" : "Không chạy"}</td>
      <td class="r dn">${i.up ? fmtBps(i.rx_bps) : "–"}</td><td class="r up">${i.up ? fmtBps(i.tx_bps) : "–"}</td></tr>`).join("")}</tbody></table></div></div>` : "";
  $("#dEvents").innerHTML = eventsHTML(n.events);
}
function renderClients(cl, more) {
  const q = ($("#clSearch")?.value || "").trim().toLowerCase();
  const list = q ? cl.filter((c) => [c.name, c.ip, c.mac, c.ap, c.ssid, c.os].some((x) => String(x || "").toLowerCase().includes(q))) : cl;
  const shown = list.slice(0, 300);
  const snr = (v) => v == null ? "–" : `<span class="${v < 15 ? "bad-t" : v < 25 ? "warn-t" : ""}">${v} dB</span>`;
  $("#clTable").innerHTML = list.length ? `<table class="cl-tbl"><thead><tr><th>Thiết bị</th><th>IP</th><th>AP</th><th>SSID</th><th class="r">SNR</th><th class="r">Tốc độ</th><th class="r">Đã nối</th></tr></thead><tbody>${shown.map((c) => `<tr>
      <td><b>${esc(c.name || c.mac)}</b><div class="muted small">${esc([c.name ? c.mac : "", c.os].filter(Boolean).join(" · "))}</div></td>
      <td data-l="IP">${esc(c.ip || "–")}</td><td data-l="AP">${esc(c.ap || "–")}</td>
      <td data-l="SSID">${esc(c.ssid || "–")}${c.band ? ` <span class="badge">${c.band}</span>` : ""}</td>
      <td class="r" data-l="SNR">${snr(c.snr)}</td>
      <td class="r" data-l="Tốc độ">${c.tx_rate ? c.tx_rate + " Mbps" : "–"}</td>
      <td class="r muted" data-l="Đã nối">${fmtDur(c.uptime_s)}</td></tr>`).join("")}</tbody></table>
      ${list.length > shown.length || more ? `<p class="muted small">Đang hiện ${shown.length}/${list.length + (more || 0)} client. Gõ vào ô tìm để lọc.</p>` : ""}`
    : `<p class="muted small">${q ? "Không có client khớp." : "Chưa có client nào."}</p>`;
}

// bảo trì
const MAINT_OPTS = [[30, "30 phút"], [60, "1 giờ"], [120, "2 giờ"], [240, "4 giờ"], ["morning", "Tới 8 giờ sáng mai"]];
$("#dMaint").onclick = (e) => {
  e.stopPropagation();
  const m = $("#maintMenu");
  const on = S.openRouter && inMaint(S.openRouter);
  m.innerHTML = MAINT_OPTS.map(([v, l]) => `<button data-m="${v}">${l}</button>`).join("") + (on ? `<button data-m="0" class="danger">Tắt bảo trì</button>` : "");
  m.classList.toggle("hidden");
};
$("#maintMenu").onclick = async (e) => {
  const b = e.target.closest("button[data-m]");
  if (!b) return;
  let minutes = b.dataset.m;
  if (minutes === "morning") {
    const t = new Date(); t.setDate(t.getDate() + 1); t.setHours(8, 0, 0, 0);
    minutes = (t.getTime() - Date.now()) / 60000;
  }
  $("#maintMenu").classList.add("hidden");
  try {
    await api("POST", `${apiBase()}/maintenance`, { minutes: +minutes });
    toast(+minutes ? "Đã bật bảo trì, tạm không gửi cảnh báo" : "Đã tắt bảo trì");
    refreshDrawer(); loadOverview();
  } catch (err) { toast(err.message); }
};
document.addEventListener("click", (e) => { if (!e.target.closest(".menu-wrap")) $("#maintMenu").classList.add("hidden"); });

// ---------------- form thiết bị ----------------
function setKind(k) {
  $$("#tKind button").forEach((b) => b.classList.toggle("on", b.dataset.k === k));
  const f = $("#tForm");
  f.dataset.kind = k;
  f.elements.address.placeholder = k === "wan" ? "8.8.8.8" : "192.168.1.21";
  f.elements.name.placeholder = k === "wan" ? "vd: WAN FPT" : "vd: Cam cổng";
  $("#tHint").innerHTML = k === "wan"
    ? "Router ping ra Internet qua đúng đường này. Line PPPoE: điền <b>Interface</b> = pppoe-out1, pppoe-out2… Line ether/DHCP trong mô hình dual-WAN: điền <b>Routing table</b> của line đó (vd to_WAN2), vì ping theo interface ether ra IP ngoài sẽ không chạy."
    : "Thiết bị trong LAN: <b>để trống Interface và Routing table</b>, router tự tìm đường. Điền interface (vd ether3) sẽ làm ping hỏng nếu IP nằm trên VLAN/bridge. Router ping 3 gói mỗi chu kỳ, mất hết 2 lần liên tiếp thì báo. User API cần quyền <b>test</b>.";
}
$("#tKind").onclick = (e) => { const b = e.target.closest("button"); if (b) setKind(b.dataset.k); };
function openTargetForm(t) {
  S.editingTarget = t || null;
  const f = $("#tForm");
  f.reset();
  $("#tTitle").textContent = t ? `Sửa ${t.name}` : "Thêm thiết bị cần ping";
  $("#tDelete").classList.toggle("hidden", !t);
  setKind(t?.kind || "device");
  if (t) {
    for (const k of ["name", "address", "interface", "routing_table"]) f.elements[k].value = t[k] || "";
    for (const k of ["enabled", "alerts"]) f.elements[k].checked = !!t[k];
  }
  $("#tModal").classList.remove("hidden");
  setTimeout(() => f.elements.name.focus(), 30);
}
$$("[data-tclose]").forEach((b) => b.onclick = () => $("#tModal").classList.add("hidden"));
$("#tForm").onsubmit = async (e) => {
  e.preventDefault();
  const f = e.target;
  const o = { kind: f.dataset.kind };
  for (const k of ["name", "address", "interface", "routing_table"]) o[k] = f.elements[k].value.trim();
  for (const k of ["enabled", "alerts"]) o[k] = f.elements[k].checked;
  try {
    if (S.editingTarget) await api("PUT", `/api/targets/${S.editingTarget.id}`, o);
    else await api("POST", `/api/routers/${S.open}/targets`, o);
    $("#tModal").classList.add("hidden");
    toast("Đã lưu, kết quả ping có sau một chu kỳ đọc");
    refreshDrawer(); setTimeout(() => { refreshDrawer(); loadOverview(); }, 4000);
  } catch (err) { toast(err.message); }
};
$("#tDelete").onclick = async () => {
  const t = S.editingTarget;
  if (!t || !confirm(`Xoá "${t.name}" cùng lịch sử ping?`)) return;
  await api("DELETE", `/api/targets/${t.id}`);
  $("#tModal").classList.add("hidden");
  refreshDrawer(); loadOverview();
};

// ---------------- form router ----------------
function setConn(c) {
  S.conn = c;
  $$("#connSeg button").forEach((b) => b.classList.toggle("on", b.dataset.c === c));
  const wg = c === "wireguard", ssl = c === "ssl", push = c === "push";
  $$("#routerForm .c-direct").forEach((el) => el.classList.toggle("hidden", c !== "direct"));
  $$("#routerForm .c-wg").forEach((el) => el.classList.toggle("hidden", !wg));
  $$("#routerForm .c-host").forEach((el) => el.classList.toggle("hidden", wg || push));
  $("#wgHint").classList.toggle("hidden", !wg);
  $("#sslHint").classList.toggle("hidden", !ssl);
  $("#pushHint").classList.toggle("hidden", !push || !!S.editing);
  $("#hostLabel").textContent = ssl ? "IP công cộng hoặc DDNS của router khách *" : "Địa chỉ (IP hoặc tên miền) *";
  $("#routerForm").elements.host.placeholder = ssl ? "vd 203.0.113.10 hoặc xxxx.sn.mynetname.net" : "10.11.12.101";
  $("#routerForm").elements.host.required = !wg && !push;
  $("#routerForm").elements.wan_iface.placeholder = push ? "vd pppoe-out1; để trống = tự dò (đổi thì phải tạo lại lệnh)" : "để trống = tự dò theo route mặc định";
  $("#mSubmit").textContent = c === "direct" || S.editing ? "Lưu" : "Tạo lệnh";
  if (push && !S.editing) {
    api("GET", "/api/push/settings").then((d) => {
      if (d.missing.length) {
        $("#testResult").className = "test-line bad";
        $("#testResult").textContent = "Chưa điền " + d.missing.join(", ") + ". Vào tab Cài đặt, mục Router tự gửi số liệu về.";
      }
    }).catch(() => {});
  }
  $("#testResult").textContent = "";
  if (ssl) {
    api("GET", "/api/ssl/settings").then((d) => {
      if (d.missing.length) {
        $("#testResult").className = "test-line bad";
        $("#testResult").textContent = "Chưa điền " + d.missing.join(", ") + ". Vào tab Cài đặt, mục Router ở xa qua API-SSL.";
      }
    }).catch(() => {});
  }
  if (wg) {
    api("GET", "/api/wg/settings").then((d) => {
      $("#fTunnel").placeholder = d.next_ip ? `để trống = tự chọn (${d.next_ip})` : "hết IP trống";
      if (d.missing.length) {
        $("#testResult").className = "test-line bad";
        $("#testResult").textContent = "Chưa cài đặt đường hầm WireGuard (thiếu " + d.missing.join(", ") + "). Vào tab Cài đặt để điền trước.";
      }
    }).catch(() => {});
  }
}
$("#connSeg").onclick = (e) => { const b = e.target.closest("button"); if (b) setConn(b.dataset.c); };

function openForm(r) {
  S.editing = r || null;
  const f = $("#routerForm");
  f.reset();
  $("#mTitle").textContent = r ? `Sửa ${r.name}` : "Thêm router";
  $("#mDelete").classList.toggle("hidden", !r);
  $("#connSeg").classList.toggle("hidden", !!r);
  setConn(r?.conn_type === "push" ? "push" : "direct");
  $("#testResult").textContent = "";
  $("#testResult").className = "test-line";
  $("#fCustomer").innerHTML = `<option value="">— Không gán —</option>` + S.customers.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("");
  const du = S.info.default_user;
  $("#fUser").placeholder = du ? `để trống = ${du}` : "vd: rospatrol";
  $("#fPass").placeholder = r?.has_password ? "để trống = giữ mật khẩu cũ" : (du ? "để trống = mật khẩu mặc định" : "");
  if (r) {
    for (const k of ["name", "site", "host", "port", "username", "wan_iface", "notes"]) f.elements[k].value = r[k] ?? "";
    for (const k of ["use_ssl", "enabled", "alerts"]) f.elements[k].checked = !!r[k];
    f.elements.customer_id.value = r.customer_id || "";
  } else if (S.cust && S.cust !== "none") {
    f.elements.customer_id.value = S.cust;
  }
  $("#modal").classList.remove("hidden");
  setTimeout(() => f.elements.name.focus(), 30);
}
function formData() {
  const f = $("#routerForm");
  const o = {};
  for (const k of ["name", "site", "host", "port", "username", "password", "wan_iface", "notes", "customer_id", "tunnel_ip"]) o[k] = f.elements[k].value.trim();
  for (const k of ["use_ssl", "enabled", "alerts"]) o[k] = f.elements[k].checked;
  return o;
}
function closeForm() { $("#modal").classList.add("hidden"); }

// ---------------- lệnh WireGuard ----------------
function showWg(res) {
  const r = res.router;
  const ssl = !res.hub_script;
  S.wgRouterId = r.id;
  S.wgPush = !!res.push;
  $("#wgTitle").textContent = res.push ? `Thêm ${r.name}: router tự gửi về` : ssl ? `Thêm ${r.name} qua API-SSL` : `Đưa ${r.name} về qua WireGuard`;
  $("#wgName").textContent = r.name;
  $("#wgInfo").textContent = res.push
    ? `Router chạy script rospatrol-push mỗi ${S.info.poll_interval} giây, gửi số liệu về RosPatrol qua HTTPS. Không cần mở cổng, router nhà không cần dán gì.`
    : ssl
    ? `Địa chỉ: ${r.host}:${r.port} · User API: ${r.username} (mật khẩu riêng, đã lưu trong app). Router nhà không cần dán gì.`
    : `IP đường hầm: ${res.tunnel_ip} · User API: ${r.username} (mật khẩu riêng, đã lưu trong app)`;
  $("#wgRemote").textContent = res.remote_script;
  $("#wgHub").textContent = res.hub_script || "";
  $("#wgStep2").classList.toggle("hidden", ssl);
  $("#wgNote").innerHTML = res.push
    ? "Đoạn lệnh có mã riêng của router, ai có mã này là gửi số liệu giả được, nên chỉ hiện một lần. Lỡ đóng mà chưa dán thì mở router → <b>Lệnh tự gửi</b> để tạo mã mới (mã cũ hết dùng được). Dán lại nhiều lần cũng không sao, lệnh tự xoá bản cũ."
    : ssl
    ? "Đoạn lệnh có mật khẩu riêng nên chỉ hiện một lần. Lỡ đóng mà chưa dán thì mở router → <b>Lệnh API-SSL</b> để tạo lại. Router đặt sau modem nhà mạng thì phải mở cổng 8729 trên modem về router. Dán lại nhiều lần cũng không sao."
    : "Đoạn lệnh có khoá riêng của router nên chỉ hiện một lần, app không lưu lại. Lỡ đóng mà chưa dán thì mở router → <b>Lệnh WireGuard</b> để tạo lại (khoá cũ sẽ hết dùng được). Dán lại nhiều lần cũng không sao.";
  $("#wgResult").textContent = "";
  $("#wgResult").className = "test-line";
  $("#wgModal").classList.remove("hidden");
}
function copyFallback(text) {
  // trang mở bằng http://IP (không https) hoặc trình duyệt chặn clipboard API
  const ta = document.createElement("textarea");
  ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta); ta.select();
  try { return document.execCommand("copy"); } catch { return false; } finally { ta.remove(); }
}
async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    try { await navigator.clipboard.writeText(text); return true; } catch { /* rơi xuống cách cũ */ }
  }
  return copyFallback(text);
}
$("#wgModal").onclick = async (e) => {
  const b = e.target.closest("[data-copy]");
  if (b) {
    const pre = $("#" + b.dataset.copy);
    const ok = await copyText(pre.textContent);
    if (!ok) {  // không copy được thì bôi đen sẵn để người dùng tự Ctrl+C
      const range = document.createRange(); range.selectNodeContents(pre);
      const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range);
    }
    b.textContent = ok ? "Đã copy" : "Bấm Ctrl+C"; setTimeout(() => (b.textContent = "Copy"), 1800);
  }
  if (e.target.closest("[data-wclose]")) { $("#wgModal").classList.add("hidden"); loadOverview(); }
};
$("#wgCheck").onclick = async (e) => {
  const out = $("#wgResult");
  e.target.disabled = true;
  out.className = "test-line"; out.textContent = "Đang thử…";
  try {
    const r = await api("POST", `/api/routers/${S.wgRouterId}/poll`);
    const st = r.state || {};
    if (st.status === "online") { out.className = "test-line ok"; out.textContent = `✓ Kết nối được: ${st.data?.model || ""} · RouterOS ${st.data?.version || ""}`; }
    else if (/not allowed to login from this address/.test(st.error || "")) { out.className = "test-line bad"; out.textContent = "✗ User API trên router đang bị giới hạn địa chỉ đăng nhập (System > Users, cột Allowed Address). Dán lại lệnh mới hoặc xoá giới hạn đó."; }
    else if (S.wgPush) { out.className = "test-line bad"; out.textContent = "✗ Chưa nhận được số liệu. Kiểm tra đã dán lệnh chưa, router có ra Internet và mở được địa chỉ RosPatrol không (thử /tool fetch url=... trên router)."; }
    else { out.className = "test-line bad"; out.textContent = "✗ Chưa kết nối được: " + (st.error || "chờ thêm chút rồi thử lại") + (S.openRouter?.conn_type === "ssl" || $("#wgStep2").classList.contains("hidden")
      ? ". Kiểm tra đã dán lệnh chưa, router có IP công cộng không, modem trước router đã mở cổng 8729 chưa."
      : ". Kiểm tra đã dán đủ 2 đoạn chưa, và router ở xa có ra Internet không."); }
  } catch (err) { out.className = "test-line bad"; out.textContent = "✗ " + err.message; }
  e.target.disabled = false;
  loadOverview();
};
$("#dWg").onclick = async () => {
  if (S.openRouter?.conn_type === "push") {
    if (!confirm("Tạo mã mới cho router này? Phải dán lại đoạn lệnh, mã cũ sẽ hết dùng được.")) return;
    try { showWg(await api("POST", `/api/push/routers/${S.open}`)); } catch (err) { toast(err.message); }
    return;
  }
  const ssl = S.openRouter?.conn_type === "ssl";
  if (!confirm(ssl ? "Tạo mật khẩu mới cho router này? Phải dán lại đoạn lệnh, mật khẩu cũ sẽ hết dùng được."
    : "Tạo khoá và mật khẩu mới cho router này? Phải dán lại cả 2 đoạn lệnh, khoá cũ sẽ hết dùng được.")) return;
  try { showWg(await api("POST", `/api/${ssl ? "ssl" : "wg"}/routers/${S.open}`)); } catch (err) { toast(err.message); }
};

const WG_FIELDS = ["hub_pubkey", "hub_endpoint", "hub_port", "hub_interface", "subnet", "hub_ip", "monitor_ip", "pool_start", "remote_interface"];
async function loadWgSettings() {
  try {
    const d = await api("GET", "/api/wg/settings");
    const f = $("#wgForm");
    for (const k of WG_FIELDS) f.elements[k].value = d.settings[k] ?? "";
    wgStatus(d);
  } catch (e) { console.warn(e); }
}
function wgStatus(d) {
  $("#wgStatus").textContent = d.missing.length ? "Còn thiếu: " + d.missing.join(", ")
    : `Sẵn sàng. Router tiếp theo sẽ nhận IP ${d.next_ip || "(hết IP trống)"}`;
}
$("#wgSave").onclick = async (e) => {
  const f = $("#wgForm"), o = {};
  for (const k of WG_FIELDS) o[k] = f.elements[k].value.trim();
  e.target.disabled = true;
  try { wgStatus(await api("PUT", "/api/wg/settings", o)); toast("Đã lưu cài đặt WireGuard"); }
  catch (err) { $("#wgStatus").textContent = err.message; }
  e.target.disabled = false;
};

async function loadSslSettings() {
  try {
    const d = await api("GET", "/api/ssl/settings");
    $("#sslForm").elements.home_addr.value = d.settings.home_addr || "";
    sslStatus(d);
  } catch (e) { console.warn(e); }
}
function sslStatus(d) {
  $("#sslStatus").textContent = d.missing.length ? "Còn thiếu: " + d.missing.join(", ") : "Sẵn sàng.";
}
$("#sslSave").onclick = async (e) => {
  e.target.disabled = true;
  try { sslStatus(await api("PUT", "/api/ssl/settings", { home_addr: $("#sslForm").elements.home_addr.value.trim() })); toast("Đã lưu"); }
  catch (err) { $("#sslStatus").textContent = err.message; }
  e.target.disabled = false;
};

async function loadPushSettings() {
  try {
    const d = await api("GET", "/api/push/settings");
    $("#pushForm").elements.public_url.value = d.settings.public_url || "";
    $("#pushStatus").textContent = d.missing.length ? "Chưa điền" : "Sẵn sàng.";
  } catch (e) { console.warn(e); }
}
$("#pushFill").onclick = () => { $("#pushForm").elements.public_url.value = location.origin; };
$("#pushSave").onclick = async (e) => {
  e.target.disabled = true;
  try {
    const d = await api("PUT", "/api/push/settings", { public_url: $("#pushForm").elements.public_url.value.trim() });
    $("#pushStatus").textContent = d.missing.length ? "Chưa điền" : "Sẵn sàng.";
    toast("Đã lưu");
  } catch (err) { $("#pushStatus").textContent = err.message; }
  e.target.disabled = false;
};

// ---------------- form NAS ----------------
const NAS_F = ["name", "host", "port", "community", "site", "notes", "customer_id"];
function openNasForm(n, kind) {
  S.editingNas = n || null;
  S.formKind = n ? n.kind || "nas" : kind || "nas";
  const ap = S.formKind === "ap";
  const f = $("#nasForm");
  f.reset();
  $("#nTitle").textContent = n ? `Sửa ${n.name}` : ap ? "Thêm AP Wi-Fi" : "Thêm NAS";
  $("#nHelpNas").classList.toggle("hidden", ap);
  $("#nHelpAp").classList.toggle("hidden", !ap);
  f.elements.name.placeholder = ap ? "vd: Wi-Fi quán" : "vd: DS920+ nhà";
  f.elements.host.placeholder = ap ? "VC IP của cụm Aruba, vd 192.168.1.10" : "192.168.1.20";
  $("#nDelete").classList.toggle("hidden", !n);
  $("#nResult").textContent = "";
  $("#nResult").className = "test-line";
  $("#nCustomer").innerHTML = `<option value="">— Không gán —</option>` + S.customers.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("");
  f.elements.community.placeholder = n?.has_community ? "để trống = giữ community cũ" : "vd: rospatrol-ro (đừng để public)";
  if (n) {
    for (const k of NAS_F) if (k !== "community") f.elements[k].value = n[k] ?? "";
    for (const k of ["enabled", "alerts"]) f.elements[k].checked = !!n[k];
  } else if (S.cust && S.cust !== "none") f.elements.customer_id.value = S.cust;
  natSetup(ap, n);
  $("#nasModal").classList.remove("hidden");
  setTimeout(() => f.elements.name.focus(), 30);
}
// ---- lệnh mở cổng SNMP trên router khách (AP ở xa) ----
function natSetup(ap, n) {
  const box = $("#nNat");
  box.classList.toggle("hidden", !ap);
  box.open = false;
  $("#nNatIp").value = "";
  $("#nNatStep").classList.add("hidden");
  natRouters(n);
}
function natRouters(n) {
  const cid = $("#nCustomer").value;
  const rs = S.routers.filter((r) => r.conn_type !== "push" && (!cid || String(r.customer_id || "") === cid));
  const via = { ssl: "API-SSL", wireguard: "WireGuard", direct: "LAN" };
  $("#nNatRouter").innerHTML = `<option value="">— Chọn router —</option>` +
    rs.map((r) => `<option value="${r.id}">${esc(r.name)} (${via[r.conn_type] || r.conn_type})</option>`).join("");
  const cur = n && rs.find((r) => r.host === n.host);
  if (cur) { $("#nNatRouter").value = cur.id; }
  if (n && cur) natCmd(false);
}
function natPort(r) {
  // cổng ngoài kế tiếp còn trống trên router này
  const own = S.editingNas?.id;
  const used = S.nas.filter((x) => x.host === r.host && x.id !== own).map((x) => +x.port);
  let p = 16161;
  while (used.includes(p)) p++;
  return p;
}
function natCmd(fill) {
  const f = $("#nasForm");
  const r = S.routers.find((x) => String(x.id) === $("#nNatRouter").value);
  const ip = $("#nNatIp").value.trim();
  const step = $("#nNatStep");
  if (!r) { step.classList.add("hidden"); return; }
  if (fill) {
    f.elements.host.value = r.host;
    if (!S.editingNas || S.editingNas.host !== r.host || +f.elements.port.value === 161) f.elements.port.value = natPort(r);
  }
  if (r.conn_type === "direct") {
    step.classList.remove("hidden");
    $("#nNatCmd").textContent = "";
    $("#nNatCopy").classList.add("hidden");
    $("#nNatNote").textContent = "Router này cùng mạng LAN với máy chạy RosPatrol: nhập thẳng IP của AP vào ô Địa chỉ, cổng 161, không cần mở cổng.";
    return;
  }
  $("#nNatCopy").classList.remove("hidden");
  if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(ip)) {
    step.classList.remove("hidden");
    $("#nNatCmd").textContent = "";
    $("#nNatCopy").classList.add("hidden");
    $("#nNatNote").textContent = "Nhập IP nội bộ của AP để tạo lệnh.";
    return;
  }
  const port = +f.elements.port.value || natPort(r);
  const name = f.elements.name.value.trim().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d").replace(/Đ/g, "D").replace(/[^A-Za-z0-9 ._-]/g, "").trim() || "AP";
  const tag = `RosPatrol: SNMP ${name} ${port}`;
  const ssl = r.conn_type === "ssl";
  const match = ssl ? `dst-address-type=local src-address-list=RosPatrol` : `dst-address=${r.host}`;
  const fwd = `chain=forward action=accept protocol=udp dst-address=${ip} dst-port=161${ssl ? " src-address-list=RosPatrol" : ""} comment="${tag}"`;
  $("#nNatCmd").textContent = [
    `/ip firewall nat remove [find where comment="${tag}" or comment="${tag} (masq)"]`,
    `/ip firewall filter remove [find where comment="${tag}"]`,
    `/ip firewall nat add chain=dstnat action=dst-nat protocol=udp ${match} dst-port=${port} to-addresses=${ip} to-ports=161 comment="${tag}"`,
    `/ip firewall nat add chain=srcnat action=masquerade protocol=udp dst-address=${ip} dst-port=161 comment="${tag} (masq)"`,
    `:do { /ip firewall filter add ${fwd} place-before=0 } on-error={ /ip firewall filter add ${fwd} }`,
  ].join("\n");
  $("#nNatNote").innerHTML = (ssl
    ? "Chỉ máy trong address-list <code>RosPatrol</code> (DDNS nhà, đã có từ lúc dán lệnh API-SSL) mới vào được cổng này."
    : "Đi qua đường hầm WireGuard, chỉ mạng nhà vào được.")
    + " Dán lại nhiều lần không sao, lệnh tự xoá rule cũ cùng tên. Nhớ bật SNMP và bấm lưu community bên AP.";
  step.classList.remove("hidden");
}
$("#nNatRouter").onchange = () => natCmd(true);
$("#nNatIp").oninput = () => natCmd(false);
$("#nCustomer").addEventListener("change", () => { if (S.formKind === "ap") { natRouters(null); natCmd(false); } });
$("#nasForm").elements.port.addEventListener("input", () => { if (!$("#nNat").classList.contains("hidden")) natCmd(false); });
$("#nasForm").elements.name.addEventListener("input", () => { if (!$("#nNat").classList.contains("hidden")) natCmd(false); });
$("#nNatCopy").onclick = async (e) => {
  const pre = $("#nNatCmd"), b = e.target;
  const ok = await copyText(pre.textContent);
  if (!ok) { const range = document.createRange(); range.selectNodeContents(pre); const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range); }
  b.textContent = ok ? "Đã copy" : "Bấm Ctrl+C"; setTimeout(() => (b.textContent = "Copy"), 1800);
};
function nasData() {
  const f = $("#nasForm"), o = {};
  for (const k of NAS_F) o[k] = f.elements[k].value.trim();
  for (const k of ["enabled", "alerts"]) o[k] = f.elements[k].checked;
  o.kind = S.formKind || "nas";
  return o;
}
$$("[data-nclose]").forEach((b) => b.onclick = () => $("#nasModal").classList.add("hidden"));
$("#nTest").onclick = async (e) => {
  const out = $("#nResult");
  e.target.disabled = true;
  out.className = "test-line"; out.textContent = "Đang thử…";
  try {
    const r = await api("POST", "/api/nas/test", { ...nasData(), id: S.editingNas?.id });
    if (r.ok && S.formKind === "ap") {
      out.className = "test-line ok";
      out.textContent = `✓ Đọc được: ${[r.vendor_name, r.name, r.model, r.os].filter(Boolean).join(" · ")}`
        + (r.aps ? ` · ${r.aps} AP · ${r.clients} client` : "") + ` · ${r.ms} ms`
        + (r.not_vc ? " — đây là AP thường, không phải Virtual Controller: hãy nhập VC IP của cụm." : "")
        + (r.vendor === "generic" ? " (chưa có bộ đọc riêng cho hãng này: chỉ có uptime, CPU/RAM, băng thông cổng)" : "");
    } else if (r.ok) { out.className = "test-line ok"; out.textContent = `✓ Đọc được: ${[r.name, r.model, r.os].filter(Boolean).join(" · ")}${r.disks ? ` · ${r.disks} ổ` : ""} · ${r.ms} ms${r.vendor === "generic" ? " (không phải Synology: chỉ có CPU, RAM, dung lượng, mạng)" : ""}`; }
    else { out.className = "test-line bad"; out.textContent = "✗ " + r.error; }
  } catch (err) { out.className = "test-line bad"; out.textContent = "✗ " + err.message; }
  e.target.disabled = false;
};
$("#nasForm").onsubmit = async (e) => {
  e.preventDefault();
  try {
    if (S.editingNas) await api("PUT", `/api/nas/${S.editingNas.id}`, nasData());
    else await api("POST", "/api/nas", nasData());
    $("#nasModal").classList.add("hidden");
    toast(S.editingNas ? "Đã lưu" : `Đã thêm ${S.formKind === "ap" ? "AP" : "NAS"}, đang đọc số liệu…`);
    setTimeout(loadOverview, 300);
    setTimeout(() => { loadOverview(); if (S.open) refreshDrawer(); }, 2500);
  } catch (err) { $("#nResult").className = "test-line bad"; $("#nResult").textContent = err.message; }
};
$("#nDelete").onclick = async () => {
  const n = S.editingNas;
  if (!n || !confirm(`Xoá ${n.kind === "ap" ? "AP" : "NAS"} "${n.name}" cùng toàn bộ lịch sử?`)) return;
  try { await api("DELETE", `/api/nas/${n.id}`); $("#nasModal").classList.add("hidden"); closeDrawer(); loadOverview(); toast("Đã xoá"); }
  catch (err) { toast(err.message); }
};

// ---------------- nhật ký & cài đặt ----------------
async function loadEvents() {
  const c = $("#evCust").value;
  const evs = await api("GET", `/api/events?limit=300${c ? "&customer=" + c : ""}`);
  $("#eventList").innerHTML = evs.length ? evs.map((e) => `<div class="ev">
      <span class="t">${fmtTime(e.ts)}</span><span class="r">${esc(e.kind === "self" ? "RosPatrol" : (e.router_name || "(đã xoá)"))}</span>
      <span class="msg"><i class="dot ${e.level}"></i>${esc(e.message)}</span></div>`).join("")
    : `<p class="muted">Chưa có sự kiện nào.</p>`;
}
$("#evCust").onchange = loadEvents;

function renderSettings() {
  const i = S.info;
  $("#verTag").textContent = `${i.app} ${i.version}`;
  const rows = [
    ["Chu kỳ đọc", i.poll_interval + " giây", "POLL_INTERVAL"],
    ["Báo mất kết nối sau", i.down_after + " lần đọc lỗi liên tiếp", "DOWN_AFTER"],
    ["Ngưỡng CPU", i.cpu_alert + "% (3 lần liên tiếp)", "CPU_ALERT"],
    ["Ngưỡng nhiệt độ", i.temp_alert + "°C", "TEMP_ALERT"],
    ["NAS: nhiệt độ / ổ cứng / volume đầy", `${i.nas_temp_alert}°C · ${i.disk_temp_alert}°C · ${i.vol_alert}%`, "NAS_TEMP_ALERT / DISK_TEMP_ALERT / VOLUME_ALERT"],
    ["AP: nghẽn kênh / quá đông", `${i.ap_util_alert}% · ${i.ap_client_alert ? i.ap_client_alert + " client/AP" : "tắt"} (3 lần liên tiếp)`, "AP_UTIL_ALERT / AP_CLIENT_ALERT"],
    ["Bản tin sáng", i.digest_time ? "gửi lúc " + i.digest_time : "tắt", "DIGEST_TIME"],
    ["Giữ lịch sử", i.retention_days + " ngày", "RETENTION_DAYS"],
    ["User mặc định", i.default_user || "(chưa đặt)", "ROUTER_USER / ROUTER_PASS"],
    ["Kênh thông báo", i.channels?.length ? i.channels.join(", ") : "chưa cấu hình", "TELEGRAM_* / GOTIFY_*"],
    ["Mật khẩu giao diện", i.auth ? "có" : "không (ai vào được web là xem được)", "ROSPATROL_PASSWORD"],
  ];
  $("#settingsBox").innerHTML = rows.map(([k, v, env]) =>
    `<div class="k">${k}</div><div class="v">${esc(v)} <span class="muted small" style="font-weight:400">· ${env}</span></div>`).join("");
  const u = i.default_user || "rospatrol";
  $("#rosSnippet").textContent =
`/user group add name=monitor policy=api,read,test
/user add name=${u} group=monitor password=DOI_MAT_KHAU address=IP_MAY_CHAY_ROSPATROL/32
/ip service set api disabled=no port=8728 address=IP_MAY_CHAY_ROSPATROL/32`;
}

// ---------------- tài khoản xem cho khách ----------------
function techBannerHTML(t, customer) {
  if (!t || !(t.company || t.name || t.phone)) return "";
  const tel = (t.phone || "").replace(/[^\d+]/g, "");
  const zalo = (t.zalo || t.phone || "").replace(/[^\d]/g, "");
  return `<div class="tech-banner">
    <div class="tb-main">${t.company ? `<b>${esc(t.company)}</b> lắp đặt và theo dõi hệ thống` : "Hệ thống được theo dõi"}${customer ? ` của <b>${esc(customer)}</b>` : ""}.</div>
    ${t.name || t.phone ? `<div class="tb-line"><span>Cần hỗ trợ liên hệ${t.name ? ` KTV <b>${esc(t.name)}</b>` : ""}:</span>
      ${tel ? `<a class="btn small" href="tel:${esc(tel)}">Gọi ${esc(t.phone)}</a>` : ""}
      ${zalo ? `<a class="btn small" href="https://zalo.me/${esc(zalo)}" target="_blank" rel="noopener">Zalo</a>` : ""}</div>` : ""}
    ${t.note ? `<div class="muted small">${esc(t.note)}</div>` : ""}
  </div>`;
}
// khách tự mở báo cáo tháng của mình (mặc định tháng trước, trong trang có ô chọn tháng)
function viewerReportBar() {
  if (!S.info.customer_id) return "";
  const d = new Date();
  d.setDate(0);
  const m = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
  return `<div class="tb-report"><a class="btn small" href="/report?customer=${S.info.customer_id}&month=${m}" target="_blank" rel="noopener">Báo cáo tháng ${d.getMonth() + 1}/${d.getFullYear()}</a></div>`;
}
function renderTechBanner() {
  const box = $("#techBanner");
  box.innerHTML = isViewer() ? techBannerHTML(S.info.tech, S.info.customer) + viewerReportBar() : "";
  box.classList.toggle("hidden", !box.innerHTML);
}

// ---------------- việc đã làm ở từng khách ----------------
const todayStr = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const fmtDay = (s) => s.split("-").reverse().join("/");
function workReset() {
  S.workEdit = null;
  const f = $("#workForm");
  f.reset();
  f.elements.day.value = todayStr();
  $("#wkSave").textContent = "Ghi";
  $("#wkCancel").classList.add("hidden");
  $("#wkErr").textContent = "";
}
async function openWork(c) {
  S.workCust = c;
  $("#wkTitle").textContent = `Công việc · ${c.name}`;
  workReset();
  $("#workModal").classList.remove("hidden");
  await loadWork();
}
async function loadWork() {
  const list = await api("GET", `/api/worklog?customer=${S.workCust.id}`);
  S.workList = list;
  $("#wkList").innerHTML = list.length ? list.map((w) => `<div class="v-row" data-id="${w.id}">
      <div class="grow"><b>${fmtDay(w.day)}</b>${w.author ? ` <span class="muted small">· ${esc(w.author)}</span>` : ""}<div class="small wk-text">${esc(w.text)}</div></div>
      <button class="btn small" data-wkact="edit">Sửa</button>
      <button class="btn small danger ghost" data-wkact="del">Xoá</button></div>`).join("")
    : `<p class="muted small">Chưa ghi việc nào cho khách này.</p>`;
}
$("#workForm").onsubmit = async (e) => {
  e.preventDefault();
  $("#wkErr").textContent = "";
  const body = { day: e.target.day.value, text: e.target.text.value };
  try {
    if (S.workEdit) await api("PUT", `/api/worklog/${S.workEdit}`, body);
    else await api("POST", "/api/worklog", { ...body, customer_id: S.workCust.id });
    toast(S.workEdit ? "Đã sửa" : "Đã ghi");
    workReset();
    loadWork();
  } catch (err) { $("#wkErr").textContent = err.message; }
};
$("#wkList").onclick = async (e) => {
  const b = e.target.closest("[data-wkact]");
  if (!b) return;
  const id = +b.closest(".v-row").dataset.id, w = S.workList.find((x) => x.id === id);
  if (b.dataset.wkact === "edit") {
    S.workEdit = id;
    const f = $("#workForm");
    f.elements.day.value = w.day;
    f.elements.text.value = w.text;
    $("#wkSave").textContent = "Lưu";
    $("#wkCancel").classList.remove("hidden");
    f.elements.text.focus();
    return;
  }
  if (!confirm(`Xoá việc ngày ${fmtDay(w.day)}?`)) return;
  try { await api("DELETE", `/api/worklog/${id}`); if (S.workEdit === id) workReset(); loadWork(); }
  catch (err) { toast(err.message); }
};
$("#wkCancel").onclick = workReset;
$$("[data-wkclose]").forEach((b) => b.onclick = () => $("#workModal").classList.add("hidden"));

async function openViewers(c) {
  S.viewCust = c;
  $("#vTitle").textContent = `Tài khoản xem · ${c.name}`;
  $("#vCreds").classList.add("hidden");
  $("#vErr").textContent = "";
  const f = $("#viewerForm");
  f.reset();
  f.elements.username.value = slugify(c.name);
  $("#viewModal").classList.remove("hidden");
  await loadViewers();
}
function slugify(s) {
  return s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/gi, "d").toLowerCase()
    .replace(/[^a-z0-9]+/g, "").slice(0, 20) || "khach";
}
async function loadViewers() {
  const list = await api("GET", `/api/viewers?customer=${S.viewCust.id}`);
  $("#vList").innerHTML = list.length ? list.map((v) => `<div class="v-row" data-id="${v.id}">
      <div class="grow"><b>${esc(v.username)}</b>${v.enabled ? "" : ` <span class="badge">Đã khoá</span>`}
        <div class="muted small">${v.last_login ? "Vào lần cuối " + fmtAgo(v.last_login) : "Chưa đăng nhập lần nào"}</div></div>
      <button class="btn small" data-vact="reset">Đặt lại mật khẩu</button>
      <button class="btn small" data-vact="toggle">${v.enabled ? "Khoá" : "Mở khoá"}</button>
      <button class="btn small danger ghost" data-vact="del">Xoá</button></div>`).join("")
    : `<p class="muted small">Khách này chưa có tài khoản xem.</p>`;
}
function showCreds(user, pw) {
  const txt = `Xem tình trạng mạng tại: ${location.origin}\nTên đăng nhập: ${user}\nMật khẩu: ${pw}`;
  $("#vCredsText").textContent = txt;
  $("#vCreds").classList.remove("hidden");
}
$("#vCopy").onclick = async () => {
  try { await navigator.clipboard.writeText($("#vCredsText").textContent); toast("Đã chép, dán vào Zalo gửi khách"); }
  catch { toast("Không chép được, bấm giữ để chép tay"); }
};
$("#viewerForm").onsubmit = async (e) => {
  e.preventDefault();
  $("#vErr").textContent = "";
  try {
    const r = await api("POST", "/api/viewers", { username: e.target.username.value, password: e.target.password.value, customer_id: S.viewCust.id });
    showCreds(r.username, r.password);
    e.target.password.value = "";
    loadViewers();
  } catch (err) { $("#vErr").textContent = err.message; }
};
$("#vList").onclick = async (e) => {
  const b = e.target.closest("[data-vact]");
  if (!b) return;
  const row = b.closest(".v-row"), id = +row.dataset.id, name = row.querySelector("b").textContent;
  try {
    if (b.dataset.vact === "reset") {
      if (!confirm(`Tạo mật khẩu mới cho ${name}? Mật khẩu cũ sẽ hết dùng được.`)) return;
      const r = await api("PUT", `/api/viewers/${id}`, { reset_password: true });
      showCreds(r.username, r.password);
    }
    if (b.dataset.vact === "toggle") await api("PUT", `/api/viewers/${id}`, { enabled: b.textContent !== "Khoá" });
    if (b.dataset.vact === "del") { if (!confirm(`Xoá tài khoản ${name}?`)) return; await api("DELETE", `/api/viewers/${id}`); }
    loadViewers();
  } catch (err) { toast(err.message); }
};
$$("[data-vclose]").forEach((b) => b.onclick = () => $("#viewModal").classList.add("hidden"));

// ---------------- tài khoản kỹ thuật (admin quản lý ở tab Cài đặt) ----------------
async function loadTechAccounts() {
  let list = [];
  try { list = await api("GET", "/api/techs"); } catch { return; }
  $("#techList").innerHTML = list.length ? list.map((t) => `<div class="v-row" data-id="${t.id}">
      <div class="grow"><b>${esc(t.username)}</b>${t.name ? ` · ${esc(t.name)}` : ""}${t.phone ? ` · ${esc(t.phone)}` : ""}${t.enabled ? "" : ` <span class="badge">Đã khoá</span>`}
        <div class="muted small">${t.last_login ? "Vào lần cuối " + fmtAgo(t.last_login) : "Chưa đăng nhập lần nào"}</div></div>
      <button class="btn small" data-tact="reset">Đặt lại mật khẩu</button>
      <button class="btn small" data-tact="toggle">${t.enabled ? "Khoá" : "Mở khoá"}</button>
      <button class="btn small danger ghost" data-tact="remove">Xoá</button></div>`).join("")
    : `<p class="muted small">Chưa có tài khoản kỹ thuật nào.</p>`;
}
function showTechCreds(user, pw) {
  $("#techCredsText").textContent = `RosPatrol: ${location.origin}\nTên đăng nhập: ${user}\nMật khẩu: ${pw}`;
  $("#techCreds").classList.remove("hidden");
}
$("#techCopy").onclick = async () => {
  try { await navigator.clipboard.writeText($("#techCredsText").textContent); toast("Đã chép"); }
  catch { toast("Không chép được, bấm giữ để chép tay"); }
};
$("#techAdd").onclick = async () => {
  const f = $("#techAccForm");
  $("#techAccErr").textContent = "";
  try {
    const r = await api("POST", "/api/techs", {
      username: f.username.value, name: f.elements.name.value, phone: f.phone.value, password: f.password.value });
    showTechCreds(r.username, r.password);
    f.reset();
    loadTechAccounts();
  } catch (err) { $("#techAccErr").textContent = err.message; }
};
$("#techList").onclick = async (e) => {
  const b = e.target.closest("[data-tact]");
  if (!b) return;
  const row = b.closest(".v-row"), id = +row.dataset.id, name = row.querySelector("b").textContent;
  try {
    if (b.dataset.tact === "reset") {
      if (!confirm(`Tạo mật khẩu mới cho ${name}? Mật khẩu cũ sẽ hết dùng được.`)) return;
      const r = await api("PUT", `/api/techs/${id}`, { reset_password: true });
      showTechCreds(r.username, r.password);
    }
    if (b.dataset.tact === "toggle") await api("PUT", `/api/techs/${id}`, { enabled: b.textContent !== "Khoá" });
    if (b.dataset.tact === "remove") {
      if (!confirm(`Xoá tài khoản ${name}?`)) return;
      await api("DELETE", `/api/techs/${id}`);
    }
    loadTechAccounts();
  } catch (err) { toast(err.message); }
};


// ---------- công ty trên báo cáo tháng ----------
const CO_FIELDS = ["legal_name", "tax", "address", "phone", "email", "website"];
let coLogo = null;  // null = không đổi; "" = xoá; "data:..." = logo mới
function coPreviewHTML(c, logo) {
  if (!c.legal_name && !logo) return `<p class="muted small">Chưa điền.</p>`;
  return `<div class="co-head">${logo ? `<img src="${esc(logo)}" alt="">` : ""}<div>
    <b>${esc(c.legal_name || "")}</b>
    ${c.tax ? `<div>MST: ${esc(c.tax)}</div>` : ""}${c.address ? `<div>Địa chỉ: ${esc(c.address)}</div>` : ""}
    ${c.phone ? `<div>Điện thoại: ${esc(c.phone)}</div>` : ""}${c.email ? `<div>Email: ${esc(c.email)}</div>` : ""}</div></div>`;
}
async function loadCompany() {
  const c = await api("GET", "/api/company");
  const f = $("#coForm");
  for (const k of CO_FIELDS) f.elements[k].value = c[k] || "";
  coLogo = null;
  $("#coPreview").innerHTML = coPreviewHTML(c, c.logo);
}
function shrinkImage(file, max = 360) {
  return new Promise((ok, bad) => {
    if (file.type === "image/svg+xml") {
      const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = bad; r.readAsDataURL(file); return;
    }
    const img = new Image();
    img.onload = () => {
      const k = Math.min(1, max / Math.max(img.width, img.height));
      const cv = document.createElement("canvas");
      cv.width = Math.round(img.width * k); cv.height = Math.round(img.height * k);
      cv.getContext("2d").drawImage(img, 0, 0, cv.width, cv.height);
      ok(cv.toDataURL("image/png"));
      URL.revokeObjectURL(img.src);
    };
    img.onerror = bad;
    img.src = URL.createObjectURL(file);
  });
}
$("#coForm").elements.logofile.onchange = async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  coLogo = await shrinkImage(file);
  const f = $("#coForm"), c = {};
  for (const k of CO_FIELDS) c[k] = f.elements[k].value;
  $("#coPreview").innerHTML = coPreviewHTML(c, coLogo);
};
$("#coLogoDel").onclick = () => {
  coLogo = "";
  const f = $("#coForm"), c = {};
  for (const k of CO_FIELDS) c[k] = f.elements[k].value;
  $("#coPreview").innerHTML = coPreviewHTML(c, "");
};
$("#coSave").onclick = async () => {
  const f = $("#coForm"), o = {};
  for (const k of CO_FIELDS) o[k] = f.elements[k].value;
  if (coLogo !== null) o.logo = coLogo;
  try { await api("PUT", "/api/company", o); toast("Đã lưu"); loadCompany(); } catch (err) { toast(err.message); }
};

async function loadTech() {
  const t = await api("GET", "/api/tech");
  const f = $("#techForm");
  for (const k of ["company", "name", "phone", "zalo", "note"]) f.elements[k].value = t[k] || "";
  $("#techPreview").innerHTML = techBannerHTML(t, "Tên khách") || `<p class="muted small">Chưa điền, khách sẽ không thấy khung liên hệ.</p>`;
}
$("#techSave").onclick = async () => {
  const f = $("#techForm"), o = {};
  for (const k of ["company", "name", "phone", "zalo", "note"]) o[k] = f.elements[k].value;
  try { await api("PUT", "/api/tech", o); toast("Đã lưu"); loadTech(); } catch (err) { toast(err.message); }
};

async function loadRosMin() {
  const m = await api("GET", "/api/ros_min");
  const f = $("#rosForm");
  for (const k of ["6", "7"]) f.elements[k].value = m[k] || "";
}
$("#rosSave").onclick = async () => {
  const f = $("#rosForm"), o = {};
  for (const k of ["6", "7"]) o[k] = f.elements[k].value.trim();
  try { await api("PUT", "/api/ros_min", o); toast("Đã lưu"); loadRosMin(); } catch (err) { toast(err.message); }
};

// ---------------- đăng nhập ----------------
function showLogin() {
  $("#app").classList.add("hidden");
  $("#login").classList.remove("hidden");
}
$("#loginForm").onsubmit = async (e) => {
  e.preventDefault();
  try {
    await api("POST", "/api/login", { username: e.target.username.value, password: e.target.password.value });
    $("#login").classList.add("hidden");
    start();
  } catch (err) { $("#loginErr").textContent = err.message; }
};

// ---------------- sự kiện giao diện ----------------
function setTab(t, fromBack) {
  if (!fromBack && window.tabNav) window.tabNav(t);
  if (S.custTemp && (t === "routers" || fromBack)) {
    S.custTemp = false;
    S.cust = "";
    $("#custFilter").value = "";
    renderGroups();
  }
  S.tab = t;
  $$(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === t));
  for (const n of ["routers", "customers", "events", "settings"]) $("#tab-" + n).classList.toggle("hidden", n !== t);
  if (t === "events") loadEvents();
  if (t === "settings") { renderSettings(); loadWgSettings(); loadSslSettings(); loadPushSettings(); loadTech(); loadCompany(); loadTechAccounts(); loadRosMin(); }
  if (t === "customers") renderCustomers();
}
$$(".tabs button").forEach((b) => b.onclick = () => setTab(b.dataset.tab));
$("#search").oninput = (e) => { S.search = e.target.value; renderGroups(); };
$("#custFilter").onchange = (e) => { S.cust = e.target.value; S.custTemp = false; renderGroups(); };
function setFilter(f) {
  S.filter = f;
  $$("#filter button").forEach((b) => b.classList.toggle("on", b.dataset.f === f));
  renderGroups();
}
$("#filter").onclick = (e) => { const b = e.target.closest("button"); if (b) setFilter(b.dataset.f); };
$("#summary").onclick = (e) => { const s = e.target.closest(".stat"); if (s) setFilter(s.dataset.f); };
$("#groups").onclick = (e) => { const c = e.target.closest(".card"); if (c) openDrawer(+c.dataset.id, c.dataset.kind); };
$("#addBtn").onclick = (e) => { e.stopPropagation(); $("#addMenu").classList.toggle("hidden"); };
$("#addMenu").onclick = (e) => {
  const b = e.target.closest("[data-add]");
  if (!b) return;
  $("#addMenu").classList.add("hidden");
  if (b.dataset.add === "nas" || b.dataset.add === "ap") openNasForm(null, b.dataset.add); else openForm();
};
document.addEventListener("click", (e) => { if (!e.target.closest(".add-wrap")) $("#addMenu").classList.add("hidden"); });
$$("[data-close]").forEach((b) => b.onclick = closeDrawer);
$$("[data-mclose]").forEach((b) => b.onclick = closeForm);
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const open = ["#wgModal", "#tModal", "#custModal", "#modal", "#nasModal", "#viewModal", "#workModal"].find((s) => !$(s).classList.contains("hidden"));
  if (open) $(open).classList.add("hidden"); else closeDrawer();
});
$("#dPoll").onclick = async (e) => {
  e.target.disabled = true;
  try { await api("POST", `${apiBase()}/poll`); await refreshDrawer(); loadOverview(); toast("Đã đọc lại"); }
  catch (err) { toast(err.message); }
  e.target.disabled = false;
};
$("#dEdit").onclick = () => (S.openKind === "nas" ? openNasForm(openObj()) : openForm(openObj()));
$("#mTest").onclick = async (e) => {
  const out = $("#testResult");
  e.target.disabled = true;
  out.className = "test-line"; out.textContent = "Đang thử…";
  try {
    const r = await api("POST", "/api/test", { ...formData(), id: S.editing?.id });
    if (r.ok) { out.className = "test-line ok"; out.textContent = `✓ Kết nối được: ${r.identity} · ${r.model} · RouterOS ${r.version}${r.ms ? " · " + r.ms + " ms" : ""}`; }
    else { out.className = "test-line bad"; out.textContent = "✗ " + r.error; }
  } catch (err) { out.className = "test-line bad"; out.textContent = "✗ " + err.message; }
  e.target.disabled = false;
};
$("#routerForm").onsubmit = async (e) => {
  e.preventDefault();
  const data = formData();
  if (!S.editing && ["wireguard", "ssl", "push"].includes(S.conn)) {
    try {
      const res = await api("POST", `/api/${{ ssl: "ssl", wireguard: "wg", push: "push" }[S.conn]}/routers`, data);
      closeForm();
      showWg(res);
      loadOverview();
    } catch (err) { $("#testResult").className = "test-line bad"; $("#testResult").textContent = err.message; }
    return;
  }
  try {
    if (S.editing) await api("PUT", `/api/routers/${S.editing.id}`, data);
    else await api("POST", "/api/routers", data);
    closeForm();
    toast(S.editing ? "Đã lưu" : "Đã thêm router, đang đọc số liệu…");
    setTimeout(loadOverview, 300);
    setTimeout(() => { loadOverview(); if (S.open) refreshDrawer(); }, 2500);
  } catch (err) { $("#testResult").className = "test-line bad"; $("#testResult").textContent = err.message; }
};
$("#mDelete").onclick = async () => {
  const r = S.editing;
  if (!r || !confirm(`Xoá router "${r.name}" cùng toàn bộ lịch sử?`)) return;
  try { await api("DELETE", `/api/routers/${r.id}`); closeForm(); closeDrawer(); loadOverview(); toast("Đã xoá"); }
  catch (err) { toast(err.message); }
};
async function settingsAction(btn, fn) {
  btn.disabled = true;
  try { await fn(); } catch (err) { $("#notifyResult").textContent = err.message; }
  btn.disabled = false;
}
$("#notifyTest").onclick = (e) => settingsAction(e.target, async () => {
  const r = await api("POST", "/api/notify-test");
  $("#notifyResult").textContent = Object.entries(r).map(([k, v]) => `${k}: ${v}`).join(" · ");
});
$("#digestPreview").onclick = (e) => settingsAction(e.target, async () => {
  const r = await api("GET", "/api/digest");
  $("#digestBox").textContent = r.title + "\n\n" + r.body;
  $("#digestBox").classList.remove("hidden");
});
$("#digestSend").onclick = (e) => settingsAction(e.target, async () => {
  const r = await api("POST", "/api/digest");
  $("#digestBox").textContent = r.title + "\n\n" + r.body;
  $("#digestBox").classList.remove("hidden");
  $("#notifyResult").textContent = "Đã gửi: " + Object.entries(r.sent || {}).map(([k, v]) => `${k}: ${v}`).join(" · ");
});
$("#reportNotice").onclick = (e) => settingsAction(e.target, async () => {
  const r = await api("POST", "/api/report/notice");
  $("#notifyResult").textContent = `Đã gửi tin báo cáo tháng ${r.month.split("-").reverse().join("/")}` +
    (r.base ? "" : " (chưa biết địa chỉ web nên link chưa bấm được)");
});
$("#logoutBtn").onclick = async () => { await api("POST", "/api/logout"); location.reload(); };

// ---------------- khởi động ----------------
let timer;
async function start() {
  try { S.info = await api("GET", "/api/info"); } catch { return; }
  $$(".app-name").forEach((el) => el.textContent = S.info.app);
  document.title = S.info.app;
  $("#app").classList.remove("hidden");
  $("#demoTag").classList.toggle("hidden", !S.info.demo);
  $("#logoutBtn").classList.toggle("hidden", !S.info.auth);
  document.body.classList.toggle("viewer", isViewer());
  document.body.classList.toggle("tech", isTech());
  renderTechBanner();
  await loadOverview();
  clearInterval(timer);
  timer = setInterval(() => {
    if (document.hidden) return;
    loadOverview();
    const modalOpen = ["#wgModal", "#tModal", "#custModal", "#modal", "#nasModal", "#viewModal", "#workModal"].some((s) => !$(s).classList.contains("hidden"));
    if (S.open && !modalOpen) refreshDrawer();
    if (S.tab === "events") loadEvents();
  }, 10000);
}
start();

// ---------------- nút Back của điện thoại / trình duyệt ----------------
// Mỗi bảng (chi tiết router/NAS, các form) và mỗi lần rời tab Tổng quan thì thêm một mục vào lịch sử trình duyệt.
// Bấm Back sẽ đóng bảng trên cùng thay vì rời trang. Đóng bằng ✕ / Esc thì tự lùi lịch sử theo.
(() => {
  const stack = [];
  let ignore = 0, pending = 0;
  const flush = () => { if (pending) { ignore += pending; history.go(-pending); pending = 0; } };
  const closers = { drawer: () => closeDrawer(), "@tab": () => setTab("routers", true) };
  const drop = (id) => {
    const i = stack.lastIndexOf(id);
    if (i < 0) return; // đóng do bấm Back, lịch sử đã lùi rồi
    if (i === stack.length - 1) {
      stack.pop();
      pending++;
      queueMicrotask(flush);
    } else stack.splice(i, 1);
  };
  // Tab Khách hàng / Nhật ký / Cài đặt cũng là một "lớp": Back thì về Tổng quan.
  window.tabNav = (t) => {
    const has = stack.includes("@tab");
    if (t !== "routers" && !has) { stack.push("@tab"); history.pushState({ rpLayer: "@tab" }, ""); }
    else if (t === "routers" && has) drop("@tab");
  };
  window.addEventListener("popstate", () => {
    if (ignore > 0) { ignore--; return; }
    const id = stack.pop();
    if (!id) return;
    (closers[id] || (() => $("#" + id).classList.add("hidden")))();
  });
  const watch = (el) => {
    let open = !el.classList.contains("hidden");
    new MutationObserver(() => {
      const now = !el.classList.contains("hidden");
      if (now === open) return;
      open = now;
      if (now) {
        stack.push(el.id);
        history.pushState({ rpLayer: el.id }, "");
      } else drop(el.id);
    }).observe(el, { attributes: true, attributeFilter: ["class"] });
  };
  ["drawer", "modal", "nasModal", "custModal", "tModal", "wgModal", "viewModal", "workModal"].forEach((id) => { const el = $("#" + id); if (el) watch(el); });
})();

// ---------------- cài lên điện thoại như app (PWA) ----------------
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
let installEvt = null;
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  installEvt = e;
  $("#installBtn").classList.remove("hidden");
});
$("#installBtn").onclick = async () => {
  if (!installEvt) return;
  installEvt.prompt();
  await installEvt.userChoice;
  installEvt = null;
  $("#installBtn").classList.add("hidden");
};
window.addEventListener("appinstalled", () => $("#installBtn").classList.add("hidden"));
