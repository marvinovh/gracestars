/* grace mini app — движок экранов.
   экраны — разметка из макетов (screens/*.html) с {{подстановками}}, <template data-for>, <template data-if> и onClick="{{fn}}";
   логика — классы Screen с state/setState/renderVals, как в макетах. DOM обновляется морфингом, поэтому css-переходы и анимации не сбиваются. */
'use strict';

const TG = window.Telegram && window.Telegram.WebApp;
const IN_TG = !!(TG && TG.initData);
const G = { me: null, session: null, cache: {} };

/* ---------------- форматирование ---------------- */
const F = {
  int(n) { return String(Math.round(Number(n) || 0)).replace(/\B(?=(\d{3})+(?!\d))/g, ' '); },
  money(v) {
    v = Number(v) || 0;
    const neg = v < 0; v = Math.abs(v);
    const s = v.toFixed(2).split('.');
    const i = s[0].replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
    return (neg ? '−' : '') + (s[1] === '00' ? i : i + ',' + s[1]);
  },
  money0(v) { return F.int(Math.round(Number(v) || 0)); },
  num(v, d) { v = Number(v) || 0; const r = d == null ? String(Math.round(v * 100) / 100) : v.toFixed(d); return r.replace('.', ','); },
  sec(s) {
    if (s == null) return '—';
    s = Math.max(0, Math.round(s));
    if (s < 60) return (s || 1) + ' с';
    if (s < 3600) { const m = Math.floor(s / 60), r = s % 60; return r && m < 10 ? m + ' мин ' + r + ' с' : m + ' мин'; }
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
    return m ? h + ' ч ' + m + ' мин' : h + ' ч';
  },
  left(s) { s = Math.max(0, s | 0); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60); return h + ' ч ' + m + ' мин'; },
  plural(n, a, b, c) { n = Math.abs(n) % 100; const d = n % 10; if (n > 10 && n < 20) return c; if (d > 1 && d < 5) return b; if (d === 1) return a; return c; },
  date(ts) { if (!ts) return '—'; const d = new Date(ts * 1000); return String(d.getDate()).padStart(2, '0') + '.' + String(d.getMonth() + 1).padStart(2, '0') + '.' + d.getFullYear(); },
  dm(ts) { if (!ts) return '—'; const d = new Date(ts * 1000); return String(d.getDate()).padStart(2, '0') + '.' + String(d.getMonth() + 1).padStart(2, '0'); },
  time(ts) {
    if (!ts) return '—';
    const d = new Date(ts * 1000), now = new Date();
    const hm = String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
    if (d.toDateString() === now.toDateString()) return hm;
    const y = new Date(now); y.setDate(now.getDate() - 1);
    if (d.toDateString() === y.toDateString()) return 'вчера, ' + hm;
    return F.dm(ts) + ', ' + hm;
  },
  ago(ts) { return ts ? F.sec(Date.now() / 1000 - ts) + ' назад' : '—'; },
  // юзернейм длиннее 16 символов → первые 16 + «...»
  uname(u) { u = String(u || '').replace(/^@/, ''); return '@' + (u.length > 16 ? u.slice(0, 16) + '...' : u); },
  initial(name) { name = String(name || '?'); return name.charAt(name.charAt(0) === '@' ? 1 : 0).toUpperCase() || '?'; },
  esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); },
};
const PAL = ['#3A6FB0', '#8A5A9E', '#3F8A6B', '#B0703A', '#5A62B5', '#A2534F', '#4C7F96'];
const MONTHS = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];

/* ---------------- нижний регистр (стиль бренда, как в боте) ----------------
   все тексты интерфейса — строчными. не трогаем: @юзернеймы, коды и аббревиатуры латиницей (TON, VPN, промокоды),
   и слова-исключения. элементы с data-raw (предпросмотр рассылки и т.п.) показываются как есть */
