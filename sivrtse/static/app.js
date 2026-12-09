"use strict";

const $ = (id) => document.getElementById(id);
const state = {
  root: null,       // scanned root path
  current: null,    // data of the folder being shown
  selected: new Map(), // path -> {name, size}
  volumes: [],
  platform: "",
};

// ---------------------------------------------------------------- helpers

async function api(path, body) {
  const opts = { headers: { "X-Token": window.TOKEN } };
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || ("HTTP " + r.status));
  return data;
}

function fmtSize(b) {
  if (b == null) return "";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = b;
  while (v >= 1000 && i < u.length - 1) { v /= 1000; i++; }
  return (i === 0 ? v : v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : v.toFixed(2)) + " " + u[i];
}

function fmtNum(n) { return n.toLocaleString("en-US").replace(/,/g, " "); }

function fmtAgo(ts) {
  if (!ts) return "";
  const days = (Date.now() / 1000 - ts) / 86400;
  if (days < 1) return "დღეს";
  if (days < 2) return "გუშინ";
  if (days < 30) return Math.floor(days) + " დღის წინ";
  if (days < 365) return Math.floor(days / 30) + " თვის წინ";
  const y = Math.floor(days / 365);
  return y + " წლის წინ";
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function toast(msg, isErr) {
  const t = $("toast");
  t.textContent = msg;
  t.className = "toast" + (isErr ? " err" : "");
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { t.hidden = true; }, isErr ? 6000 : 3500);
}

function show(screen) {
  for (const id of ["startScreen", "scanScreen", "mainScreen"]) $(id).hidden = id !== screen;
  $("btnRescan").hidden = screen !== "mainScreen";
  $("btnUp").hidden = screen !== "mainScreen";
}

// ---------------------------------------------------------------- colours

const HUES = [228, 262, 318, 350, 22, 40, 142, 172, 196, 290, 4, 80];
const KIND_COLORS = {
  video: [270, 60, 52], image: [145, 55, 40], audio: [330, 65, 52], archive: [35, 85, 48],
  installer: [22, 85, 50], document: [200, 70, 45], code: [50, 75, 42], disk: [215, 20, 42],
  app: [175, 60, 38], database: [190, 50, 40], log: [215, 15, 40], file: [220, 14, 40], other: [220, 12, 30],
};

function colorFor(item, index) {
  if (item.pseudo) return [220, 10, 26];
  if (!item.dir || item.kind !== "folder") return KIND_COLORS[item.kind] || KIND_COLORS.file;
  return [HUES[index % HUES.length], 58, 46];
}
const hsl = (c, dl = 0) => `hsl(${c[0]} ${c[1]}% ${Math.max(12, Math.min(75, c[2] + dl))}%)`;

// ---------------------------------------------------------------- treemap

// Squarified treemap (Bruls, Huizing, van Wijk). items need .value; returns rects.
function squarify(items, x, y, w, h) {
  const total = items.reduce((s, i) => s + i.value, 0);
  const out = [];
  if (total <= 0 || w <= 0 || h <= 0) return out;
  const scale = (w * h) / total;
  const nodes = items.map((it) => ({ it, area: it.value * scale }));
  let i = 0;
  while (i < nodes.length) {
    const short = Math.min(w, h);
    let row = [nodes[i]];
    let rowArea = nodes[i].area;
    let best = worst(row, rowArea, short);
    let j = i + 1;
    while (j < nodes.length) {
      const nextArea = rowArea + nodes[j].area;
      const cand = worst(row.concat([nodes[j]]), nextArea, short);
      if (cand > best) break;
      row.push(nodes[j]);
      rowArea = nextArea;
      best = cand;
      j++;
    }
    // lay the row along the short side
    if (w >= h) {
      const rw = rowArea / h;
      let cy = y;
      for (const n of row) {
        const nh = n.area / rw;
        out.push({ item: n.it, x, y: cy, w: rw, h: nh });
        cy += nh;
      }
      x += rw; w -= rw;
    } else {
      const rh = rowArea / w;
      let cx = x;
      for (const n of row) {
        const nw = n.area / rh;
        out.push({ item: n.it, x: cx, y, w: nw, h: rh });
        cx += nw;
      }
      y += rh; h -= rh;
    }
    i = j;
  }
  return out;
}

