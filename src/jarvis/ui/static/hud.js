"use strict";
const $ = id => document.getElementById(id);
const TIERS = ["simple", "default", "hard", "heavy", "max"];
const css = v => getComputedStyle(document.body).getPropertyValue(v).trim();
const S = { snap: null, cpu: [], latency: [], mix: {}, offsetMin: 0, reply: "" };

/* ---------- helpers ---------- */
const fmtBytes = b => b == null ? "—" : b > 1e12 ? (b / 1e12).toFixed(2) + " TB" : b > 1e9 ? (b / 1e9).toFixed(1) + " GB" : (b / 1e6).toFixed(0) + " MB";
const fmtRate = b => b > 1e6 ? (b / 1e6).toFixed(1) + " MB/s" : (b / 1e3).toFixed(0) + " KB/s";
const now = () => new Date(Date.now() + S.offsetMin * 60000);
const hhmm = d => d.toISOString().slice(11, 16);  // d is already shifted to local: read it as UTC
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const tip = $("tip");
function tipShow(ev, html) { tip.innerHTML = html; tip.style.display = "block"; tip.style.left = Math.min(ev.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = (ev.clientY + 14) + "px"; }
function tipHide() { tip.style.display = "none"; }
function cells(el, pct) {
  const n = 30, on = Math.round((pct / 100) * n), cls = pct >= 95 ? "crit" : pct >= 80 ? "warn" : "on";
  el.innerHTML = Array.from({ length: n }, (_, i) => `<i class="${i < on ? cls : ""}"></i>`).join("");
}

/* ---------- clock & greeting ---------- */
function tick() {
  const d = now();
  $("clock").textContent = d.toISOString().slice(11, 19);
  $("date").textContent = d.toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short", year: "numeric", timeZone: "UTC" }).toUpperCase();
  const h = d.getUTCHours();
  $("greet").innerHTML = `${h < 5 ? "Working late" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening"}, <em>sir.</em>`;
}
setInterval(tick, 1000);

/* ---------- sparkline with crosshair tooltip ---------- */
function spark(container, values, { max = null, label = v => v, h = 48 } = {}) {
  const svg = container.querySelector("svg");
  const vb = (svg.getAttribute("viewBox") || "").split(/[\s,]+/).map(Number), W = 300, H = vb[3] || h;
  if (!values.length) { svg.innerHTML = ""; return; }
  const ys = values.map(p => p.v), top = max ?? (Math.max(...ys) * 1.15 || 1);
  const x = i => values.length === 1 ? W / 2 : (i / (values.length - 1)) * W;
  const y = v => H - 3 - (v / top) * (H - 6);
  const d = values.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.v).toFixed(1)}`).join("");
  svg.innerHTML = `<path d="${d} L${W},${H} L0,${H} Z" fill="var(--accent-glow)" stroke="none"/>
    <path d="${d}" fill="none" stroke="var(--accent)" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>
    <line id="xh" y1="0" y2="${H}" stroke="var(--muted)" stroke-width="1" vector-effect="non-scaling-stroke" visibility="hidden"/>`;
  svg.onmousemove = ev => {
    const r = svg.getBoundingClientRect(), i = Math.max(0, Math.min(values.length - 1, Math.round(((ev.clientX - r.left) / r.width) * (values.length - 1))));
    const xh = svg.querySelector("#xh"); xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("visibility", "visible");
    tipShow(ev, label(values[i]));
  };
  svg.onmouseleave = () => { tipHide(); const xh = svg.querySelector("#xh"); if (xh) xh.setAttribute("visibility", "hidden"); };
}

/* ---------- panels ---------- */
function renderWeather(w) {
  if (!w) { $("wx-tag").textContent = "OFFLINE"; return; }
  $("wx-temp").innerHTML = `${Math.round(w.temp_c)}<sup>°C</sup>`;
  $("wx-label").textContent = (w.label || "").toUpperCase();
  $("wx-cond").textContent = w.condition;
  $("wx-tag").textContent = (w.condition || "").toUpperCase();
  $("wx-wind").textContent = `${Math.round(w.wind_kmh)} km/h`;
  $("wx-hum").textContent = `${w.humidity}%`;
  $("wx-upd").textContent = hhmm(new Date(w.updated_at * 1000 + S.offsetMin * 60000));
  $("wx-hours").innerHTML = (w.hourly || []).filter((_, i) => i % 2 === 0).slice(0, 6)
    .map(p => `<div><span>${esc(p.hour)}</span>${Math.round(p.temp)}°</div>`).join("");
}

function renderVitals(v) {
  if (!v) return;
  S.cpu.push({ v: v.cpu, t: now() }); if (S.cpu.length > 90) S.cpu.shift();
  $("cpu-val").textContent = `${Math.round(v.cpu)}%`;
  spark($("cpu-spark"), S.cpu, { max: 100, label: p => `CPU ${Math.round(p.v)}% · ${p.t.toTimeString().slice(0, 8)}` });
  const ram = 100 * v.ram_used / v.ram_total, disk = 100 * v.disk_used / v.disk_total;
  $("ram-val").textContent = `${fmtBytes(v.ram_used)} / ${fmtBytes(v.ram_total)}`; cells($("ram-bar"), ram);
  $("disk-val").textContent = `${Math.round(disk)}% · ${fmtBytes(v.disk_total - v.disk_used)} free`; cells($("disk-bar"), disk);
  $("net-val").textContent = `↑ ${fmtRate(v.net_up_bps)}  ↓ ${fmtRate(v.net_down_bps)}`;
  $("bat-tag").textContent = v.battery == null ? "AC" : `${Math.round(v.battery)}% ${v.plugged ? "AC" : "BATTERY"}`;
  $("bat-tag").className = "tag" + (v.battery != null && !v.plugged && v.battery < 20 ? " crit" : "");
  $("procs").innerHTML = (v.top || []).map(p => `<tr><td>${esc(p.name)}</td><td>${p.cpu}%</td><td>${p.mem_mb} MB</td></tr>`).join("");
}

function gauge(el, label, w) {
  if (!w) { el.innerHTML = `<svg viewBox="0 0 120 70"><path d="M10,64 A50,50 0 0 1 110,64" fill="none" stroke="var(--line-2)" stroke-width="8" stroke-linecap="round"/></svg><div class="cap">${label}</div><div class="sub">no data yet</div>`; return; }
  const pct = Math.max(0, Math.min(100, w.used_pct)), a = Math.PI * (1 - pct / 100);
  const ex = 60 + 50 * Math.cos(a), ey = 64 - 50 * Math.sin(a);
  const color = pct >= 95 ? "var(--crit)" : pct >= 80 ? "var(--warn)" : "var(--accent)";
  const status = pct >= 95 ? "CRITICAL" : pct >= 80 ? "HIGH" : "OK";
  const left = w.resets_at ? Math.max(0, w.resets_at * 1000 - Date.now()) : null;
  const leftTxt = left == null ? "—" : left > 864e5 ? `${Math.floor(left / 864e5)}d ${Math.floor(left % 864e5 / 36e5)}h` : `${Math.floor(left / 36e5)}h ${Math.floor(left % 36e5 / 6e4)}m`;
  el.innerHTML = `<svg viewBox="0 0 120 74" role="img" aria-label="${label} ${Math.round(pct)} percent used">
      <path d="M10,64 A50,50 0 0 1 110,64" fill="none" stroke="var(--line-2)" stroke-width="8" stroke-linecap="round"/>
      ${pct > 0 ? `<path d="M10,64 A50,50 0 0 1 ${ex.toFixed(1)},${ey.toFixed(1)}" fill="none" stroke="${color}" stroke-width="8" stroke-linecap="round"/>` : ""}
      <text x="60" y="58" text-anchor="middle" fill="var(--text)" font-family="var(--mono)" font-size="18">${Math.round(pct)}%</text></svg>
    <div class="cap">${label} · ${status}</div><div class="sub">resets in ${leftTxt}</div>`;
  el.onmousemove = ev => tipShow(ev, `${label}: ${pct.toFixed(1)}% used<br>resets ${w.resets_at ? hhmm(new Date(w.resets_at * 1000 + S.offsetMin * 60000)) : "?"} (${esc(w.source)})`);
  el.onmouseleave = tipHide;
}

function renderUsage(u) {
  u = u || {};
  gauge($("g5"), "5-hour", u.five_hour); gauge($("g7"), "Weekly", u.seven_day);
  const worst = Math.max(u.five_hour?.used_pct ?? 0, u.seven_day?.used_pct ?? 0);
  $("usage-tag").textContent = worst >= 95 ? "CRITICAL" : worst >= 80 ? "HIGH" : "OK";
  $("usage-tag").className = "tag" + (worst >= 95 ? " crit" : worst >= 80 ? " warn" : "");
}

function renderMix(mix) {
  S.mix = mix || {};
  const total = TIERS.reduce((s, t) => s + (S.mix[t] || 0), 0);
  const svg = $("donut"), r = 38, C = 2 * Math.PI * r;
  let off = 0, parts = "";
  for (const t of TIERS) {
    const n = S.mix[t] || 0; if (!n) continue;
    const len = (n / total) * C;
    parts += `<circle cx="50" cy="50" r="${r}" fill="none" stroke="var(--t-${t})" stroke-width="14" data-t="${t}"
      stroke-dasharray="${Math.max(0, len - 2)} ${C}" stroke-dashoffset="${-off}" transform="rotate(-90 50 50)"/>`;
    off += len;
  }
  svg.innerHTML = `<circle cx="50" cy="50" r="${r}" fill="none" stroke="var(--line-2)" stroke-width="14"/>${parts}
    <text x="50" y="54" text-anchor="middle" fill="var(--text)" font-family="var(--mono)" font-size="14">${total}</text>`;
  svg.querySelectorAll("[data-t]").forEach(c => {
    c.onmousemove = ev => { const t = c.dataset.t; tipShow(ev, `${t}: ${S.mix[t]} request${S.mix[t] > 1 ? "s" : ""} (${Math.round(100 * S.mix[t] / total)}%)`); };
    c.onmouseleave = tipHide;
  });
  $("legend").innerHTML = TIERS.map(t => `<li><i style="background:var(--t-${t})"></i>${t}<b>${S.mix[t] || 0}</b></li>`).join("");
}

function renderLatency(points) {
  S.latency = (points || []).map(p => ({ v: p.ms, tier: p.tier, ts: p.ts }));
  const vals = S.latency.map(p => p.v);
  $("lat-last").textContent = vals.length ? `${(vals.at(-1) / 1000).toFixed(1)} s` : "—";
  $("lat-min").textContent = vals.length ? `min ${(Math.min(...vals) / 1000).toFixed(1)} s` : "";
  $("lat-max").textContent = vals.length ? `max ${(Math.max(...vals) / 1000).toFixed(1)} s` : "";
  spark($("lat-spark"), S.latency, { h: 64, label: p => `${(p.v / 1000).toFixed(2)} s · ${esc(p.tier)} · ${esc(String(p.ts).slice(11, 16))}` });
}

function renderMemory(m, nightly) {
  const rag = m?.rag || {}, byKind = rag.by_kind || {};
  $("mem-tag").textContent = `${rag.items || 0} ITEMS`;
  $("rag-chips").innerHTML = ["image", "document", "transcript", "audio"].map(k => `<span>${k} ${byKind[k] || 0}</span>`).join("");
  const n = nightly || {};
  const pct = n.total ? Math.round(100 * (n.done + (n.skipped || 0)) / n.total) : 0;
  $("night-val").textContent = n.total ? `${esc(n.state)} · ${n.done}/${n.total}` : esc(n.state || "—");
  $("night-bar").style.width = pct + "%";
  $("convs").innerHTML = (m?.conversations || []).map(c =>
    `<li title="${esc(c.summary)}">${esc(c.title)}<span>${new Date(c.started_at * 1000).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" })}</span></li>`).join("")
    || `<li class="muted">No conversations yet.</li>`;
}

