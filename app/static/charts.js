"use strict";
/* Biểu đồ của RosPatrol (SVG thuần, không thư viện).
   - Trục X cố định theo khoảng đang xem (now - range → now), nên các biểu đồ thẳng hàng nhau
     và đoạn mất số liệu hiện ra là khoảng trống, không bị nối liền.
   - Rê chuột (hoặc chạm trên điện thoại) ở một biểu đồ: đường dọc hiện trên mọi biểu đồ cùng lúc,
     tooltip liệt kê mọi đường ở mốc đó.
   - Băng thông vẽ 2 chiều: tải xuống phía trên, tải lên phía dưới trục 0. */
const Charts = (() => {
  const NS = "http://www.w3.org/2000/svg";
  let charts = [];
  let hoverT = null;
  let uid = 0;
  const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => redrawAll()) : null;

  const pad2 = (n) => String(n).padStart(2, "0");
  const hm = (t) => { const d = new Date(t * 1000); return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`; };
  const dm = (t) => { const d = new Date(t * 1000); return `${pad2(d.getDate())}/${pad2(d.getMonth() + 1)}`; };
  const tzOff = () => -new Date().getTimezoneOffset() * 60;

  function el(tag, attrs = {}, parent) {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (parent) parent.appendChild(e);
    return e;
  }
  function niceStep(span, count) {
    const raw = span / Math.max(1, count);
    const p = Math.pow(10, Math.floor(Math.log10(raw || 1)));
    for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= raw) return m * p;
    return 10 * p;
  }
  // các bước chia trục thời gian (giây)
  const TSTEPS = [300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 345600];

  /* Chèn null vào chỗ thiếu số liệu (khoảng cách > 2,5 bucket) để đường bị ngắt. */
  function withGaps(rows, bucket) {
    const out = [];
    for (let i = 0; i < rows.length; i++) {
      if (i && rows[i].t - rows[i - 1].t > bucket * 2.5) out.push({ t: rows[i - 1].t + bucket, gap: true });
      out.push(rows[i]);
    }
    return out;
  }

  function bsearch(times, t) {
    let lo = 0, hi = times.length - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (times[m] < t) lo = m; else hi = m; }
    return Math.abs(times[lo] - t) <= Math.abs(times[hi] - t) ? lo : hi;
  }

  /* ---------- biểu đồ đường / vùng ----------
     opt: { rows, bucket, domain:[t0,t1], series:[{key,name,color,area,down}], fmt, yMax, yMinMax,
            thresholds:[{v,label,cls}], legend: phần tử chứa chú thích } */
  function line(host, opt) {
    const c = { host, opt, kind: "line", lastW: host.clientWidth };
    c.draw = () => drawLine(c);
    charts.push(c);
    if (ro) ro.observe(host);
    c.draw();
    return c;
  }

  function drawLine(c) {
    const { host, opt } = c;
    const rows = withGaps(opt.rows, opt.bucket);
    const times = rows.map((r) => r.t);
    const [t0, t1] = opt.domain;
    const W = Math.max(200, host.clientWidth), H = host.clientHeight || 160;
    const mirror = opt.series.some((s) => s.down);
    const val = (s, r) => (r.gap || r[s.key] == null ? null : +r[s.key]);

    let top = 0, bot = 0, lo = Infinity;
    for (const s of opt.series) for (const r of rows) {
      const v = val(s, r);
      if (v == null) continue;
      if (s.down) bot = Math.max(bot, v); else { top = Math.max(top, v); lo = Math.min(lo, v); }
    }
    for (const th of opt.thresholds || []) top = Math.max(top, th.v);
    if (opt.yMax != null) top = opt.yMax;
    else top = Math.max(top * 1.08, opt.yMinMax || 1e-9);
    bot *= mirror ? 1.08 : 0;
    if (mirror && !bot) bot = top * 0.25;
    let step = niceStep(top + bot, H < 140 ? 3 : 4);
    const yTopOf = (t, st) => (opt.yMax != null ? opt.yMax : Math.ceil(t / st) * st);
    let yTop = yTopOf(top, step);
    let yBot = mirror ? -Math.ceil(bot / step) * step : 0;
    if (opt.autoMin && lo < Infinity) {
      // nhiệt độ: không bắt đầu từ 0 để thấy rõ dao động
      const st2 = niceStep(Math.max(top - lo, 5), H < 140 ? 3 : 4);
      yBot = Math.max(0, Math.floor((lo - (top - lo) * 0.15) / st2) * st2);
      step = st2;
    }
    if (opt.autoMin) yTop = yTopOf(top, step);
    const ticks = [];
    for (let v = yBot; v <= yTop + step / 1e6; v += step) ticks.push(+v.toFixed(10));

    const labW = Math.max(...ticks.map((v) => opt.fmt(Math.abs(v)).length)) * 6.4 + 10;
    const L = Math.max(34, labW), R = 10, T = 8, B = 22;
    const x = (t) => L + ((t - t0) / Math.max(1, t1 - t0)) * (W - L - R);
    const y = (v) => T + (1 - (v - yBot) / (yTop - yBot || 1)) * (H - T - B);
    c.x = x; c.y = y; c.L = L; c.R = R; c.T = T; c.B = B; c.W = W; c.H = H;
    c.times = times; c.rows = rows; c.val = val;

    host.innerHTML = "";
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img" }, host);
    const id = "g" + ++uid;
    const defs = el("defs", {}, svg);
    // lưới ngang + nhãn trục Y
    for (const v of ticks) {
      el("line", { class: v === 0 && mirror ? "gl zero" : "gl", x1: L, x2: W - R, y1: y(v), y2: y(v) }, svg);
      const tx = el("text", { class: "ax", x: L - 7, y: y(v) + 3.5, "text-anchor": "end" }, svg);
      tx.textContent = opt.fmt(Math.abs(v));
    }
    // nhãn trục X: mốc tròn theo giờ địa phương
    const want = Math.max(3, Math.floor((W - L - R) / 60));
    const tstep = TSTEPS.find((s) => (t1 - t0) / s <= want) || TSTEPS[TSTEPS.length - 1];
    const off = tzOff();
    for (let t = Math.ceil((t0 + off) / tstep) * tstep - off; t <= t1; t += tstep) {
      const xx = x(t);
      if (xx < L + 14 || xx > W - R - 14) continue;
      const midnight = ((t + off) % 86400) === 0;
      const tx = el("text", { class: "ax" + (midnight && tstep < 86400 ? " strong" : ""), x: xx, y: H - 6, "text-anchor": "middle" }, svg);
      tx.textContent = tstep >= 86400 || midnight ? dm(t) : hm(t);
    }
    // ngưỡng cảnh báo
    let lastLab = null;
    for (const th of [...(opt.thresholds || [])].sort((a, b) => b.v - a.v)) {
      if (th.v > yTop || th.v < yBot) continue;
      el("line", { class: "thr " + (th.cls || ""), x1: L, x2: W - R, y1: y(th.v), y2: y(th.v) }, svg);
      // 2 ngưỡng sát nhau: nhãn sau đặt dưới đường
      let ly = y(th.v) - 4;
      if (lastLab != null && ly - lastLab < 12) ly = y(th.v) + 12;
      lastLab = ly;
      const tx = el("text", { class: "thr-l " + (th.cls || ""), x: W - R - 2, y: ly, "text-anchor": "end" }, svg);
      tx.textContent = th.label;
    }
    // đường + vùng
    opt.series.forEach((s, si) => {
      const sign = s.down ? -1 : 1;
      const segs = [];
      let seg = [];
      rows.forEach((r) => {
        const v = val(s, r);
        if (v == null) { if (seg.length) segs.push(seg); seg = []; return; }
        seg.push([x(r.t), y(sign * v)]);
      });
      if (seg.length) segs.push(seg);
      if (s.area) {
        const gid = `${id}-${si}`;
        const g = el("linearGradient", { id: gid, x1: 0, x2: 0, y1: s.down ? 1 : 0, y2: s.down ? 0 : 1 }, defs);
        el("stop", { offset: "0%", "stop-color": s.color, "stop-opacity": 0.3 }, g);
        el("stop", { offset: "100%", "stop-color": s.color, "stop-opacity": 0.03 }, g);
        for (const sg of segs) {
          const base = y(0);
          const d = `M${sg[0][0]},${base}L` + sg.map((p) => p[0].toFixed(1) + "," + p[1].toFixed(1)).join("L") + `L${sg[sg.length - 1][0]},${base}Z`;
          el("path", { d, fill: `url(#${gid})` }, svg);
        }
      }
      for (const sg of segs) {
        if (sg.length === 1) { el("circle", { cx: sg[0][0], cy: sg[0][1], r: 1.5, fill: s.color }, svg); continue; }
        el("path", { class: "ln", d: "M" + sg.map((p) => p[0].toFixed(1) + "," + p[1].toFixed(1)).join("L"), stroke: s.color }, svg);
      }
    });
    // lớp rê chuột
    c.hair = el("line", { class: "hair", x1: 0, x2: 0, y1: T, y2: H - B, visibility: "hidden" }, svg);
    c.dots = opt.series.map((s) => el("circle", { class: "hdot", r: 4, fill: s.color, visibility: "hidden" }, svg));
    const hit = el("rect", { x: L, y: 0, width: W - L - R, height: H, fill: "transparent" }, svg);
    c.tip = document.createElement("div");
    c.tip.className = "tip hidden";
    host.appendChild(c.tip);
    bindHover(c, hit);
    renderLegend(c, null);
    if (hoverT != null) showAt(c, hoverT, false);
  }

  function renderLegend(c, idx) {
    const box = c.opt.legend;
    if (!box) return;
    const last = (s) => {
      for (let i = c.rows.length - 1; i >= 0; i--) { const v = c.val(s, c.rows[i]); if (v != null) return v; }
      return null;
    };
    box.textContent = "";
    for (const s of c.opt.series) {
      const v = idx == null ? last(s) : c.val(s, c.rows[idx]);
      const span = document.createElement("span");
      const key = document.createElement("i");
      key.style.background = s.color;
      const b = document.createElement("b");
      b.textContent = v == null ? "–" : c.opt.fmt(v);
      span.append(key, document.createTextNode(s.name + " "), b);
      box.appendChild(span);
    }
  }

  function bindHover(c, hit) {
    const move = (ev) => {
      const rect = hit.ownerSVGElement.getBoundingClientRect();
      const px = ev.clientX - rect.left;
      const t = c.opt.domain[0] + ((px - c.L) / (c.W - c.L - c.R)) * (c.opt.domain[1] - c.opt.domain[0]);
      hoverT = t;
      for (const o of charts) if (o.host.isConnected) (o.kind === "line" ? showAt : showBarAt)(o, t, o === c);
    };
    const leave = () => { hoverT = null; for (const o of charts) hide(o); };
    hit.addEventListener("pointermove", move);
    hit.addEventListener("pointerdown", move);
    hit.addEventListener("pointerleave", leave);
  }

  function showAt(c, t, withTip) {
    if (!c.times || !c.times.length) return;
    let i = bsearch(c.times, t);
    if (c.rows[i].gap || Math.abs(c.times[i] - t) > (c.opt.bucket || 60) * 3) { hide(c); return; }
    const xx = c.x(c.times[i]);
    c.hair.setAttribute("x1", xx); c.hair.setAttribute("x2", xx); c.hair.setAttribute("visibility", "visible");
    c.opt.series.forEach((s, si) => {
      const v = c.val(s, c.rows[i]);
      const d = c.dots[si];
      if (v == null) { d.setAttribute("visibility", "hidden"); return; }
      d.setAttribute("cx", xx); d.setAttribute("cy", c.y(s.down ? -v : v)); d.setAttribute("visibility", "visible");
    });
    renderLegend(c, i);
    if (!withTip) { c.tip.classList.add("hidden"); return; }
    c.tip.textContent = "";
    const head = document.createElement("div");
    head.className = "tip-t";
    const b = c.opt.bucket || 0;
    head.textContent = b >= 600 ? `${hm(c.times[i])}–${hm(c.times[i] + b)} ${dm(c.times[i])}` : `${hm(c.times[i])} ${dm(c.times[i])}`;
    c.tip.appendChild(head);
    for (const s of c.opt.series) {
      const v = c.val(s, c.rows[i]);
      const row = document.createElement("div");
      row.className = "tip-r";
      const k = document.createElement("i");
      k.style.background = s.color;
      const strong = document.createElement("b");
      strong.textContent = v == null ? "–" : c.opt.fmt(v);
      const name = document.createElement("span");
      name.textContent = s.name;
      row.append(k, strong, name);
      c.tip.appendChild(row);
    }
    c.tip.classList.remove("hidden");
    const tw = c.tip.offsetWidth;
    c.tip.style.left = (xx + 12 + tw > c.W ? xx - 12 - tw : xx + 12) + "px";
    c.tip.style.top = c.T + "px";
  }

  function hide(c) {
    if (c.kind === "bar") { if (c.tip) c.tip.classList.add("hidden"); c.host.querySelectorAll(".on").forEach((e) => e.classList.remove("on")); return; }
    if (!c.hair) return;
    c.hair.setAttribute("visibility", "hidden");
    c.dots.forEach((d) => d.setAttribute("visibility", "hidden"));
    c.tip.classList.add("hidden");
    renderLegend(c, null);
  }

  /* ---------- dải Online ----------
     Chia khoảng xem thành số ô cố định (1 giờ = 60 ô × 1 phút, 24 giờ = 96 ô × 15 phút…).
     Ô xanh: chạy suốt; vàng: có lúc mất; đỏ: mất phần lớn; xám: chưa có số liệu.
     opt: { rows, bucket, domain, summary: phần tử, incidents: phần tử, label } */
  const SLOTS = { 1: 60, 6: 72, 24: 96, 168: 84, 336: 84 };

  function uptime(host, opt) {
    const c = { host, opt, kind: "bar", lastW: host.clientWidth };
    c.draw = () => drawBars(c);
    charts.push(c);
    if (ro) ro.observe(host);
    c.draw();
    return c;
  }

  function drawBars(c) {
    const { host, opt } = c;
    const [t0, t1] = opt.domain;
    const hours = Math.round((t1 - t0) / 3600);
    const n = SLOTS[hours] || 96;
    const w = (t1 - t0) / n;
    const slots = Array.from({ length: n }, (_, i) => ({ s: t0 + i * w, sum: 0, cnt: 0 }));
    for (const r of opt.rows) {
      if (r.online == null) continue;
      const i = Math.floor((r.t + opt.bucket / 2 - t0) / w);
      if (i < 0 || i >= n) continue;
      slots[i].sum += r.online; slots[i].cnt++;
    }
    // một ô dài hơn chu kỳ lưu: ô trống mà nằm giữa 2 ô có số liệu thì vẫn là trống thật (mất số liệu)
    c.slots = slots.map((s) => ({ ...s, v: s.cnt ? s.sum / s.cnt : null }));
    host.innerHTML = "";
    const bars = document.createElement("div");
    bars.className = "ubars";
    c.slots.forEach((s, i) => {
      const b = document.createElement("i");
      b.className = s.v == null ? "n" : s.v >= 0.999 ? "ok" : s.v >= 0.5 ? "p" : "b";
      b.dataset.i = i;
      bars.appendChild(b);
    });
    host.appendChild(bars);
    const ax = document.createElement("div");
    ax.className = "uaxis";
    const lab = hours > 24 ? dm : hm;
    ax.innerHTML = `<span>${lab(t0)}</span><span>${lab((t0 + t1) / 2)}</span><span>Bây giờ</span>`;
    host.appendChild(ax);
    c.tip = document.createElement("div");
    c.tip.className = "tip hidden";
    host.appendChild(c.tip);
    c.w = w;
    const move = (ev) => {
      const rect = bars.getBoundingClientRect();
      const i = Math.min(n - 1, Math.max(0, Math.floor(((ev.clientX - rect.left) / rect.width) * n)));
      hoverT = c.slots[i].s + w / 2;
      for (const o of charts) if (o.host.isConnected) (o.kind === "line" ? showAt : showBarAt)(o, hoverT, o === c);
    };
    bars.addEventListener("pointermove", move);
    bars.addEventListener("pointerdown", move);
    bars.addEventListener("pointerleave", () => { hoverT = null; for (const o of charts) hide(o); });

    // tóm tắt + danh sách sự cố, tính theo số liệu gốc (chi tiết hơn các ô)
    const rows = opt.rows.filter((r) => r.online != null);
    const down = rows.reduce((a, r) => a + (1 - r.online) * opt.bucket, 0);
    const pct = rows.length ? (rows.reduce((a, r) => a + r.online, 0) / rows.length) * 100 : null;
    const inc = [];
    let cur = null;
    for (const r of rows) {
      if (r.online < 0.5) {
        if (cur && r.t - cur.e <= opt.bucket * 1.5) cur.e = r.t + opt.bucket;
        else { cur = { s: r.t, e: r.t + opt.bucket }; inc.push(cur); }
      }
    }
    c.inc = inc;
    if (opt.summary) {
      const p = pct == null ? "–" : pct >= 99.99995 ? "100%" : String(Math.floor(pct * 10) / 10).replace(".", ",") + "%";
      opt.summary.innerHTML = `<b class="${pct == null ? "" : pct >= 99.9 ? "ok-t" : pct >= 99 ? "warn-t" : "bad-t"}">${p}</b> online`
        + (inc.length ? ` · ${inc.length} lần mất kết nối · tổng ${opt.fmtDur(down)}` : down > opt.bucket ? ` · chập chờn, mất khoảng ${opt.fmtDur(down)}` : rows.length ? " · không có sự cố" : "");
    }
    if (opt.incidents) {
      opt.incidents.innerHTML = inc.length ? inc.slice(-5).reverse().map((x) =>
        `<div><i class="dot down"></i>${x.s <= t0 + opt.bucket * 2 ? "trước " : ""}${hours > 24 || dm(x.s) !== dm(x.e) ? dm(x.s) + " " : ""}${hm(x.s)} → ${x.e >= t1 - opt.bucket * 2 ? "bây giờ" : (dm(x.s) !== dm(x.e) ? dm(x.e) + " " : "") + hm(x.e)}<span class="muted"> · ${opt.fmtDur(x.e - x.s)}</span></div>`).join("")
        + (inc.length > 5 ? `<div class="muted">và ${inc.length - 5} lần khác</div>` : "") : "";
    }
    if (hoverT != null) showBarAt(c, hoverT, false);
  }

  function showBarAt(c, t, withTip) {
    const i = Math.floor((t - c.opt.domain[0]) / c.w);
    c.host.querySelectorAll(".ubars i.on").forEach((e) => e.classList.remove("on"));
    if (i < 0 || i >= c.slots.length) { c.tip.classList.add("hidden"); return; }
    const bar = c.host.querySelector(`.ubars i[data-i="${i}"]`);
    if (bar) bar.classList.add("on");
    if (!withTip) { c.tip.classList.add("hidden"); return; }
    const s = c.slots[i];
    const long = c.w >= 86400 / 2;
    const txt = s.v == null ? "Chưa có số liệu" : s.v >= 0.999 ? "Chạy suốt" : `Mất kết nối khoảng ${c.opt.fmtDur((1 - s.v) * c.w)}`;
    c.tip.textContent = "";
    const h = document.createElement("div");
    h.className = "tip-t";
    h.textContent = `${long ? dm(s.s) + " " : ""}${hm(s.s)}–${hm(s.s + c.w)}${long ? "" : " " + dm(s.s)}`;
    const r = document.createElement("div");
    r.className = "tip-r";
    const b = document.createElement("b");
    b.textContent = s.v == null ? "–" : s.v >= 0.9999995 ? "100%" : String(Math.floor(s.v * 1000) / 10).replace(".", ",") + "%";
    const sp = document.createElement("span");
    sp.textContent = txt;
    r.append(b, sp);
    c.tip.append(h, r);
    c.tip.classList.remove("hidden");
    const W = c.host.clientWidth, xx = ((i + 0.5) / c.slots.length) * W, tw = c.tip.offsetWidth;
    c.tip.style.left = Math.max(0, Math.min(W - tw, xx - tw / 2)) + "px";
    c.tip.style.top = "-52px";
  }

  function redrawAll() {
    charts = charts.filter((c) => c.host.isConnected);
    for (const c of charts) {
      const w = c.host.clientWidth;
      if (w && w !== c.lastW) { c.lastW = w; c.draw(); }
    }
  }

  function reset() {
    for (const c of charts) if (ro) ro.unobserve(c.host);
    charts = [];
  }

  return { line, uptime, reset, redrawAll, withGaps };
})();