function worst(row, area, side) {
  let max = 0, min = Infinity;
  for (const n of row) { if (n.area > max) max = n.area; if (n.area < min) min = n.area; }
  const s2 = side * side, a2 = area * area;
  return Math.max((s2 * max) / a2, a2 / (s2 * min));
}

const GAP = 3;

function renderMap() {
  const map = $("map");
  map.innerHTML = "";
  const data = state.current;
  if (!data) return;
  const kids = (data.children || []).filter((c) => c.size > 0);
  if (!kids.length) {
    map.innerHTML = '<div class="empty">ეს საქაღალდე ცარიელია</div>';
    return;
  }
  const W = map.clientWidth, H = map.clientHeight;
  const rects = squarify(kids.map((c) => ({ value: c.size, c })), 0, 0, W, H);
  const frag = document.createDocumentFragment();
  rects.forEach((r, idx) => {
    const c = r.item.c;
    const w = r.w - GAP, h = r.h - GAP;
    if (w < 2 || h < 2) return;
    const col = colorFor(c, idx);
    const el = document.createElement("div");
    el.className = "tile" + (c.dir ? "" : " file") + (c.pseudo ? " pseudo" : (!c.dir ? " selectable" : ""));
    if (state.selected.has(c.path) && !c.pseudo) el.classList.add("sel");
    el.style.cssText = `left:${r.x}px;top:${r.y}px;width:${w}px;height:${h}px;background:${hsl(col)}`;
    el.dataset.path = c.pseudo ? "" : c.path;
    el._item = c;

    // label
    const showLbl = w > 54 && h > 26;
    let labelH = 0;
    if (showLbl) {
      const lbl = document.createElement("div");
      lbl.className = "lbl";
      let html = `<span class="n">${esc(c.name)}</span><span class="s">${fmtSize(c.size)}</span>`;
      labelH = 36;
      if (c.hint && h > 58 && w > 90) {
        html += `<span class="h ${c.hint.level}">${esc(c.hint.text)}</span>`;
        labelH = 50;
      }
      lbl.innerHTML = html;
      el.appendChild(lbl);
    }
    if (c.hint) {
      const dot = document.createElement("span");
      dot.className = "dot " + c.hint.level;
      el.appendChild(dot);
    }

    // nested preview of the folder's own children
    if (c.dir && c.children && c.children.length && w > 70 && h > labelH + 30) {
      const ix = 4, iy = showLbl ? labelH : 4;
      const iw = w - 8 - 2, ih = h - iy - 4 - 2;
      const inner = document.createElement("div");
      inner.className = "inner";
      inner.style.cssText = `left:${ix}px;top:${iy}px;width:${iw}px;height:${ih}px`;
      const subs = squarify(c.children.filter((s) => s.size > 0).map((s) => ({ value: s.size, s })), 0, 0, iw, ih);
      subs.forEach((sr, k) => {
        const s = sr.item.s;
        const sw = sr.w - 2, sh = sr.h - 2;
        if (sw < 3 || sh < 3) return;
        const sub = document.createElement("div");
        sub.className = "sub";
        const scol = s.dir && s.kind === "folder" ? col : colorFor(s, k);
        const dl = s.pseudo ? -14 : (s.dir && s.kind === "folder" ? ((k % 4) * 4 - 6) : -4);
        sub.style.cssText = `left:${sr.x}px;top:${sr.y}px;width:${sw}px;height:${sh}px;background:${hsl(scol, dl)}`;
        if (sw > 46 && sh > 16) sub.innerHTML = `<div class="sl">${esc(s.name)}</div>`;
        if (s.hint && sw > 12 && sh > 12) sub.insertAdjacentHTML("beforeend", `<span class="dot ${s.hint.level}"></span>`);
        sub._item = s;
        inner.appendChild(sub);
      });
      el.appendChild(inner);
    }
    frag.appendChild(el);
  });
  map.appendChild(frag);
}

