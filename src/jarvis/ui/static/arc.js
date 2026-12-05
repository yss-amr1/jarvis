"use strict";
/* Full-screen J.A.R.V.I.S. HUD. Data: /api/snapshot (poll) + /ws (live events). Mode is set by the desktop
   shell through window.jarvisMode("full" | "strip" | "hidden"), or ?mode= for testing in a browser. */
const $ = id => document.getElementById(id);
const S = { offsetMin: 0, reply: "", steps: [], state: "idle" };
const STATE_LABEL = { idle: "STANDBY", listening: "LISTENING", thinking: "THINKING", speaking: "SPEAKING",
  followup: "AWAITING YOU", muted: "MUTED" };
const pct = (a, b) => (b ? Math.round((a / b) * 100) : 0);
const fmtRate = bps => bps > 1e6 ? (bps / 1e6).toFixed(1) + " MB/s" : Math.round((bps || 0) / 1e3) + " kB/s";

function setBar(id, value, text) {
  const b = $(id + "-b");
  if (!b) return;
  const v = Math.max(0, Math.min(100, value || 0));
  b.style.width = v + "%";
  b.className = v >= 90 ? "crit" : v >= 75 ? "warn" : "";
  $(id).textContent = text != null ? text : Math.round(v) + "%";
}

function resetIn(epoch) {
  if (!epoch) return "";
  const s = Math.max(0, epoch - Date.now() / 1000);
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return "resets in " + (d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`);
}

function setState(state) {
  S.state = state || "idle";
  document.body.dataset.state = S.state;
  $("state").textContent = STATE_LABEL[S.state] || S.state.toUpperCase();
  $("strip-state").textContent = S.state === "speaking" ? "SPEAKING" : "WORKING";
  if (S.state !== "speaking") drawWave(0);
}

function addStep(text) {
  S.steps.push(text);
  S.steps = S.steps.slice(-6);
  $("steps").innerHTML = "";
  S.steps.forEach(t => { const li = document.createElement("li"); li.textContent = t; $("steps").appendChild(li); });
  $("strip-action").textContent = text;
}

/* radial waveform while speaking (synthetic: the voice level isn't streamed) */
function drawWave(level) {
  const g = $("wave");
  g.innerHTML = "";
  if (!level) return;
  const n = 64;
  for (let i = 0; i < n; i++) {
    const a = (i / n) * Math.PI * 2;
    const len = 6 + level * (8 + 22 * Math.abs(Math.sin(i * 1.7 + performance.now() / 160)));
    const r0 = 150, r1 = r0 + len;
    const l = document.createElementNS("http://www.w3.org/2000/svg", "line");
    l.setAttribute("x1", (Math.cos(a) * r0).toFixed(1)); l.setAttribute("y1", (Math.sin(a) * r0).toFixed(1));
    l.setAttribute("x2", (Math.cos(a) * r1).toFixed(1)); l.setAttribute("y2", (Math.sin(a) * r1).toFixed(1));
    g.appendChild(l);
  }
}
setInterval(() => { if (S.state === "speaking") drawWave(0.7 + Math.random() * 0.3); }, 90);

function tick() {
  const now = new Date(Date.now() + S.offsetMin * 60000);
  const p = n => String(n).padStart(2, "0");
  // now is already shifted to local time (clock_offset_minutes): read it as UTC
  $("time").textContent = `${p(now.getUTCHours())}:${p(now.getUTCMinutes())}`;
  $("secs").textContent = `:${p(now.getUTCSeconds())}`;
  const date = now.toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short", year: "numeric", timeZone: "UTC" }).toUpperCase();
  $("date").textContent = date;
  $("date2").textContent = date;
}

function renderSpark(hourly) {
  const svg = $("spark");
  if (!hourly || hourly.length < 2) { svg.innerHTML = ""; return; }
  const t = hourly.map(h => h.temp), lo = Math.min(...t), hi = Math.max(...t), span = (hi - lo) || 1;
  const pts = t.map((v, i) => [(i / (t.length - 1)) * 240, 54 - ((v - lo) / span) * 46]);
  const d = pts.map((q, i) => (i ? "L" : "M") + q[0].toFixed(1) + " " + q[1].toFixed(1)).join(" ");
  svg.innerHTML = `<path class="area" d="${d} L240 60 L0 60 Z"/><path class="line" d="${d}"/>`;
  $("spark-a").textContent = `${hourly[0].hour} ${Math.round(t[0])}°`;
  $("spark-b").textContent = `${hourly[hourly.length - 1].hour} ${Math.round(t[t.length - 1])}°`;
}

function renderVitals(v) {
  if (!v) return;
  setBar("cpu", v.cpu);
  setBar("ram", pct(v.ram_used, v.ram_total));
  setBar("disk", pct(v.disk_used, v.disk_total));
  if (v.battery != null) setBar("bat", v.battery, v.battery + "%" + (v.plugged ? " ⚡" : ""));
  $("down").textContent = fmtRate(v.net_down_bps);
  $("up").textContent = fmtRate(v.net_up_bps);
}

function renderWeather(w) {
  if (!w) return;
  $("w-temp").textContent = w.temp_c != null ? Math.round(w.temp_c) + "°" : "--°";
  $("w-label").textContent = (w.label || "").toUpperCase();
  $("w-cond").textContent = `${(w.condition || "").toUpperCase()} · ${w.humidity ?? "--"}% RH`;
  renderSpark(w.hourly);
}

function renderUsage(u) {
  const f = (u && u.five_hour) || {}, s = (u && u.seven_day) || {};
  setBar("u5", f.used_pct); $("u5-reset").textContent = resetIn(f.resets_at);
  setBar("u7", s.used_pct); $("u7-reset").textContent = resetIn(s.resets_at);
}

function applySnapshot(s) {
  S.offsetMin = s.clock_offset_minutes ?? 0;
  document.body.dataset.palette = s.palette || "cyan";
  setState(s.state);
  if (s.transcript) $("you").textContent = s.transcript;
  if (s.reply && !S.reply) $("reply").textContent = s.reply;
  const last = (s.recent || [])[0];
  $("model").textContent = last && last.model ? String(last.model).replace("claude-", "").toUpperCase() : "";
  renderVitals(s.vitals); renderWeather(s.weather); renderUsage(s.usage);
}

async function refresh() {
  try { applySnapshot(await (await fetch("/api/snapshot")).json()); } catch (e) { $("state").textContent = "OFFLINE"; }
}

function connect() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = m => {
    const e = JSON.parse(m.data);
    switch (e.kind) {
      case "state":
        setState(e.state);
        if (e.state === "listening") { S.reply = ""; $("reply").textContent = ""; }
        if (e.state === "idle") { S.steps = []; $("steps").innerHTML = ""; }
        break;
      case "mic_level": $("pulse").setAttribute("r", 104 + Math.min(1, e.level || 0) * 34); break;
      case "transcript": $("you").textContent = e.text; break;
      case "reply_delta":
        S.reply += e.text;
        $("reply").textContent = S.reply.replace(/```[\s\S]*?(```|$)/g, "[code saved to a file]");
        break;
      case "computer": addStep(e.action); break;
      case "request": $("model").textContent = `${(e.tier || "").toUpperCase()} · ${String(e.model || "").replace("claude-", "").toUpperCase()}`; break;
      case "vitals": renderVitals(e.vitals); break;
      case "weather": renderWeather(e.weather); break;
      case "ui": if (e.action === "palette") document.body.dataset.palette = e.value; break;
    }
  };
  ws.onclose = () => setTimeout(connect, 2000);
}

/* desktop shell hooks */
window.jarvisMode = mode => { document.body.dataset.mode = mode; if (mode === "full") refresh(); };
function dismiss() {
  if (window.pywebview && window.pywebview.api && window.pywebview.api.dismiss) window.pywebview.api.dismiss();
  else document.body.dataset.mode = "hidden";
}
document.addEventListener("keydown", e => { if (e.key === "Escape") dismiss(); });
document.addEventListener("click", dismiss);

const qs = new URLSearchParams(location.search);
if (qs.get("mode")) document.body.dataset.mode = qs.get("mode");
tick(); setInterval(tick, 1000);
refresh(); setInterval(refresh, 10000);
connect();