const LC_KEEP = new Set(['СБП', 'РФ', 'TON', 'Telegram', 'VPN', 'USDT', 'LTE']);
function lcTok(t) {
  const core = t.replace(/^[^@\wА-Яа-яЁё]+|[^\wА-Яа-яЁё]+$/g, '');
  if (core.charAt(0) === '@') return core.length > 17 ? t.replace(core, F.uname(core)) : t;  // длинные @юзернеймы — с лимитом
  if (!core || LC_KEEP.has(core)) return t;
  if (core !== 'ID' && /^[A-Z][A-Z0-9_-]+$/.test(core)) return t;
  return t.toLowerCase();
}
function lc(s) { return s && /[A-ZА-ЯЁ]/.test(s) ? String(s).replace(/\S+/g, lcTok) : s; }
function lcStatic(s) { return s.indexOf('{{') < 0 ? lc(s) : s.split(/(\{\{[^}]*\}\})/).map((p, i) => i % 2 ? p : lc(p)).join(''); }
const LC_ATTRS = ['placeholder', 'aria-label', 'title', 'alt'];
function lcTree(node) {
  for (const n of Array.from(node.childNodes)) {
    if (n.nodeType === 3) { if (n.nodeValue.trim()) n.nodeValue = lcStatic(n.nodeValue); continue; }
    if (n.nodeType !== 1 || n.hasAttribute('data-raw') || n.tagName === 'STYLE' || n.tagName === 'SCRIPT') continue;
    for (const a of LC_ATTRS) if (n.hasAttribute(a)) n.setAttribute(a, lcStatic(n.getAttribute(a)));
    lcTree(n.tagName === 'TEMPLATE' ? n.content : n);
  }
}