// ---------------------------------------------------------------- sidebar

function renderSide() {
  const d = state.current;
  $("sideTitle").textContent = d.path === state.root ? d.path : d.name;
  $("sideTitle").title = d.path;
  $("sideSize").textContent = `${fmtSize(d.size)} · ${fmtNum(d.count)} ფაილი`;
  const u = $("usage");
  if (d.volume) {
    const v = d.volume;
    const pct = (v.used / v.total) * 100;
    let extra = "";
    if (d.path !== state.home && v.used > d.size * 1.05) {
      extra = `<div>სკანირებამ ვერ დაინახა ${fmtSize(v.used - d.size)} (სისტემური / დაცული ფაილები)</div>`;
    }
    u.innerHTML = `<div>დისკი: ${fmtSize(v.used)} დაკავებული · <b style="color:var(--text)">${fmtSize(v.free)} თავისუფალი</b></div>
      <div class="bar"><i style="width:${pct.toFixed(1)}%"></i></div>${extra}`;
  } else {
    u.innerHTML = "";
  }

  const list = $("list");
  list.innerHTML = "";
  const kids = d.children || [];
  const max = kids.length ? kids[0].size : 1;
  kids.forEach((c, idx) => {
    const li = document.createElement("li");
    li.className = "item" + (state.selected.has(c.path) && !c.pseudo ? " sel" : "");
    li.dataset.path = c.pseudo ? "" : c.path;
    const col = colorFor(c, idx);
    const canSel = !c.pseudo && !(c.hint && c.hint.level === "system");
    const meta = [];
    if (c.dir) meta.push(fmtNum(c.count) + " ფაილი");
    if (c.lastUsed) meta.push((c.kind === "app" ? "ბოლოს გახსნილი: " : "ბოლო ცვლილება: ") + fmtAgo(c.lastUsed));
    if (c.error) meta.push("ნაწილი ვერ წავიკითხე");
    li.innerHTML = `
      ${canSel ? `<input type="checkbox" ${state.selected.has(c.path) ? "checked" : ""}>` : `<span style="width:13px;flex:none"></span>`}
      <span class="sw" style="background:${hsl(col)}"></span>
      <div class="body">
        <div class="row">
          <span class="nm ${c.dir ? "link" : ""}" title="${esc(c.path)}">${c.dir ? "📁 " : ""}${esc(c.name)}</span>
          ${c.pseudo ? "" : `<button class="reveal" title="ჩვენება Finder-ში">↗</button>`}
          <span class="sz">${fmtSize(c.size)}</span>
        </div>
        <div class="mini"><i style="width:${Math.max(0.5, (c.size / max) * 100).toFixed(1)}%;background:${hsl(col)}"></i></div>
        ${c.hint ? `<div class="hint ${c.hint.level}">${esc(c.hint.text)}</div>` : ""}
        ${meta.length ? `<div class="meta">${esc(meta.join(" · "))}</div>` : ""}
      </div>`;
    li._item = c;
    const cb = li.querySelector("input");
    if (cb) cb.addEventListener("change", () => toggleSel(c, cb.checked));
    const nm = li.querySelector(".nm");
    if (c.dir) nm.addEventListener("click", () => open(c.path));
    const rv = li.querySelector(".reveal");
    if (rv) rv.addEventListener("click", () => api("/api/reveal", { path: c.path }).catch((e) => toast(e.message, true)));
    li.addEventListener("mouseenter", () => highlight(c.path, true));
    li.addEventListener("mouseleave", () => highlight(c.path, false));
    list.appendChild(li);
  });
  renderSelbar();
}

function highlight(path, on) {
  if (!path) return;
  for (const t of $("map").querySelectorAll(".tile")) {
    if (t.dataset.path === path) t.classList.toggle("hl", on);
  }
}

function toggleSel(c, on) {
  if (on) state.selected.set(c.path, { name: c.name, size: c.size });
  else state.selected.delete(c.path);
  for (const el of document.querySelectorAll(`[data-path]`)) {
    if (el.dataset.path === c.path) {
      el.classList.toggle("sel", on);
      const cb = el.querySelector("input");
      if (cb) cb.checked = on;
    }
  }
  renderSelbar();
}

