// Shared helpers for all three dashboards.
let CURRENCY = 'ل.س';
let TABLES = 12;

const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const money = (v) => Number(v || 0).toLocaleString('en-US', { maximumFractionDigits: 0 }) + '\u00a0' + CURRENCY;   // 1,100 ل.س
const moneyBig = (v) => money(v).replace(CURRENCY, `<small style="font-size:.42em;font-weight:600">${esc(CURRENCY)}</small>`);
const hhmm = (iso) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
function since(iso) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return Math.floor(s) + 's';
  const m = Math.floor(s / 60);
  if (m < 60) return m + ' min';
  return Math.floor(m / 60) + 'h ' + (m % 60) + 'm';
}

async function api(path, body) {
  const opts = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

async function loadConfig() {
  try {
    const c = await api('/api/config');
    CURRENCY = c.currency;
    TABLES = c.tables;
  } catch (_) { /* keep defaults */ }
}

// Real-time updates from the server. onEvent(type, data); onStatus(connected)
function live(onEvent, onStatus) {
  const es = new EventSource('/api/stream');
  es.onopen = () => onStatus && onStatus(true);
  es.onerror = () => onStatus && onStatus(false);
  es.onmessage = (e) => {
    try { const m = JSON.parse(e.data); onEvent(m.type, m.data); } catch (_) { /* ignore */ }
  };
  return es;
}

function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

function toast(text) {
  let el = $('#toast');
  if (!el) { el = document.createElement('div'); el.id = 'toast'; el.className = 'toast'; document.body.appendChild(el); }
  el.textContent = text;
  el.classList.add('show');
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove('show'), 2600);
}

const STATUS_LABEL = { new: 'New', preparing: 'Preparing', ready: 'Ready', served: 'Served', cancelled: 'Cancelled' };
const statusPill = (s) => `<span class="pill st-${s}">${STATUS_LABEL[s] || s}</span>`;