/* ---------------- api ---------------- */
async function api(path, opts) {
  opts = opts || {};
  const headers = { 'Content-Type': 'application/json' };
  if (IN_TG) headers['X-Init-Data'] = TG.initData;
  else if (G.session) headers['X-Session'] = G.session;
  let res;
  try {
    res = await fetch('/api' + path, { method: opts.method || (opts.body ? 'POST' : 'GET'), headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
  } catch (e) {
    throw new Error('нет связи с сервером — проверьте интернет');
  }
  let data = {};
  try { data = await res.json(); } catch (e) { }
  if (res.status === 401 && !IN_TG) { App.logout(true); throw new Error('нужно войти'); }
  if (!res.ok || data.error) throw new Error(data.error || ('ошибка ' + res.status));
  return data;
}

/* ---------------- шаблоны ---------------- */
/* css экрана изолируем: селекторы — внутри .scr[data-t="N"], имена @keyframes — с суффиксом.
   так стили разных экранов не конфликтуют, и при плавном переходе оба экрана выглядят правильно */
function scopeCss(css, id) {
  const kf = new Set();
  css.replace(/@keyframes\s+([\w-]+)/g, (_, n) => { kf.add(n); return _; });
  const fixAnim = body => body.replace(/(animation(?:-name)?\s*:)([^;}]*)/g, (_, a, v) => a + v.replace(/[\w-]+/g, w => kf.has(w) ? w + '_' + id : w));
  const pre = '.scr[data-t="' + id + '"] ';
  function walk(src) {
    let out = '', i = 0;
    while (i < src.length) {
      const o = src.indexOf('{', i);
      if (o < 0) break;
      const prelude = src.slice(i, o).trim();
      let d = 1, j = o + 1;
      while (j < src.length && d) { if (src[j] === '{') d++; else if (src[j] === '}') d--; j++; }
      const body = src.slice(o + 1, j - 1);
      if (/^@keyframes/.test(prelude)) out += prelude.replace(/@keyframes\s+([\w-]+)/, (_, n) => '@keyframes ' + n + '_' + id) + '{' + body + '}';
      else if (/^@media|^@supports/.test(prelude)) out += prelude + '{' + walk(body) + '}';
      else if (prelude) out += prelude.split(',').map(x => pre + x.trim()).join(',') + '{' + fixAnim(body) + '}';
      i = j;
    }
    return out;
  }
  return walk(css);
}

const Tpl = {
  cache: {}, pending: {}, n: 0,
  load(name) {
    if (this.cache[name]) return Promise.resolve(this.cache[name]);
    if (this.pending[name]) return this.pending[name];
    return (this.pending[name] = (async () => {
      const txt = await (await fetch('/screens/' + name + '.html', { cache: 'no-cache' })).text();
      const m = txt.match(/^<style>([\s\S]*?)<\/style>/);
      const t = document.createElement('template');
      // атрибуты с {{…}} прячем под data-b-*, иначе браузер ругается на «невалидные» svg-атрибуты еще до подстановки
      t.innerHTML = (m ? txt.slice(m[0].length) : txt).replace(/(\s)([A-Za-z][\w:-]*)="([^"]*\{\{[^"]*)"/g, '$1data-b-$2="$3"');
      lcTree(t.content);
      const id = ++this.n;
      if (m) { const st = document.createElement('style'); st.textContent = scopeCss(m[1], id); document.head.appendChild(st); }
      const nav = t.content.querySelector('nav[aria-label^="разделы"]');
      const cur = nav && nav.querySelector('a[aria-current]');
      delete this.pending[name];
      return (this.cache[name] = { id, root: t.content, nav: nav ? { group: /админ/.test(nav.getAttribute('aria-label')) ? 'admin' : 'client', cur: cur ? cur.getAttribute('href') : null } : null });
    })().catch(e => { delete this.pending[name]; throw e; }));
  },
  preload(names) { names.forEach(n => this.load(n).catch(() => { })); },
};

const EV_MAP = { onclick: 'click', onchange: 'change', onmousedown: 'mousedown', onmousemove: 'mousemove', onmouseup: 'mouseup', onmouseleave: 'mouseleave', oninput: 'input' };
const BOOL_ATTRS = { disabled: 1, checked: 1, hidden: 1, open: 1 };
const RX = /\{\{\s*([\w.$]+)\s*\}\}/g;

function lookup(scope, path) {
  if (path === 'true') return true;
  if (path === 'false') return false;
  const parts = path.split('.');
  let v = scope[parts[0]];
  for (let i = 1; i < parts.length && v != null; i++) v = v[parts[i]];
  return v;
}
function interp(str, scope) {
  return str.replace(RX, (_, p) => { const v = lookup(scope, p); return v == null || v === false ? '' : String(v); });
}
const hasStatic = new WeakMap();
function isStatic(node) {
  if (hasStatic.has(node)) return hasStatic.get(node);
  let st;
  if (node.nodeType === 3) st = node.nodeValue.indexOf('{{') < 0;
  else if (node.nodeType === 1) {
    st = node.tagName !== 'TEMPLATE';
    if (st) for (const a of node.attributes) if (a.value.indexOf('{{') >= 0 || EV_MAP[a.name] || a.name.indexOf('data-b-') === 0) { st = false; break; }
    if (st) for (const c of node.childNodes) if (!isStatic(c)) { st = false; break; }
  } else st = true;
  hasStatic.set(node, st);
  return st;
}

function interpLc(str, scope) {
  return str.replace(RX, (_, p) => { const v = lookup(scope, p); return v == null || v === false ? '' : lc(String(v)); });
}
function renderInto(srcParent, scope, out, ctx, raw) {
  for (const n of srcParent.childNodes) {
    if (n.nodeType === 3) {
      out.appendChild(document.createTextNode(n.nodeValue.indexOf('{{') >= 0 ? (raw ? interp : interpLc)(n.nodeValue, scope) : n.nodeValue));
      continue;
    }
    if (n.nodeType !== 1) continue;
    if (n.tagName === 'TEMPLATE') {
      if (n.hasAttribute('data-for')) {
        const list = lookup(scope, n.getAttribute('data-for')) || [];
        const as = n.getAttribute('data-as');
        for (let i = 0; i < list.length; i++) {
          const s2 = Object.create(scope); s2[as] = list[i];
          renderInto(n.content, s2, out, ctx, raw);
        }
      } else if (n.hasAttribute('data-if')) {
        if (lookup(scope, n.getAttribute('data-if'))) renderInto(n.content, scope, out, ctx, raw);
      }
      continue;
    }
    if (isStatic(n)) { out.appendChild(document.importNode(n, true)); continue; }
    const el = document.importNode(n, false);
    for (const a of Array.from(n.attributes)) {
      let name = a.name;
      if (name.indexOf('data-b-') === 0) { el.removeAttribute(name); name = name.slice(7); }
      const ev = EV_MAP[name];
      if (ev) {
        el.removeAttribute(name);
        const m = a.value.match(/^\{\{\s*([\w.$]+)\s*\}\}$/);
        const fn = m && lookup(scope, m[1]);
        if (typeof fn === 'function') {
          const id = 'h' + (++ctx.n);
          ctx.h[id] = fn;
          const type = ev === 'change' && /^(INPUT|TEXTAREA)$/.test(n.tagName) && n.getAttribute('type') !== 'checkbox' ? 'input' : ev;
          el.setAttribute('data-on-' + type, id);
        }
        continue;
      }
      if (a.value.indexOf('{{') < 0) continue;
      const whole = a.value.match(/^\{\{\s*([\w.$]+)\s*\}\}$/);
      const val = whole ? lookup(scope, whole[1]) : interp(a.value, scope);
      if (BOOL_ATTRS[name]) { if (val && val !== 'false') el.setAttribute(name, ''); else el.removeAttribute(name); continue; }
      if (name === 'value' && n.tagName === 'TEXTAREA') { el.textContent = val == null ? '' : String(val); continue; }
      el.setAttribute(name, val == null ? '' : (name === 'placeholder' && !raw ? lc(String(val)) : String(val)));
    }
    if (n.tagName !== 'TEXTAREA') renderInto(n, scope, el, ctx, raw || n.hasAttribute('data-raw'));
    out.appendChild(el);
  }
}

/* ---------------- события (делегирование) ---------------- */
const Handlers = { map: {} };
function evProxy(e, el) {
  return { target: e.target, currentTarget: el, clientX: e.clientX, clientY: e.clientY, key: e.key, nativeEvent: e,
    preventDefault() { e.preventDefault(); }, stopPropagation() { e.stopPropagation(); } };
}
['click', 'input', 'change', 'mousedown', 'mousemove', 'mouseup'].forEach(type => {
  document.addEventListener(type, e => {
    const el = e.target.closest && e.target.closest('[data-on-' + type + ']');
    if (!el) return;
    const fn = Handlers.map[el.getAttribute('data-on-' + type)];
    if (fn) {
      if (type === 'click' && el.tagName === 'A') e.preventDefault();
      try { fn(evProxy(e, el)); } catch (err) { console.error(err); }
    }
  }, true);
});
document.addEventListener('mouseleave', e => {
  const el = e.target;
  if (!el.getAttribute) return;
  const id = el.getAttribute('data-on-mouseleave');
  if (id && Handlers.map[id]) Handlers.map[id](evProxy(e, el));
}, true);

/* ---------------- экраны ---------------- */
class Screen {
  constructor(params) { this.params = params || {}; this.state = {}; this.alive = true; this.timers = []; }
  setState(p) { Object.assign(this.state, p); App.schedule(); }
  renderVals() { return {}; }
  async load() { }
  unmount() { this.alive = false; this.timers.forEach(t => clearInterval(t)); }
  every(ms, fn) { this.timers.push(setInterval(fn, ms)); }
  later(ms, fn) { const t = setTimeout(() => { if (this.alive) fn(); }, ms); this.timers.push(t); return t; }
}

/* ---------------- ui: тосты, шторки, подтверждения ---------------- */
function lcDom(root) {
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
    acceptNode: n => n.nodeType === 1 ? (n.hasAttribute('data-raw') || n.tagName === 'TEXTAREA' ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_SKIP) : NodeFilter.FILTER_ACCEPT });
  for (let t = w.nextNode(); t; t = w.nextNode()) t.nodeValue = lc(t.nodeValue);
  root.querySelectorAll('[placeholder],[aria-label]').forEach(e => LC_ATTRS.forEach(a => { if (e.hasAttribute(a)) e.setAttribute(a, lc(e.getAttribute(a))); }));
}
const UI = {
  toast(text, kind) {
    const el = document.createElement('div');
    el.className = 'g-toast';
    const icon = kind === 'err'
      ? '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#FF8A84" stroke-width="2.6" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>'
      : '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#4CE06A" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12.5l5 5L20 6.5"/></svg>';
    el.innerHTML = icon + '<span>' + F.esc(lc(String(text))) + '</span>';
    document.body.appendChild(el);
    if (kind === 'err') UI.haptic('error'); else UI.haptic('success');
    setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 320); }, kind === 'err' ? 3400 : 2200);
  },
  err(e) { UI.toast(e && e.message ? e.message : String(e), 'err'); },
  haptic(kind) {
    try {
      if (!IN_TG || !TG.HapticFeedback) return;
      if (kind === 'success' || kind === 'error' || kind === 'warning') TG.HapticFeedback.notificationOccurred(kind);
      else if (kind === 'select') TG.HapticFeedback.selectionChanged();
      else TG.HapticFeedback.impactOccurred(kind || 'light');
    } catch (e) { }
  },
  confirm(text) {
    return new Promise(res => {
      text = lc(String(text));
      if (IN_TG && TG.showConfirm) { try { TG.showConfirm(text, ok => res(!!ok)); return; } catch (e) { } }
      res(window.confirm(text));
    });
  },
  /* шторка в стиле макетов: поля ввода, кнопка действия */
  sheet(opts) {
    return new Promise(resolve => {
      const bg = document.createElement('div');
      bg.className = 'g-sheet-bg';
      const fields = (opts.fields || []).map((f, i) => f.textarea
        ? `<label style="display:flex;flex-direction:column;gap:6px;font-size:13px;color:#9A949E;font-weight:600">${F.esc(f.label)}<textarea data-i="${i}" rows="4" placeholder="${F.esc(f.ph || '')}" style="border-radius:16px;border:0.5px solid rgba(255,255,255,0.1);background:#1D1A21;color:#FFFFFF;font-family:inherit;font-size:15px;padding:12px 14px;resize:none;outline:none">${F.esc(f.value || '')}</textarea></label>`
        : `<label style="display:flex;flex-direction:column;gap:6px;font-size:13px;color:#9A949E;font-weight:600">${F.esc(f.label)}<input data-i="${i}" type="text" inputmode="${f.numeric ? 'decimal' : 'text'}" value="${F.esc(f.value || '')}" placeholder="${F.esc(f.ph || '')}" style="height:50px;border-radius:14px;border:0.5px solid rgba(255,255,255,0.1);background:#1D1A21;color:#FFFFFF;font-family:inherit;font-size:17px;font-weight:700;padding:0 14px;box-sizing:border-box;width:100%;outline:none"></label>`).join('');
      const list = opts.html || '';
      bg.innerHTML = `<div class="g-sheet">
        <div style="align-self:center;width:40px;height:5px;border-radius:3px;background:#3A3540"></div>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px"><h2 style="margin:0;font-size:22px;font-weight:700;line-height:1.2">${F.esc(opts.title || '')}</h2><button type="button" data-x aria-label="Закрыть" style="width:36px;height:36px;border-radius:18px;border:0;background:#221F26;color:#C9C3CC;cursor:pointer;display:flex;align-items:center;justify-content:center;padding:0;flex:none"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div>
        ${opts.text ? `<div style="font-size:14px;color:#9A949E;line-height:1.45">${F.esc(opts.text)}</div>` : ''}
        ${fields}${list}
        ${opts.action ? `<button type="button" data-ok style="height:54px;border-radius:27px;border:0;background:${opts.danger ? 'rgba(255,105,97,0.16)' : 'linear-gradient(135deg, #FF8C27, #FCB825)'};color:${opts.danger ? '#FF8A84' : '#1A0E00'};font-family:inherit;font-size:17px;font-weight:700;cursor:pointer;${opts.danger ? '' : 'box-shadow:0 12px 30px rgba(255,140,39,0.4)'}">${F.esc(opts.action)}</button>` : ''}
      </div>`;
      lcDom(bg);
      document.getElementById('overlay').appendChild(bg);
      const close = val => {
        bg.querySelector('.g-sheet').classList.add('out'); bg.style.opacity = '0';
        setTimeout(() => bg.remove(), 250);
        if (IN_TG && TG.BackButton) App.syncBack();
        resolve(val);
      };
      bg.addEventListener('click', e => { if (e.target === bg || e.target.closest('[data-x]')) close(null); });
      const okb = bg.querySelector('[data-ok]');
      if (okb) okb.addEventListener('click', () => close(Array.from(bg.querySelectorAll('[data-i]')).map(x => x.value)));
      if (opts.onMount) opts.onMount(bg, close);
      const first = bg.querySelector('[data-i]');
      if (first) setTimeout(() => first.focus(), 350);
    });
  },
  /* копирование с запасными путями (в webview telegram clipboard API часто молча не работает, особенно после await);
     возвращает true только если реально скопировали, иначе показываем окно со ссылкой — выделить и скопировать вручную */
  async copy(text, okMsg) {
    let ok = false;
    try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); ok = true; } } catch (e) { }
    if (!ok) {
      try {
        const ta = document.createElement('textarea');
        ta.value = text; ta.setAttribute('readonly', ''); ta.style.cssText = 'position:fixed;left:0;top:0;width:1px;height:1px;opacity:0;font-size:16px';
        document.body.appendChild(ta); ta.focus(); ta.select(); ta.setSelectionRange(0, text.length);
        ok = document.execCommand('copy'); ta.remove();
      } catch (e) { }
    }
    if (ok) { UI.toast(okMsg || 'скопировано'); return true; }
    UI.sheet({ title: 'скопируйте вручную', text: 'автоматически скопировать не вышло — зажмите ссылку, выделите и скопируйте',
      html: '<div data-raw style="user-select:text;-webkit-user-select:text;word-break:break-all;border-radius:14px;background:#1D1A21;padding:14px;font-size:15px;font-weight:700;color:#FFC46B">' + F.esc(text) + '</div>' });
    return false;
  },
  open(url) {
    if (!url) return;
    if (IN_TG) {
      if (/^https:\/\/t\.me\//.test(url)) TG.openTelegramLink(url); else TG.openLink(url);
    } else window.open(url, '_blank', 'noopener');
  },
};