function renderSelbar() {
  const n = state.selected.size;
  $("selbar").hidden = n === 0;
  let total = 0;
  for (const v of state.selected.values()) total += v.size;
  $("selCount").textContent = n;
  $("selSize").textContent = fmtSize(total);
}

function renderCrumbs() {
  const nav = $("crumbs");
  nav.innerHTML = "";
  if (!state.current) return;
  const root = state.root;
  const cur = state.current.path;
  const sep = state.platform === "win32" ? "\\" : "/";
  const rel = cur === root ? [] : cur.slice(root.length).split(sep).filter(Boolean);
  const parts = [{ name: root, path: root }];
  let acc = root;
  for (const p of rel) {
    acc = acc.endsWith(sep) ? acc + p : acc + sep + p;
    parts.push({ name: p, path: acc });
  }
  parts.forEach((p, i) => {
    if (i) nav.insertAdjacentHTML("beforeend", '<span class="sep">›</span>');
    const b = document.createElement("button");
    b.textContent = p.name;
    b.title = p.path;
    if (i === parts.length - 1) b.className = "cur";
    b.addEventListener("click", () => open(p.path));
    nav.appendChild(b);
  });
  nav.scrollLeft = nav.scrollWidth;
  $("btnUp").disabled = cur === root;
}

// ---------------------------------------------------------------- navigation

const ZOOM_MS = 220;
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

function isInside(child, parent) {
  const sep = state.platform === "win32" ? "\\" : "/";
  const base = parent.endsWith(sep) ? parent : parent + sep;
  return child.startsWith(base);
}

// The tile in the current map that is `path` itself or one of its ancestors.
function tileFor(path) {
  for (const t of $("map").querySelectorAll(".tile")) {
    const p = t.dataset.path;
    if (p && (p === path || isInside(path, p))) return t;
  }
  return null;
}

const rectOf = (t) => ({ x: t.offsetLeft, y: t.offsetTop, w: t.offsetWidth, h: t.offsetHeight });

let navToken = 0;
async function open(path) {
  const token = ++navToken;
  const prev = state.current && state.current.path;
  // Going deeper: remember where the clicked tile sits before the map is replaced.
  let zoomIn = null;
  if (prev && path !== prev && isInside(path, prev) && !$("mainScreen").hidden) {
    const t = tileFor(path);
    if (t) zoomIn = rectOf(t);
  }
  try {
    const data = await api("/api/node?path=" + encodeURIComponent(path));
    if (token !== navToken) return; // a newer click won
    state.root = data.rootPath;
    state.current = data;
    show("mainScreen");
    $("tooltip").hidden = true;
    renderCrumbs();
    renderSide();
    renderMap();
    if (zoomIn) zoomFrom(zoomIn, false);
    else if (prev && isInside(prev, path)) {
      const t = tileFor(prev);
      if (t) zoomFrom(rectOf(t), true);
    }
  } catch (e) {
    toast(e.message, true);
  }
}

// Animate the map between the full view and one tile's rectangle.
// in:  the new folder grows out of the tile that was clicked
// out: the folder we left shrinks back into its tile in the parent
function zoomFrom(r, out) {
  const map = $("map");
  if (reduceMotion || !map.animate || r.w < 1 || r.h < 1) return;
  const W = map.clientWidth, H = map.clientHeight;
  const small = `translate(${r.x}px, ${r.y}px) scale(${r.w / W}, ${r.h / H})`;
  const big = `scale(${W / r.w}, ${H / r.h}) translate(${-r.x}px, ${-r.y}px)`;
  if (map._anim) map._anim.cancel();
  map._anim = map.animate(
    out
      ? [{ transform: big, opacity: 0.35 }, { transform: "none", opacity: 1 }]
      : [{ transform: small, opacity: 0.35 }, { transform: "none", opacity: 1 }],
    { duration: ZOOM_MS, easing: "cubic-bezier(.2,.8,.2,1)" }
  );
}