function addLog(e) {
  const li = document.createElement("li");
  li.innerHTML = `<time>${hhmm(new Date(e.ts * 1000 + S.offsetMin * 60000))}</time><span class="k">${esc(e.kind.replace("_done", ""))}</span><span>${esc(e.text)}</span>`;
  const log = $("log"); log.prepend(li);
  while (log.children.length > 60) log.lastChild.remove();
}

function setState(state, muted) {
  const st = muted ? "muted" : state;
  document.body.dataset.state = st;
  $("state-chip").textContent = st; $("core-state").textContent = st;
  $("mute-btn").textContent = muted ? "UNMUTE" : "MUTE";
  $("sub").textContent = { idle: "Listening for “hey Jarvis”.", listening: "Listening.", thinking: "Thinking…", speaking: "Speaking.", followup: "Go ahead — no wake word needed.", muted: "Muted. Wake word is off." }[st] || "";
}

function applySnapshot(s) {
  S.snap = s; S.offsetMin = s.clock_offset_minutes ?? 0;
  document.body.dataset.palette = s.palette;
  document.querySelectorAll(".palette button").forEach(b => b.setAttribute("aria-pressed", b.dataset.p === s.palette));
  setState(s.state, s.muted);
  if (!S.chatSeeded && $("chat-msgs")) {  // first load: show the last exchange
    S.chatSeeded = true;
    if (s.transcript) chatMe(s.transcript, false);
    if (s.reply) chatDone(s.reply);
  }
  const last = (s.recent || [])[0];
  $("core-model").textContent = last ? `${last.tier} · ${String(last.model || "").replace("claude-", "")}` : "—";
  renderWeather(s.weather); renderVitals(s.vitals); renderUsage(s.usage); renderMix(s.tier_mix);
  renderLatency(s.latency); renderMemory(s.memory, s.nightly);
  $("log").innerHTML = ""; (s.log || []).forEach(addLog);
}