/* ---------------- звук рулетки (WebAudio, без файлов): щелчки барабана как в кейс-баттлах и победный перелив ---------------- */
const Sfx = {
  ctx: null,
  init() {
    try {
      if (!this.ctx) this.ctx = new (window.AudioContext || window.webkitAudioContext)();
      if (this.ctx.state === 'suspended') this.ctx.resume();
    } catch (e) { this.ctx = null; }
  },
  env(g, t, a, peak, d) { g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(peak, t + a); g.gain.exponentialRampToValueAtTime(0.0001, t + a + d); },
  tick(speed) {
    const c = this.ctx; if (!c) return;
    const t = c.currentTime;
    // щелчок: короткий высокий тон + шумовой «клак»
    const o = c.createOscillator(), g = c.createGain();
    o.type = 'square'; o.frequency.setValueAtTime(1750 + Math.random() * 200 + speed * 400, t);
    o.frequency.exponentialRampToValueAtTime(900, t + 0.035);
    this.env(g, t, 0.002, 0.11, 0.04);
    const len = Math.floor(c.sampleRate * 0.03), buf = c.createBuffer(1, len, c.sampleRate), ch = buf.getChannelData(0);
    for (let i = 0; i < len; i++) ch[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 3);
    const nz = c.createBufferSource(), ng = c.createGain(), hp = c.createBiquadFilter();
    nz.buffer = buf; hp.type = 'highpass'; hp.frequency.value = 2500;
    ng.gain.value = 0.22;
    o.connect(g).connect(c.destination); nz.connect(hp).connect(ng).connect(c.destination);
    o.start(t); o.stop(t + 0.06); nz.start(t);
  },
  whoosh() {
    const c = this.ctx; if (!c) return;
    const t = c.currentTime, len = Math.floor(c.sampleRate * 0.6), buf = c.createBuffer(1, len, c.sampleRate), ch = buf.getChannelData(0);
    for (let i = 0; i < len; i++) ch[i] = Math.random() * 2 - 1;
    const s = c.createBufferSource(), f = c.createBiquadFilter(), g = c.createGain();
    s.buffer = buf; f.type = 'bandpass'; f.Q.value = 1.2;
    f.frequency.setValueAtTime(300, t); f.frequency.exponentialRampToValueAtTime(3200, t + 0.5);
    this.env(g, t, 0.15, 0.18, 0.45);
    s.connect(f).connect(g).connect(c.destination); s.start(t);
  },
  win(big) {
    const c = this.ctx; if (!c) return;
    const t = c.currentTime;
    const notes = big ? [523.25, 659.25, 783.99, 1046.5, 1318.5, 1567.98] : [659.25, 830.61, 987.77, 1318.5];
    notes.forEach((f, i) => {
      const o = c.createOscillator(), o2 = c.createOscillator(), g = c.createGain();
      o.type = 'triangle'; o2.type = 'sine';
      o.frequency.value = f; o2.frequency.value = f * 2.005;
      const st = t + i * 0.075;
      this.env(g, st, 0.01, 0.22, big ? 0.9 : 0.6);
      o.connect(g); o2.connect(g); g.connect(c.destination);
      o.start(st); o2.start(st); o.stop(st + 1.2); o2.stop(st + 1.2);
    });
    // искры
    for (let i = 0; i < (big ? 14 : 8); i++) {
      const o = c.createOscillator(), g = c.createGain(), st = t + 0.25 + Math.random() * 0.7;
      o.type = 'sine'; o.frequency.value = 2400 + Math.random() * 2600;
      this.env(g, st, 0.005, 0.05, 0.12);
      o.connect(g).connect(c.destination); o.start(st); o.stop(st + 0.2);
    }
  },
  lose() {
    const c = this.ctx; if (!c) return;
    const t = c.currentTime;
    [392, 311.13].forEach((f, i) => {
      const o = c.createOscillator(), g = c.createGain(), st = t + i * 0.16;
      o.type = 'triangle'; o.frequency.setValueAtTime(f, st); o.frequency.exponentialRampToValueAtTime(f * 0.85, st + 0.3);
      this.env(g, st, 0.01, 0.16, 0.35);
      o.connect(g).connect(c.destination); o.start(st); o.stop(st + 0.5);
    });
  },
};