function parentOf(path) {
  const sep = state.platform === "win32" ? "\\" : "/";
  const i = path.lastIndexOf(sep);
  if (i <= 0) return sep;
  const p = path.slice(0, i);
  return /^[A-Za-z]:$/.test(p) ? p + "\\" : p;
}

function goUp() {
  if (!state.current || state.current.path === state.root) return;
  open(parentOf(state.current.path));
}

// ---------------------------------------------------------------- map events

function itemFromEvent(e) {
  let el = e.target;
  let sub = null;
  while (el && el !== $("map")) {
    if (el.classList.contains("sub") && !sub) sub = el;
    if (el.classList.contains("tile")) return { tile: el, item: el._item, sub: sub && sub._item };
    el = el.parentElement;
  }
  return null;
}

$("map").addEventListener("click", (e) => {
  const hit = itemFromEvent(e);
  if (!hit) return;
  const c = hit.item;
  if (c.pseudo) return;
  if (c.dir) return open(c.path);
  if (!(c.hint && c.hint.level === "system")) toggleSel(c, !state.selected.has(c.path));
});

$("map").addEventListener("mousemove", (e) => {
  const hit = itemFromEvent(e);
  const tt = $("tooltip");
  if (!hit) { tt.hidden = true; return; }
  const c = hit.sub || hit.item;
  const lines = [`<div class="tn">${esc(c.name)}</div>`];
  if (!c.pseudo) lines.push(`<div class="tp">${esc(c.path)}</div>`);
  lines.push(`<div><b>${fmtSize(c.size)}</b>${c.dir || c.pseudo ? " · " + fmtNum(c.count) + " ფაილი" : ""}</div>`);
  if (c.lastUsed) lines.push(`<div class="muted">${c.kind === "app" ? "ბოლოს გახსნილი" : "ბოლო ცვლილება"}: ${fmtAgo(c.lastUsed)}</div>`);
  if (c.hint) lines.push(`<div class="hint ${c.hint.level}">${esc(c.hint.text)}</div>`);
  if (hit.sub) lines.push(`<div class="muted" style="margin-top:4px">„${esc(hit.item.name)}“-ში</div>`);
  tt.innerHTML = lines.join("");
  tt.hidden = false;
  const pad = 14;
  let x = e.clientX + pad, y = e.clientY + pad;
  const r = tt.getBoundingClientRect();
  if (x + r.width > innerWidth - 8) x = e.clientX - r.width - pad;
  if (y + r.height > innerHeight - 8) y = e.clientY - r.height - pad;
  tt.style.left = x + "px";
  tt.style.top = y + "px";
  // keep list in sync
  for (const li of $("list").children) li.classList.toggle("hl", li.dataset.path === hit.item.path);
});
$("map").addEventListener("mouseleave", () => {
  $("tooltip").hidden = true;
  for (const li of $("list").children) li.classList.remove("hl");
});

let resizeT;
addEventListener("resize", () => { clearTimeout(resizeT); resizeT = setTimeout(renderMap, 120); });

addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" && e.target.type === "text") return;
  if (!$("modal").hidden) {
    if (e.key === "Escape") closeModal();
    return;
  }
  if (e.key === "Backspace" || e.key === "Escape" || (e.key === "ArrowUp" && e.metaKey)) {
    e.preventDefault();
    goUp();
  }
});

// ---------------------------------------------------------------- start / scan

async function loadVolumes() {
  const data = await api("/api/volumes");
  state.volumes = data.volumes;
  state.home = data.home;
  state.platform = data.platform;
  $("macTip").hidden = data.platform !== "darwin";
  const box = $("volumes");
  box.innerHTML = "";
  for (const v of data.volumes) {
    const b = document.createElement("button");
    b.className = "vol";
    const pct = v.total ? (v.used / v.total) * 100 : 0;
    b.innerHTML = `
      <div class="vname">${v.home ? "🏠 " : "💽 "}${esc(v.name)}</div>
      <div class="vpath">${esc(v.path)}</div>
      ${v.home ? `<div class="vnums" style="margin-top:0"><span>სწრაფი — მხოლოდ შენი ფაილები</span></div>` : `
      <div class="bar"><i style="width:${pct.toFixed(1)}%"></i></div>
      <div class="vnums"><span>${fmtSize(v.used)} დაკავებული</span><span>${fmtSize(v.free)} თავისუფალი</span></div>`}`;
    b.addEventListener("click", () => startScan(v.path));
    box.appendChild(b);
  }
}

