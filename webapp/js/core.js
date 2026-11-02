/* grace mini app — движок экранов.
   экраны — разметка из макетов (screens/*.html) с {{подстановками}}, <template data-for>, <template data-if> и onClick="{{fn}}";
   логика — классы Screen с state/setState/renderVals, как в макетах. DOM обновляется морфингом, поэтому css-переходы и анимации не сбиваются. */
'use strict';

let TG = window.Telegram && window.Telegram.WebApp;
/* права сотрудника из /api/me: can('orders_manage') */
const can = p => !!(G.me && G.me.perms && G.me.perms.indexOf(p) >= 0);

/* initData: из telegram-web-app.js, а если скрипт не отработал (блокировки, сбой webview на windows) — напрямую из адреса запуска
   (#tgWebAppData=…) или из sessionStorage, куда его кладет telegram. иначе клиент считался «браузером» и просил войти как админ */
function launchInitData() {
  try { if (TG && TG.initData) return TG.initData; } catch (e) { }
  try {
    const h = new URLSearchParams(location.hash.replace(/^#/, '')).get('tgWebAppData');
    if (h) return h;
  } catch (e) { }
  try {
    const v = JSON.parse(sessionStorage.getItem('__telegram__initParams') || 'null');
    if (v && v.tgWebAppData) return v.tgWebAppData;
  } catch (e) { }
  return '';
}
const INIT_DATA = launchInitData();
const IN_TG = !!INIT_DATA;
if (IN_TG && !TG) {   // скрипт telegram не загрузился — минимальная заглушка, чтобы мини-апп работал
  const q = new URLSearchParams(INIT_DATA); let user = null; try { user = JSON.parse(q.get('user') || 'null'); } catch (e) { }
  const noop = () => { };
  TG = { initData: INIT_DATA, initDataUnsafe: { user, start_param: q.get('start_param') || '' }, ready: noop, expand: noop, setHeaderColor: noop, setBackgroundColor: noop,
    BackButton: { show: noop, hide: noop, onClick: noop }, HapticFeedback: { notificationOccurred: noop, selectionChanged: noop, impactOccurred: noop },
    openLink: u => window.open(u, '_blank'), openTelegramLink: u => window.open(u, '_blank'), onEvent: noop };
}
const G = { me: null, session: null, cache: {} };
/* партнерский бот: мини-апп открыт из бота партнера (?pb=<id бота>) — запросы с X-Pb, его название вместо grace, без grace plus */
G.pb = (() => { try { const v = new URLSearchParams(location.search).get('pb'); return v && /^\d{5,15}$/.test(v) ? v : null; } catch (e) { return null; } })();
G.brand = null;
function brandText(s) { return G.brand && typeof s === 'string' ? s.replace(/grace(?!\s*plus)(\s+stars)?/gi, G.brand) : s; }

/* темы мини-аппа (grace plus): фирменные оранжевые цвета подменяются в тексте шаблонов, в подставленных стилях и в style.css.
   без css-фильтров: hue-rotate на всём приложении ломает «стекло» меню (backdrop-filter) и тормозит на слабых телефонах */
const THEME_KEYS = ['#FF8C27', '#FCB825', '#FFA53A', '#FFC46B', '#FFB547', '#FF9F30', '#FFD27A', '#1A0E00',
  '255,140,39', '255,165,58', '255,210,140', '255,190,110', '255,214,160', '255,150,50', '255,236,205', '255,170,80', '255,205,150', '255,190,120', '255,200,120', '255,179,64', '26,14,0'];
const THEMES = {
  gold: ['#E0A526', '#FFE38F', '#F0C04D', '#FFE29A', '#F5D06C', '#EBB840', '#FFEDB8', '#1F1700',
    '224,165,38', '240,192,77', '255,233,170', '245,215,130', '255,236,180', '235,185,60', '255,246,215', '240,200,100', '255,228,160', '248,220,140', '250,224,150', '242,196,80', '31,23,0'],
  neon: ['#FF2E9A', '#9B5CFF', '#FF57B8', '#FF9BD8', '#FF78C8', '#FF40A8', '#E2B6FF', '#17001F',
    '255,46,154', '255,87,184', '240,180,255', '230,140,240', '245,190,255', '220,70,200', '250,225,255', '235,110,220', '240,170,250', '238,160,248', '236,165,250', '245,90,190', '23,0,31'],
  ice: ['#1E90FF', '#4FE3E8', '#45ACFF', '#9AD9FF', '#6CC6FF', '#3399FF', '#BDEFFF', '#00131F',
    '30,144,255', '69,172,255', '180,230,255', '140,205,255', '190,232,255', '60,160,255', '225,245,255', '100,190,255', '170,222,255', '160,215,255', '165,218,255', '80,175,255', '0,19,31'],
};
const THEME_KEY = 'grace_theme' + (/[?&]pb=(\d+)/.exec(location.search) ? '_' + /[?&]pb=(\d+)/.exec(location.search)[1] : '');   // у партнерского бота своя тема
G.theme = (() => { try { const t = localStorage.getItem(THEME_KEY); return THEMES[t] ? t : 'classic'; } catch (e) { return 'classic'; } })();
const THEME_RX = new RegExp('(' + THEME_KEYS.filter(k => k[0] === '#').join('|') + ')\\b|rgba\\(\\s*(' + THEME_KEYS.filter(k => k[0] !== '#').map(k => k.split(',').join('\\s*,\\s*')).join('|') + ')\\s*,', 'gi');
function themed(txt) {
  const pal = THEMES[G.theme];
  if (!pal || typeof txt !== 'string') return txt;
  return txt.replace(THEME_RX, (m, hex, rgb) => {
    if (hex) { const i = THEME_KEYS.indexOf(hex.toUpperCase()); return i >= 0 ? pal[i] : m; }
    const i = THEME_KEYS.indexOf(rgb.replace(/\s+/g, '')); return i >= 0 ? 'rgba(' + pal[i] + ',' : m;
  });
}
function setTheme(t) {   // запомнить и перезагрузить: шаблоны уже разобраны со старыми цветами
  t = THEMES[t] ? t : 'classic';
  try { localStorage.setItem(THEME_KEY, t); if (localStorage.getItem(THEME_KEY) !== t) return; } catch (e) { return; }   // не сохранилось — без перезагрузки (иначе по кругу)
  location.reload();
}
async function applyThemeCss() {   // style.css тоже перекрашиваем: меню, шторки, ползунки
  if (!THEMES[G.theme]) return;
  try {
    const link = document.querySelector('link[href="/style.css"]');
    const css = await (await fetch('/style.css', { cache: 'no-cache' })).text();
    const st = document.createElement('style'); st.textContent = themed(css);
    document.head.appendChild(st); if (link) link.disabled = true;
  } catch (e) { }
}

/* статистика устройств: блоки «устройства» / «откуда заходят» (воронка мини-апп-админки и сводка десктопа) */
function deviceRows(dv) {
  const seen = (dv && dv.seen) || 0;
  const rows = list => (list || []).map((r, i) => ({ label: r.label, n: F.int(r.users), pct: seen ? Math.round(r.users / seen * 100) + '%' : '',
    w: Math.max(2, seen ? r.users / seen * 100 : 0).toFixed(1) + '%', d: (i * 0.06) + 's' }));
  return { devs: rows(dv && dv.devices), apps: rows(dv && dv.apps), devSeen: F.int(seen), devShow: seen > 0, devNone: !seen };
}

/* ---------------- форматирование ---------------- */
// строки теста наценки новичков (воронка десктопа и мини-аппа)
function abTestLines(t) {
  if (!t || !(t.on || t.a[0] || t.b[0])) return [];
  const f = (x) => x[1] + ' из ' + x[0] + (x[0] ? ' (' + Math.round(x[1] / x[0] * 100) + '%)' : '');
  const out = ['оплатили в течение 7 дней после первого счёта:',
    '· обычные дни, наценка ' + String(t.base).replace('.', ',') + '%: ' + f(t.a),
    '· тестовые дни, наценка ' + String(+(t.base + t.extra).toFixed(2)).replace('.', ',') + '%: ' + f(t.b)];
  if (Math.min(t.a[0], t.b[0]) < 30) out.push('пока мало данных, разница может быть случайной');
  if (!t.on) out.push('тест сейчас выключен');
  return out;
}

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
  left(s) { s = Math.max(0, s | 0); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60); return h ? h + ' ч ' + m + ' мин' : m + ' мин'; },
  plural(n, a, b, c) { n = Math.abs(n) % 100; const d = n % 10; if (n > 10 && n < 20) return c; if (d > 1 && d < 5) return b; if (d === 1) return a; return c; },
  // всё время — по москве, независимо от часового пояса браузера: поля даты читать через getUTC*
  msk(ts) { return new Date(((ts == null ? Date.now() / 1000 : ts) + 3 * 3600) * 1000); },
  date(ts) { if (!ts) return '—'; const d = F.msk(ts); return String(d.getUTCDate()).padStart(2, '0') + '.' + String(d.getUTCMonth() + 1).padStart(2, '0') + '.' + d.getUTCFullYear(); },
  dm(ts) { if (!ts) return '—'; const d = F.msk(ts); return String(d.getUTCDate()).padStart(2, '0') + '.' + String(d.getUTCMonth() + 1).padStart(2, '0'); },
  time(ts) {
    if (!ts) return '—';
    const d = F.msk(ts), day = t => Math.floor((t + 3 * 3600) / 86400), today = day(Date.now() / 1000);
    const hm = String(d.getUTCHours()).padStart(2, '0') + ':' + String(d.getUTCMinutes()).padStart(2, '0');
    if (day(ts) === today) return hm;
    if (day(ts) === today - 1) return 'вчера, ' + hm;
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
  if (core.indexOf('-') > 0 && /[A-Z]{2}/.test(core)) return t.split('-').map(lcTok).join('-');   // «API-партнёр»: аббревиатура остаётся, остальное — строчными
  if (core !== 'ID' && /^[A-Z][A-Z0-9_-]+$/.test(core)) return t;
  return t.toLowerCase();
}
function lc(s) { s = brandText(s); return s && /[A-ZА-ЯЁ]/.test(s) ? String(s).replace(/\S+/g, lcTok) : s; }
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
  if (IN_TG) {
    headers['X-Init-Data'] = INIT_DATA;
    const pf = TG && TG.platform;   // ios / android / tdesktop / macos / weba… — сервер считает устройства (статистика в воронке)
    if (pf) headers['X-Tg-Platform'] = pf;
    if (G.pb) headers['X-Pb'] = G.pb;
  } else if (G.session) headers['X-Session'] = G.session;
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
      const txt = themed(await (await fetch('/screens/' + name + '.html', { cache: 'no-cache' })).text());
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

const EV_MAP = { onclick: 'click', onpointerdown: 'pointerdown', onchange: 'change', onmousedown: 'mousedown', onmousemove: 'mousemove', onmouseup: 'mouseup', onmouseleave: 'mouseleave', oninput: 'input', onkeydown: 'keydown' };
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
      let val = whole ? lookup(scope, whole[1]) : interp(a.value, scope);
      if (G.theme !== 'classic' && typeof val === 'string' && !n.hasAttribute('data-noth') && (name === 'style' || name === 'fill' || name === 'stroke' || name === 'stop-color')) val = themed(val);   // цвета из renderVals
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
  return { target: e.target, currentTarget: el, clientX: e.clientX, clientY: e.clientY, key: e.key, button: e.button, nativeEvent: e,
    preventDefault() { e.preventDefault(); }, stopPropagation() { e.stopPropagation(); } };
}
['click', 'pointerdown', 'input', 'change', 'mousedown', 'mousemove', 'mouseup', 'keydown'].forEach(type => {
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
      let closed = false;
      const close = val => {
        if (closed) return; closed = true;
        // плавное закрытие: окно уезжает вниз, подложка растворяется, и только потом убираем из DOM (иначе экран «моргает»)
        bg.classList.add('closing'); bg.querySelector('.g-sheet').classList.add('out');
        setTimeout(() => bg.remove(), 360);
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

/* ---------------- звук рулетки (WebAudio, без файлов): мягкие «колокольчики» на пентатонике, общий реверб и фильтр —
   запуск нарастает плавным «вздохом», прокрутка звучит как мелодичное «тин-тин», победа — перелив аккорда ---------------- */
const Sfx = {
  ctx: null, out: null, wet: null, last: 0, step: 0,
  SCALE: [523.25, 587.33, 659.25, 783.99, 880.0, 1046.5, 1174.66, 1318.5],   // до-мажорная пентатоника
  init() {
    try {
      if (!this.ctx) {
        const c = this.ctx = new (window.AudioContext || window.webkitAudioContext)();
        // мастер: мягкий компрессор + срез верхов
        const comp = c.createDynamicsCompressor(); comp.threshold.value = -20; comp.ratio.value = 3; comp.attack.value = 0.01; comp.release.value = 0.25;
        const lp = c.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 5200; lp.Q.value = 0.4;
        const master = c.createGain(); master.gain.value = 1.7;
        lp.connect(comp); comp.connect(master); master.connect(c.destination);
        this.out = lp;
        // реверб: синтетический затухающий шум
        const len = Math.floor(c.sampleRate * 1.6), buf = c.createBuffer(2, len, c.sampleRate);
        for (let ch = 0; ch < 2; ch++) { const d = buf.getChannelData(ch); for (let k = 0; k < len; k++) d[k] = (Math.random() * 2 - 1) * Math.pow(1 - k / len, 2.6); }
        const conv = c.createConvolver(); conv.buffer = buf;
        const wet = c.createGain(); wet.gain.value = 0.38;
        conv.connect(wet); wet.connect(lp);
        this.wet = conv;
      }
      if (this.ctx.state === 'suspended') this.ctx.resume();
    } catch (e) { this.ctx = null; }
  },
  /* одна мягкая нота-«колокольчик»: синус + тихая октава, плавная атака, длинный спад, отправка в реверб */
  bell(freq, t, vol, dur, wetAmt) {
    const c = this.ctx;
    const g = c.createGain(), o = c.createOscillator(), o2 = c.createOscillator(), g2 = c.createGain();
    o.type = 'sine'; o2.type = 'sine'; o.frequency.value = freq; o2.frequency.value = freq * 2.003;
    g2.gain.value = 0.22;
    g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(vol, t + 0.012); g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    o.connect(g); o2.connect(g2); g2.connect(g);
    g.connect(this.out);
    if (wetAmt) { const s = c.createGain(); s.gain.value = wetAmt; g.connect(s); s.connect(this.wet); }
    o.start(t); o2.start(t); o.stop(t + dur + 0.05); o2.stop(t + dur + 0.05);
  },
  /* щелчок ячейки: нота пентатоники (идет по кругу), тише и короче при быстром вращении */
  tick(speed, idx) {
    const c = this.ctx; if (!c) return;
    const t = c.currentTime;
    if (t - this.last < 0.045) return;             // на пике скорости не превращаем звук в трещотку
    this.last = t;
    const n = idx != null ? Math.abs(idx) : this.step++;
    const f = this.SCALE[(n * 3) % this.SCALE.length] * (speed > 0.8 ? 1 : 0.5 + 0.5 * Math.min(1, speed + 0.4));
    this.bell(f, t, 0.05 + 0.05 * (1 - speed), 0.16 + 0.22 * (1 - speed), 0.35);
  },
  /* запуск: теплый вздох — фильтрованный шум, который плавно поднимается, + низкая нота и первая «капля» */
  whoosh() {
    const c = this.ctx; if (!c) return;
    const t = c.currentTime, len = Math.floor(c.sampleRate * 1.1), buf = c.createBuffer(1, len, c.sampleRate), ch = buf.getChannelData(0);
    for (let i = 0; i < len; i++) ch[i] = Math.random() * 2 - 1;
    const s = c.createBufferSource(), f = c.createBiquadFilter(), g = c.createGain();
    s.buffer = buf; f.type = 'bandpass'; f.Q.value = 0.7;
    f.frequency.setValueAtTime(220, t); f.frequency.exponentialRampToValueAtTime(1800, t + 0.9);
    g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.11, t + 0.35); g.gain.exponentialRampToValueAtTime(0.0001, t + 1.05);
    s.connect(f); f.connect(g); g.connect(this.out);
    const sw = c.createGain(); sw.gain.value = 0.4; g.connect(sw); sw.connect(this.wet);
    s.start(t);
    // низкий «вдох» и восходящее арпеджио-приглашение
    const lo = c.createOscillator(), lg = c.createGain();
    lo.type = 'sine'; lo.frequency.setValueAtTime(110, t); lo.frequency.exponentialRampToValueAtTime(196, t + 0.7);
    lg.gain.setValueAtTime(0.0001, t); lg.gain.exponentialRampToValueAtTime(0.09, t + 0.3); lg.gain.exponentialRampToValueAtTime(0.0001, t + 0.9);
    lo.connect(lg); lg.connect(this.out); lo.start(t); lo.stop(t + 1);
    [0, 2, 4].forEach((k, i) => this.bell(this.SCALE[k], t + 0.08 + i * 0.09, 0.045, 0.5, 0.5));
    this.step = 0;
  },
  /* победа: мягкий восходящий аккорд-перелив, у крупного приза — выше и дольше */
  win(big) {
    const c = this.ctx; if (!c) return;
    const t = c.currentTime + 0.05;
    const notes = big ? [0, 2, 4, 5, 7] : [2, 4, 5];
    notes.forEach((k, i) => this.bell(this.SCALE[k], t + i * 0.1, big ? 0.075 : 0.065, big ? 1.5 : 1.0, 0.55));
    this.bell(this.SCALE[0] / 2, t, 0.06, big ? 1.6 : 1.1, 0.4);   // теплый бас под аккордом
  },
  /* пусто: две нисходящие мягкие ноты, без «ошибки» */
  lose() {
    const c = this.ctx; if (!c) return;
    const t = c.currentTime + 0.03;
    this.bell(this.SCALE[3], t, 0.05, 0.6, 0.45); this.bell(this.SCALE[1], t + 0.18, 0.045, 0.8, 0.5);
  },
};