async function refresh() {
  try { applySnapshot(await (await fetch("/api/snapshot")).json()); } catch (e) { $("state-chip").textContent = "offline"; }
}

/* ---------- live events ---------- */
function connect() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = m => {
    const e = JSON.parse(m.data);
    switch (e.kind) {
      case "state": setState(e.state, S.snap?.muted && e.state === "muted"); if (e.state === "thinking") chatBot(); break;
      case "mic_level": $("pulse").setAttribute("r", 96 + Math.min(1, e.level) * 30); break;
      case "transcript": if (e.text) chatMe(e.text, e.typed); addLog(e); break;
      case "reply_delta": chatDelta(e.text); break;
      case "reply_done": chatDone(e.text); addLog(e); break;
      case "vitals": renderVitals(e.vitals); break;
      case "weather": renderWeather(e.weather); break;
      case "request": case "memory": addLog({ ...e, text: e.kind === "request" ? `${e.tier} · ${e.model}` : `saved: ${e.title}` }); refresh(); break;
      case "tool": addLog({ ...e, text: `${e.tool} → ${e.action}` }); break;
      case "confirm": if (e.question) addLog({ ...e, text: e.question + ("answer" in e ? (e.answer ? " → yes" : " → no") : "") }); break;
      case "ui": if (e.action === "palette") document.body.dataset.palette = e.value; else refresh(); break;
    }
  };
  ws.onclose = () => setTimeout(connect, 2000);
}