async function startScan(path) {
  try {
    state.selected.clear();
    await api("/api/scan", { path });
    show("scanScreen");
    pollScan();
  } catch (e) {
    toast(e.message, true);
  }
}

async function pollScan() {
  let p;
  try { p = await api("/api/progress"); } catch (e) { toast(e.message, true); return; }
  $("scanTitle").textContent = "ვასკანერებ: " + (p.root || "");
  $("scanBytes").textContent = fmtSize(p.bytes);
  $("scanFiles").textContent = fmtNum(p.files);
  $("scanDirs").textContent = fmtNum(p.dirs);
  $("scanTime").textContent = Math.round(p.elapsed) + " წმ";
  $("scanCurrent").textContent = p.current ? "\u200E" + p.current + "\u200E" : "";
  if (p.state === "scanning") { setTimeout(pollScan, 350); return; }
  if (p.state === "done") {
    if (p.errors) toast(`${fmtNum(p.errors)} საქაღალდე/ფაილი ვერ წავიკითხე (წვდომა არ არის)`);
    return open(p.root);
  }
  if (p.message) toast(p.message, p.state === "error");
  show("startScreen");
}

$("customForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const v = $("customPath").value.trim();
  if (v) startScan(v);
});
$("btnCancel").addEventListener("click", () => api("/api/cancel", {}));
$("brand").addEventListener("click", () => { show("startScreen"); $("crumbs").innerHTML = ""; $("btnUp").disabled = true; loadVolumes(); });
$("btnUp").addEventListener("click", goUp);
$("btnRescan").addEventListener("click", () => state.root && startScan(state.root));

// ---------------------------------------------------------------- delete

$("btnClearSel").addEventListener("click", () => {
  for (const [path, v] of [...state.selected]) toggleSel({ path, ...v }, false);
});

$("btnDelete").addEventListener("click", () => {
  const ul = $("modalList");
  ul.innerHTML = "";
  let total = 0;
  for (const [path, v] of state.selected) {
    total += v.size;
    ul.insertAdjacentHTML("beforeend", `<li><span class="p" title="${esc(path)}">&lrm;${esc(path)}&lrm;</span><span class="s">${fmtSize(v.size)}</span></li>`);
  }
  $("modalTotal").textContent = fmtSize(total);
  document.querySelector('input[name="mode"][value="trash"]').checked = true;
  $("modal").hidden = false;
});

function closeModal() { $("modal").hidden = true; }
$("btnModalCancel").addEventListener("click", closeModal);
$("modal").addEventListener("click", (e) => { if (e.target === $("modal")) closeModal(); });

$("btnModalOk").addEventListener("click", async () => {
  const permanent = document.querySelector('input[name="mode"]:checked').value === "permanent";
  const paths = [...state.selected.keys()];
  $("btnModalOk").disabled = true;
  try {
    const res = await api("/api/delete", { paths, permanent });
    const failed = res.results.filter((r) => !r.ok);
    for (const r of res.results) if (r.ok) state.selected.delete(r.path);
    closeModal();
    if (failed.length) {
      toast(`${failed.length} ვერ წაიშალა: ${failed[0].error}`, true);
    } else {
      toast((permanent ? "წაიშალა: " : "ნაგავში გადავიდა: ") + fmtSize(res.freed));
    }
    await open(state.current.path);
  } catch (e) {
    toast(e.message, true);
  } finally {
    $("btnModalOk").disabled = false;
  }
});

// ---------------------------------------------------------------- boot

(async function boot() {
  try {
    await loadVolumes();
    const p = await api("/api/progress");
    if (p.state === "scanning") { show("scanScreen"); pollScan(); }
    else if (p.state === "done") open(p.root);
    else show("startScreen");
  } catch (e) {
    toast(e.message, true);
  }
})();