/* ---------- chat ---------- */
const CHAT = { bot: null, raw: "" };
const codeless = s => s.replace(/```[\s\S]*?(```|$)/g, "[code saved to file]");
function chatAdd(cls, text, via) {
  const box = $("chat-msgs"), el = document.createElement("div");
  el.className = "msg " + cls;
  if (via) { const v = document.createElement("span"); v.className = "via"; v.textContent = via; el.append(v); }
  const body = document.createElement("span"); body.textContent = text; el.append(body);
  box.append(el); box.scrollTop = box.scrollHeight;
  while (box.children.length > 200) box.firstChild.remove();
  return body;
}
function chatMe(text, typed) { chatAdd("me", text, typed ? "" : "🎙 voice"); }
function chatBot() { CHAT.raw = ""; CHAT.bot = chatAdd("bot pending", ""); }
function chatDelta(d) {
  if (!CHAT.bot) chatBot();
  CHAT.raw += d; CHAT.bot.textContent = codeless(CHAT.raw);
  const box = $("chat-msgs"); box.scrollTop = box.scrollHeight;
}
function chatDone(text) {
  if (!CHAT.bot) chatBot();
  CHAT.bot.textContent = codeless(text || CHAT.raw) || "(no answer)";
  CHAT.bot.parentElement.classList.remove("pending");
  CHAT.bot = null;
}
const input = $("chat-input");
input.addEventListener("input", () => { input.style.height = "auto"; input.style.height = input.scrollHeight + "px"; });
input.addEventListener("keydown", ev => { if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); $("chat-form").requestSubmit(); } });
$("chat-form").onsubmit = async ev => {
  ev.preventDefault();
  const text = input.value.trim();
  if (!text) return;
  input.value = ""; input.style.height = "auto";
  try {
    const r = await (await act("chat", text)).json();
    if (!r.ok) chatAdd("bot", "Couldn't send that (too long or empty).");
  } catch (e) { chatAdd("bot", "Jarvis isn't reachable right now."); }
};
$("new-chat").onclick = () => { act("new_chat"); $("chat-msgs").replaceChildren(); CHAT.bot = null; input.focus(); };

/* ---------- controls ---------- */
const act = (action, value) => fetch("/api/action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action, value }) });
document.querySelectorAll(".palette button").forEach(b => b.onclick = () => {
  document.body.dataset.palette = b.dataset.p;
  document.querySelectorAll(".palette button").forEach(x => x.setAttribute("aria-pressed", x === b));
  act("palette", b.dataset.p);
});
$("mute-btn").onclick = () => act(S.snap?.muted ? "unmute" : "mute").then(refresh);

tick(); refresh(); connect(); setInterval(refresh, 15000);
