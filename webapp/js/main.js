/* роутер, плавные переходы, кэш экранов, нижнее меню (liquid glass), вход в браузере */
'use strict';

const ROUTES = {
  'Main': MainScreen, 'Checkout': CheckoutScreen, 'Done': DoneScreen, 'Profile': ProfileScreen, 'Referrals': ReferralsScreen, 'Roulette': RouletteScreen, 'Plus': PlusScreen, 'Support': SupportScreen, 'Puzzle': PuzzleScreen, 'Ttt': TttScreen, 'Catch': CatchScreen, 'Wordle': WordleScreen,
  'admin/Home': AdminHome, 'admin/Funnel': AdminFunnel, 'admin/Delivery': AdminDelivery, 'admin/Orders': AdminOrders, 'admin/Order': AdminOrder,
  'admin/Support': AdminSupport, 'admin/Ticket': AdminTicket, 'admin/Competitors': AdminCompetitors,
  'admin/Clients': AdminClients, 'admin/User': AdminUser, 'admin/Marketing': AdminMarketing, 'admin/Settings': AdminSettings,
  'desk/Login': DeskLogin, 'desk/Dashboard': DeskDashboard, 'desk/Orders': DeskOrders, 'desk/Clients': DeskClients, 'desk/Marketing': DeskMarketing, 'desk/Settings': DeskSettings,
  'desk/Competitors': DeskCompetitors, 'desk/Support': DeskSupport, 'desk/Audit': DeskAudit, 'admin/Audit': AdminAudit, 'desk/Plus': DeskPlus, 'admin/Plus': AdminPlus, 'desk/Partners': DeskPartners, 'admin/Partners': AdminPartners,
};
const TABS = new Set(['Main', 'Plus', 'Profile', 'Referrals', 'admin/Home', 'admin/Orders', 'admin/Clients', 'admin/Marketing', 'admin/Settings',
  'desk/Login', 'desk/Dashboard', 'desk/Orders', 'desk/Clients', 'desk/Marketing', 'desk/Settings', 'desk/Competitors', 'desk/Support', 'desk/Audit', 'desk/Partners', 'admin/Support']);
// экраны, которые показываем мгновенно из кэша и обновляем в фоне (данные только для чтения при открытии)
const SNAP = new Set(['Main', 'Profile', 'Referrals', 'Roulette', 'Plus', 'admin/Home', 'admin/Funnel', 'admin/Delivery', 'admin/Orders', 'admin/Order', 'admin/Support', 'admin/Competitors',
  'admin/Clients', 'admin/User', 'admin/Marketing', 'admin/Settings', 'desk/Dashboard', 'desk/Orders', 'desk/Clients', 'desk/Marketing', 'desk/Settings', 'desk/Competitors', 'desk/Support', 'desk/Partners', 'admin/Partners']);
const SNAP_SKIP = new Set(['params', 'state', 'alive', 'timers', 'tpl', 'ready', 'polling']);
const sleep = ms => new Promise(r => setTimeout(r, ms));

/* ---------------- нижнее меню: liquid glass, линза переезжает между вкладками, можно вести пальцем ---------------- */
const ICON = {
  star: '<path d="M12 2.5l2.9 6.1 6.6.8-4.9 4.6 1.3 6.6L12 17.3l-5.9 3.3 1.3-6.6-4.9-4.6 6.6-.8z"/>',
  user: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="10" r="3"/><path d="M6.4 18.3c1.2-2.2 3.2-3.4 5.6-3.4s4.4 1.2 5.6 3.4"/>',
  refs: '<circle cx="18" cy="5.5" r="2.6"/><circle cx="6" cy="12" r="2.6"/><circle cx="18" cy="18.5" r="2.6"/><path d="M8.3 10.8l7.4-4M8.3 13.2l7.4 4"/>',
  shield: '<path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
  bars: '<rect x="4" y="12" width="4" height="8" rx="1.2"/><rect x="10" y="7" width="4" height="13" rx="1.2"/><rect x="16" y="4" width="4" height="16" rx="1.2"/>',
  receipt: '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9 8h6M9 12h6"/>',
  people: '<circle cx="9" cy="8.5" r="3.5"/><path d="M2.5 20c1-3.2 3.5-5 6.5-5s5.5 1.8 6.5 5"/><circle cx="17" cy="9" r="2.6"/><path d="M17 14.5c2.3 0 4 1.4 4.6 4"/>',
  mega: '<path d="M4 10v4h3l7 4V6L7 10z"/><path d="M18 9a4 4 0 0 1 0 6"/>',
  sliders: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  chat: '<path d="M4 5h16v11H9l-5 4z"/><path d="M8 9.5h8M8 12.5h5"/>',
  wheel: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2.2"/><path d="M12 3v6.8M12 14.2V21M3 12h6.8M14.2 12H21M5.6 5.6l4.8 4.8M13.6 13.6l4.8 4.8M18.4 5.6l-4.8 4.8M10.4 13.6l-4.8 4.8"/>',
  gem: '<path d="M6.5 4h11l3.5 5-9 11L3 9z"/><path d="M3 9h18M9 4l-1.5 5L12 20l4.5-11L15 4"/>',
};
const TABSETS = {
  client: [['Main', 'купить', 'star'], ['Plus', 'grace plus', 'gem'], ['Profile', 'профиль', 'user'], ['Referrals', 'рефералы', 'refs'], ['admin/Home', 'админка', 'shield', 'admin']],
  // пятый элемент — право, нужное для вкладки; «поддержка» занимает место «сводки» у ролей без права на сводку
  admin: [['admin/Home', 'сводка', 'bars', null, 'stats'], ['admin/Support', 'поддержка', 'chat', null, 'support', 'nostats'], ['admin/Orders', 'оплаты', 'receipt', null, 'orders_view'], ['admin/Clients', 'клиенты', 'people', null, 'clients_view'],
          ['admin/Marketing', 'маркетинг', 'mega', null, 'marketing'], ['admin/Settings', 'настройки', 'sliders', null, 'settings']],
};

/* линза — пружина на JS (как у Apple): сохраняет скорость при смене цели, растягивается от собственной скорости,
   при нажатии мягко «надувается». один слой, без css-переходов — нет рывков и двоения */
const Spring = {
  el: null, x: 0, v: 0, tx: 0, p: 0, pv: 0, tp: 0, k: 380, z: 0.8, run: false, last: 0, onFrame: null, lo: 0, hi: 0, w: 74, barW: 0,
  attach(el, x) { this.el = el; this.x = this.tx = x; this.v = 0; this.p = this.pv = this.tp = 0; this.draw(); },
  to(tx, k) { this.tx = tx; if (k) this.k = k; this.kick(); },
  jump(x) { this.x = this.tx = x; this.v = 0; this.draw(); },
  press(on) { this.tp = on ? 1 : 0; this.kick(); },
  kick() { if (this.run || !this.el) return; this.run = true; this.last = performance.now(); requestAnimationFrame(t => this.step(t)); },
  step(t) {
    const dt = Math.min(0.032, Math.max(0.001, (t - this.last) / 1000)); this.last = t;
    const k = this.k, c = 2 * Math.sqrt(k) * this.z, kp = 520, cp = 2 * Math.sqrt(kp) * 0.62, n = 4, h = dt / n;
    for (let i = 0; i < n; i++) {
      this.v += (-k * (this.x - this.tx) - c * this.v) * h; this.x += this.v * h;
      this.pv += (-kp * (this.p - this.tp) - cp * this.pv) * h; this.p += this.pv * h;
    }
    const rest = Math.abs(this.x - this.tx) < 0.15 && Math.abs(this.v) < 2 && Math.abs(this.p - this.tp) < 0.003 && Math.abs(this.pv) < 0.02;
    if (rest) { this.x = this.tx; this.v = 0; this.p = this.tp; this.pv = 0; }
    this.draw();
    if (this.onFrame) this.onFrame(this.x);
    if (rest) { this.run = false; return; }
    requestAnimationFrame(tt => this.step(tt));
  },
  draw() {
    if (!this.el) return;
    // линза не выходит за рамку меню: позиция зажата между крайними вкладками, растяжение — не дальше края стекла
    const x = Math.max(this.lo, Math.min(this.hi, this.x));
    const st = Math.min(0.2, Math.abs(this.v) / 4200);   // растяжение от скорости
    let sx = 1 + st + this.p * 0.1;
    const sy = 1 - st * 0.4 + this.p * 0.06;
    if (this.barW) { const room = Math.min(x - 1.5, this.barW - 1.5 - (x + this.w)); sx = Math.min(sx, Math.max(1, 1 + 2 * room / this.w)); }
    this.el.style.transform = 'translate3d(' + x.toFixed(2) + 'px,0,0) scale(' + sx.toFixed(4) + ',' + sy.toFixed(4) + ')';
  },
};

const TabBar = {
  el: null, lens: null, group: null, items: [], idx: -1, w: 74, drag: null, hover: -1,
  init() {
    const el = this.el = document.createElement('nav');
    el.id = 'tabbar'; el.className = 'hide'; el.setAttribute('aria-label', 'разделы');
    document.getElementById('app').appendChild(el);
    el.addEventListener('pointerdown', e => this.down(e));
    el.addEventListener('pointermove', e => this.move(e));
    el.addEventListener('pointerup', e => this.up(e));
    el.addEventListener('pointercancel', () => this.cancel());
    el.addEventListener('lostpointercapture', () => this.cancel());
    el.addEventListener('click', e => e.preventDefault());
    el.addEventListener('dragstart', e => e.preventDefault());
    el.addEventListener('contextmenu', e => e.preventDefault());
    Spring.onFrame = x => { if (this.drag && this.drag.moved) this.mark(this.near(x)); };
  },
  build(group, force) {
    const set = TABSETS[group].filter(t => !(G.pb && t[0] === 'Plus') && (t[3] !== 'admin' || (G.me && G.me.is_admin)) && (group !== 'admin' || ((!t[4] || can(t[4])) && (t[5] !== 'nostats' || !can('stats')))));
    if (!force && this.group === group && this.items.length === set.length) return;
    this.group = group; this.items = set;
    // только иконки: ширина вкладки зависит от их числа и ширины экрана (отступы 16 px по краям, рамка 8 px)
    this.w = Math.max(44, Math.min(64, Math.floor((Math.min(window.innerWidth || 390, 430) - 32 - 8) / Math.max(1, set.length)) - 2)); this.idx = -1; this.hover = -1; this.drag = null;
    this.el.innerHTML = '<span class="lg-lens" style="width:' + this.w + 'px;opacity:0"></span>' + set.map((t, i) =>
      '<div role="tab" aria-label="' + t[1] + '" title="' + t[1] + '" class="lg-tab' + (t[3] ? ' lg-adm' : '') + '" data-i="' + i + '" style="width:' + this.w + 'px">' + (t[3] ? '<span class="lg-dot"></span>' : '') +
      '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + ICON[t[2]] + '</svg></div>').join('');
    this.lens = this.el.querySelector('.lg-lens');
    Object.assign(Spring, { lo: this.xOf(0), hi: this.maxX(), w: this.w, barW: this.maxX() + this.w + 4 });
    Spring.attach(this.lens, this.xOf(0));
  },
  xOf(i) { return 4 + i * (this.w + 2); },
  maxX() { return this.xOf(this.items.length - 1); },
  near(x) { return Math.max(0, Math.min(this.items.length - 1, Math.round((x - 4) / (this.w + 2)))); },
  hit(px) { return Math.max(0, Math.min(this.items.length - 1, Math.floor((px - 4) / (this.w + 2)))); },
  mark(i, force) { if (i === this.hover && !force) return; this.hover = i; this.el.querySelectorAll('.lg-tab').forEach((a, k) => a.classList.toggle('on', k === i)); },
  select(i, animate) {
    if (!this.lens) return;
    const first = this.idx < 0;
    this.idx = i; this.mark(i, true);
    this.lens.style.opacity = i < 0 ? '0' : '1';
    if (i < 0) return;
    if (first || !animate) Spring.jump(this.xOf(i)); else Spring.to(this.xOf(i), 380);
  },
  show(group, name, animate) {
    if (!this.el) return;
    this.build(group);
    const i = this.items.findIndex(t => t[0] === name);
    if (this.drag) return;
    this.select(i, animate && !this.el.classList.contains('hide'));
    this.el.classList.remove('hide');
  },
  refresh() { if (this.group) { const cur = this.idx >= 0 && this.items[this.idx] ? this.items[this.idx][0] : null; this.build(this.group, true); this.select(this.items.findIndex(t => t[0] === cur), false); } },
  hide() { if (this.el) this.el.classList.add('hide'); },
  down(e) {
    if (!this.items.length || e.button > 0) return;
    const r = this.el.getBoundingClientRect();
    this.drag = { x0: e.clientX, left: r.left, moved: false, grab: Spring.x, vx: 0, lx: e.clientX, lt: performance.now() };
    try { this.el.setPointerCapture(e.pointerId); } catch (err) { }
    this.lens.style.opacity = '1';
    Spring.press(true);
  },
  move(e) {
    const d = this.drag; if (!d) return;
    const now = performance.now();
    d.vx = 0.7 * d.vx + 0.3 * ((e.clientX - d.lx) / Math.max(1, now - d.lt) * 1000); d.lx = e.clientX; d.lt = now;
    if (!d.moved && Math.abs(e.clientX - d.x0) < 5) return;
    if (!d.moved) { d.moved = true; d.grab = Spring.x; d.x0 = e.clientX; }
    // линза идет за пальцем (жесткая пружина — плавно, но без отставания), дальше крайних вкладок не уходит
    const x = Math.max(4, Math.min(this.maxX(), d.grab + (e.clientX - d.x0)));
    Spring.to(x, 1400);
    const i = this.near(x);
    if (i !== d.hv) { if (d.hv != null) UI.haptic('select'); d.hv = i; }
  },
  up(e) {
    const d = this.drag; if (!d) return;
    this.drag = null;
    Spring.press(false);
    let i;
    if (d.moved) i = this.near(Spring.x + (Math.abs(d.vx) > 350 ? Math.max(-34, Math.min(34, d.vx * 0.05)) : 0));   // легкая инерция броска
    else i = this.hit(e.clientX - d.left);
    this.goTo(i);
  },
  cancel() { if (!this.drag) return; this.drag = null; Spring.press(false); if (this.idx >= 0) { this.mark(this.idx); Spring.to(this.xOf(this.idx), 380); } },
  goTo(i) {
    const t = this.items[i];
    if (!t) return;
    if (i === this.idx && App.curName === t[0]) { this.mark(i); Spring.to(this.xOf(i), 380); return; }
    UI.haptic('light');
    const dir = this.idx < 0 ? 1 : (i > this.idx ? 1 : -1);
    this.select(i, true);
    App.go(t[0], {}, { tab: dir });
  },
};

/* текст с data-fit никогда не переносится: если не влезает в свою кнопку/строку — ужимаем шрифт (не меньше 62% макета).
   место считается по ближайшему data-fit-box (или родителю): ширина минус поля, соседи по строке и отступы между ними */
function fitText(root) {
  root.querySelectorAll('[data-fit]').forEach(el => {
    // размер из макета лежит в inline-стиле: после перерисовки он снова макетный, после нашей правки — наш (_fitSet)
    if (el._fitSet !== el.style.fontSize) el._fitBase = el.style.fontSize;
    el.style.fontSize = el._fitBase;
    el._fitSet = el.style.fontSize;
    el.style.whiteSpace = 'nowrap';
    // data-fit-hide: второстепенный текст — если сильно ужимать, лучше спрятать совсем
    const hide = el.hasAttribute('data-fit-hide');
    if (hide) el.style.display = '';
    const box = el.closest('[data-fit-box]') || el.parentNode;
    if (!box || !box.clientWidth) return;
    const cs = getComputedStyle(box);
    let room = box.clientWidth - (parseFloat(cs.paddingLeft) || 0) - (parseFloat(cs.paddingRight) || 0);
    if (cs.display.indexOf('flex') >= 0 && cs.flexDirection.indexOf('column') < 0) {
      let n = 0;
      for (const ch of box.children) {
        if (getComputedStyle(ch).position === 'absolute') continue;
        n++;
        if (!ch.contains(el)) room -= ch.offsetWidth;
      }
      room -= (parseFloat(cs.columnGap) || 0) * Math.max(0, n - 1);
    }
    const w = Math.max(el.scrollWidth, el.offsetWidth);
    if (room <= 0 || w <= room) return;
    const base = parseFloat(getComputedStyle(el).fontSize);
    if (hide && room / w < 0.85) { el.style.display = 'none'; return; }
    const min = base * 0.62;
    let fs = Math.max(min, Math.floor(base * room / w * 10) / 10);
    el.style.fontSize = fs + 'px';
    // ширина текста меняется не строго пропорционально размеру — дожимаем по полпикселя, пока не влезет
    for (let i = 0; i < 8 && fs > min && Math.max(el.scrollWidth, el.offsetWidth) > room; i++) { fs = Math.max(min, fs - 0.5); el.style.fontSize = fs + 'px'; }
    el._fitSet = el.style.fontSize;
  });
}
// ширина текста меняется после загрузки шрифта и при повороте/изменении окна — подгоняем заново
window.addEventListener('resize', () => { if (App.el) fitText(App.el); });
if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { if (App.el) fitText(App.el); });

/* ---------------- приложение ---------------- */
const DESK_PATH = { 'desk/Dashboard': 'dashboard', 'desk/Orders': 'payments', 'desk/Clients': 'clients', 'desk/Marketing': 'marketing', 'desk/Settings': 'settings', 'desk/Support': 'support', 'desk/Competitors': 'competitors', 'desk/Audit': 'audit', 'desk/Partners': 'partners', 'desk/Login': 'login' };
const DESK_TITLE = { 'desk/Dashboard': 'Сводка', 'desk/Orders': 'Оплаты', 'desk/Clients': 'Клиенты', 'desk/Marketing': 'Маркетинг', 'desk/Settings': 'Настройки', 'desk/Support': 'Поддержка', 'desk/Competitors': 'Конкуренты', 'desk/Audit': 'Журнал', 'desk/Partners': 'Партнёры', 'desk/Login': 'Вход' };
const DESK_BY_PATH = Object.fromEntries(Object.entries(DESK_PATH).map(([k, v]) => [v, k]));
// админка на сайте открывается по адресу /admin/… (grace.eande.dev/admin), на старом домене — от корня
const DESK_BASE = /^\/admin(\/|$)/.test(location.pathname) ? '/admin' : '';
const deskPage = () => location.pathname.slice(DESK_BASE.length).replace(/^\/|\/$/g, '');
DESK_BY_PATH.orders = 'desk/Orders';   // старый адрес /orders открывает «оплаты»
DESK_BY_PATH.plus = 'desk/Clients';   // grace plus теперь фильтр в клиентах: старый адрес /plus открывает его
const DESK_PARAMS = { plus: { f: 'plus' } };
const App = {
  stack: [], cur: null, curName: null, el: null, pending: false, seq: 0, snaps: {}, firstPaint: true,
  /* боковое меню десктопа: пункты, на которые у роли нет права, прячем (сервер всё равно не даст данные) */
  applyPerms() {
    if (!G.desk || !G.me || !this.el) return;
    const NEED = { Dashboard: 'stats', Orders: 'orders_view', Clients: 'clients_view', Marketing: 'marketing', Settings: 'settings', Competitors: 'stats', Support: 'support', Audit: 'audit', Partners: 'stats' };
    this.el.querySelectorAll('nav[aria-label^="Разделы админки"] a[href]').forEach(a => {
      const k = (a.getAttribute('href') || '').replace('.dc.html', '');
      if (NEED[k] && !can(NEED[k])) a.style.display = 'none';
    });
    const side = this.el.querySelector('aside');
    if (side && !can('stats')) [...side.children].filter(e => e.tagName === 'DIV').slice(1).forEach(e => { e.style.display = 'none'; });   // карточки кошелька и звёзд — только с правом на сводку
  },
  schedule() { if (this.pending) return; this.pending = true; requestAnimationFrame(() => { this.pending = false; this.render(); }); },
  render() {
    const scr = this.cur;
    if (!scr || !scr.ready || !this.el) return;
    let vals;
    try { vals = scr.renderVals(); } catch (e) { console.error(e); return; }
    const ctx = { n: 0, h: {} };
    const wrap = document.createElement('div');
    renderInto(scr.tpl.root, vals, wrap, ctx);
    Handlers.map = ctx.h;
    // новые элементы (раскрылся блок, пришли данные, сменился фильтр) появляются плавно, а не рывком
    const fade = !this.firstPaint;
    this.firstPaint = false;
    const added = new WeakSet();
    morphdom(this.el, wrap, {
      childrenOnly: true,
      onNodeAdded(node) {
        if (node.nodeType !== 1) return node;
        if (fade && !added.has(node.parentNode) && node.animate) node.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 260, easing: 'ease-out' });
        added.add(node);
        return node;
      },
      onBeforeElUpdated(from, to) {
        if (from.tagName === 'TEXTAREA' && (from === document.activeElement || from.hasAttribute('data-keep'))) to.textContent = from.value;
        if (from.tagName === 'DETAILS' && from.open) to.setAttribute('open', '');
        if (from.tagName === 'VIDEO') return false;
        if (from.tagName === 'CANVAS') return false;   // канвас игры: иначе стираются width/height и картинка растягивается   // видео не трогаем — не перезапускается и не мигает
        return !from.isEqualNode(to);
      },
    });
    if (scr.afterRender) scr.afterRender();
    this.applyPerms();
    fitText(this.el);
    // фирменная анимация в баннере: muted-видео запускаем явно (некоторые webview не стартуют autoplay сами)
    this.el.querySelectorAll('video[autoplay]').forEach(v => {
      if (!v.canPlayType('video/mp4; codecs="avc1.42E01E"') || v.error) {   // нет кодека — показываем картинку-баннер
        v.classList.add('ready');
        if (!v.poster) { v.poster = '/assets/banner.png'; v.style.background = '#120E0A url(/assets/banner.png) center / cover no-repeat'; }
        return;
      }
      if (!v._rdy) { v._rdy = 1; const on = () => v.classList.add('ready'); v.addEventListener('playing', on, { once: true }); v.addEventListener('loadeddata', () => setTimeout(on, 250), { once: true }); if (!v.paused && v.readyState >= 2) on(); }
      if (v.paused) { v.muted = true; const p = v.play(); if (p && p.catch) p.catch(() => { }); }
    });
  },
  resolve(href, base) {
    if (!href || href === '#') return null;
    const m = href.match(/^([\w./]+)\.dc\.html(?:\?(.*))?$/);
    if (!m) return null;
    const from = base || this.curName;
    const curDir = from && from.indexOf('/') > 0 ? from.split('/')[0] : '';
    const out = [];
    (curDir ? curDir + '/' + m[1] : m[1]).split('/').forEach(p => { if (p === '..') out.pop(); else if (p && p !== '.') out.push(p); });
    let name = out.join('/');
    if (!IN_TG && name.indexOf('admin/') === 0 && G.desk) name = { 'admin/Home': 'desk/Dashboard', 'admin/Orders': 'desk/Orders', 'admin/Clients': 'desk/Clients', 'admin/Marketing': 'desk/Marketing', 'admin/Settings': 'desk/Settings' }[name] || name;
    const params = {};
    if (m[2]) new URLSearchParams(m[2]).forEach((v, k) => { params[k] = v; });
    return { name, params };
  },
  syncTabs(name, tpl, animate) {
    if (!tpl.nav || name.indexOf('desk/') === 0) return TabBar.hide();
    let cur = tpl.nav.cur ? this.resolve(tpl.nav.cur, name) : null;
    if ((TABSETS[tpl.nav.group] || []).some(t => t[0] === name)) cur = { name };   // сам экран — вкладка (рулетка, plus): подсвечиваем его, а не то, что нарисовано в макете
    TabBar.show(tpl.nav.group, cur ? cur.name : null, animate);
  },
  saveSnap(key, scr) {
    const o = {};
    Object.keys(scr).forEach(k => { if (!SNAP_SKIP.has(k) && k.charAt(0) !== '_' && typeof scr[k] !== 'function') o[k] = scr[k]; });
    try { this.snaps[key] = structuredClone(o); } catch (e) { }
  },
  /* роль без права на сводку (поддержка, часть ролей) попадает на первый доступный экран, а не на 403 */
  landing(name) {
    if (!G.me || !G.me.is_admin) return name;
    if (name === 'admin/Home' && !can('stats')) return [['orders_view', 'admin/Orders'], ['clients_view', 'admin/Clients'], ['support', 'admin/Support'], ['marketing', 'admin/Marketing']].find(x => can(x[0]))?.[1] || name;
    if (name === 'desk/Dashboard' && !can('stats')) return [['orders_view', 'desk/Orders'], ['clients_view', 'desk/Clients'], ['support', 'desk/Support'], ['marketing', 'desk/Marketing'], ['audit', 'desk/Audit']].find(x => can(x[0]))?.[1] || name;
    return name;
  },
  /* десктоп: у каждой страницы свой адрес (/orders, /clients …), работают кнопки «назад/вперёд» и обновление страницы */
  syncUrl(name, opts) {
    if (!G.desk || IN_TG || opts.nohistory) return;
    const p = DESK_PATH[name]; if (!p) return;
    const url = DESK_BASE + '/' + p;
    document.title = (DESK_TITLE[name] ? DESK_TITLE[name] + ' · ' : '') + 'Grace Stars';
    if (location.pathname === url) return;
    try { history[opts.replace || !history.state ? 'replaceState' : 'pushState']({ n: name }, '', url); } catch (e) { }
  },
  async go(name, params, opts) {
    opts = opts || {}; params = params || {};
    name = this.landing(name);
    if (!ROUTES[name]) return;
    const my = ++this.seq;
    this.syncUrl(name, opts);
    const back = !!opts.back;
    if (back) { /* уже снят со стека */ }
    else if (TABS.has(name) && !opts.push) this.stack = [{ name, params }];
    else if (opts.replace && this.stack.length) this.stack[this.stack.length - 1] = { name, params };
    else this.stack.push({ name, params });
    if (this.cur) this.cur.unmount();
    const scr = new ROUTES[name](params);
    this.cur = scr; this.curName = name;
    const desk = name.indexOf('desk/') === 0;
    const app = document.getElementById('app');
    app.classList.toggle('desk', desk);
    if (desk) TabBar.hide();
    // старый экран уходит плавно, новый въезжает поверх
    app.querySelectorAll('.scr-out').forEach(x => x.remove());
    const old = this.el && this.el.parentNode === app ? this.el : null;
    const dirIn = back ? 'scr-back' : opts.tab ? (opts.tab > 0 ? 'scr-tab-r' : 'scr-tab-l') : 'scr-in';
    if (old) {
      old.className = old.className.replace(/\bscr-(in|back|tab-r|tab-l)\b/g, '') + ' scr-out ' + (back ? 'out-back' : opts.tab ? (opts.tab > 0 ? 'out-l' : 'out-r') : 'out-fwd');
      setTimeout(() => old.remove(), 460);
    }
    const holder = document.createElement('div');
    holder.className = 'scr ' + dirIn;
    app.appendChild(holder);
    this.el = holder; this.firstPaint = true;
    this.syncBack();
    const key = name + '|' + JSON.stringify(params);
    const snap = SNAP.has(name) ? this.snaps[key] : null;
    const spin = setTimeout(() => { if (my === this.seq && !scr.ready) holder.innerHTML = '<div class="g-loading"><div class="g-spin"></div></div>'; }, 180);
    try {
      scr.tpl = await Tpl.load(name);
      if (my !== this.seq) return;
      holder.setAttribute('data-t', scr.tpl.id);
      this.syncTabs(name, scr.tpl, true);
      if (snap) Object.assign(scr, structuredClone(snap));
      else await scr.load();
    } catch (e) {
      clearTimeout(spin);
      if (my !== this.seq) return;
      holder.innerHTML = '<div style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:24px;text-align:center;color:#9A949E;font-size:15px"><span>' + F.esc(lc(e.message || 'ошибка загрузки')) + '</span><button type="button" style="height:44px;padding:0 20px;border-radius:22px;border:0;background:rgba(255,140,39,0.16);color:#FFC46B;font-family:inherit;font-size:15px;font-weight:700">повторить</button></div>';
      const rb = holder.querySelector('button'); if (rb) rb.addEventListener('click', () => App.reload());
      return;
    }
    clearTimeout(spin);
    if (my !== this.seq) return;
    holder.innerHTML = '';
    scr.ready = true;
    this.render();
    if (scr.mounted) scr.mounted();
    if (desk) window.scrollTo(0, 0);
    if (snap) scr.load().then(() => { if (scr.alive) { this.saveSnap(key, scr); this.schedule(); } }).catch(() => { });
    else if (SNAP.has(name)) this.saveSnap(key, scr);
  },
  /* заранее грузим шаблоны и данные вкладок — переключение без ожидания */
  async prefetch(names) {
    this.prefetching = true;
    try { await this._prefetch(names); } finally { this.prefetching = false; }
  },
  async _prefetch(names) {
    for (const n of names) {
      if (!ROUTES[n]) continue;
      try {
        await Tpl.load(n);
        const key = n + '|{}';
        if (!SNAP.has(n) || this.snaps[key] || this.curName === n) continue;
        const s = new ROUTES[n]({});
        await s.load();
        s.unmount();
        if (!this.snaps[key]) this.saveSnap(key, s);
      } catch (e) { }
      await sleep(60);
    }
  },
  prefetchAll() {
    if (G.desk) {
      if (can('support')) startTicketAlerts();
      const DN = { 'desk/Dashboard': 'stats', 'desk/Orders': 'orders_view', 'desk/Clients': 'clients_view', 'desk/Marketing': 'marketing', 'desk/Settings': 'settings', 'desk/Competitors': 'stats', 'desk/Support': 'support', 'desk/Audit': 'audit', 'desk/Partners': 'stats' };
      return this.prefetch(Object.keys(DN).filter(k => can(DN[k])));
    }
    const adm = G.me && G.me.is_admin;
    Tpl.preload(['Checkout', 'Done'].concat(adm ? ['admin/Funnel', 'admin/Delivery', 'admin/Order', 'admin/User', 'admin/Support', 'admin/Ticket', 'admin/Competitors'] : []));
    const NEED = { 'admin/Home': 'stats', 'admin/Orders': 'orders_view', 'admin/Clients': 'clients_view', 'admin/Marketing': 'marketing', 'admin/Settings': 'settings' };   // только то, на что у роли есть право
    this.prefetch(['Main', 'Roulette', 'Plus', 'Profile', 'Referrals'].concat(adm ? Object.keys(NEED).filter(k => can(NEED[k])) : []));
  },
  reload() { const top = this.stack[this.stack.length - 1]; if (top) { this.stack.pop(); this.go(top.name, top.params, { push: true }); } },
  back() {
    if (document.querySelector('.g-sheet-bg')) { document.querySelector('.g-sheet-bg [data-x]').click(); return; }
    if (this.stack.length < 2) return;
    this.stack.pop();
    const prev = this.stack[this.stack.length - 1];
    this.go(prev.name, prev.params, { back: true });
  },
  syncBack() {
    if (!IN_TG || !TG.BackButton) return;
    if (this.stack.length > 1) TG.BackButton.show(); else TG.BackButton.hide();
  },
  logout(silent) {
    try { localStorage.removeItem('grace_session'); } catch (e) { }
    G.session = null; this.snaps = {};
    if (!silent) api('/logout', { method: 'POST' }).catch(() => { });
    this.go('desk/Login');
  },
  /* клавиатура: приложение занимает ровно видимую область (над клавиатурой), меню прячется,
     поле ввода прокручивается в середину экрана — строка ввода всегда видна */
  keyboard() {
    const root = document.documentElement, app = document.getElementById('app');
    let focused = null, t = 0;
    const fit = () => {
      if (!IN_TG || app.classList.contains('desk')) { app.style.top = ''; app.style.height = ''; return; }
      const vv = window.visualViewport;
      const h = vv ? vv.height : window.innerHeight;
      app.style.height = Math.round(h) + 'px';
      app.style.top = Math.round(vv ? vv.offsetTop : 0) + 'px';
      if (focused) reveal();
    };
    const reveal = () => {
      clearTimeout(t);
      t = setTimeout(() => {
        if (!focused || !document.contains(focused)) return;
        const box = focused.closest('[style*="overflow-y: auto"]');
        if (!box) return;
        if (box.scrollLeft) box.scrollLeft = 0;
        const rootEl = box.closest('.scr > div'); if (rootEl && (rootEl.scrollLeft || rootEl.scrollTop)) { rootEl.scrollLeft = 0; rootEl.scrollTop = 0; }
        const r = focused.getBoundingClientRect(), b = box.getBoundingClientRect();
        const want = b.top + Math.min(b.height * 0.38, 220);   // поле — в верхней половине видимой области
        box.scrollTo({ top: box.scrollTop + (r.top - want), behavior: 'smooth' });
      }, 60);
    };
    const isField = el => el && (el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' && !/^(checkbox|radio|range|button|submit)$/.test(el.type)));
    document.addEventListener('focusin', e => {
      if (!isField(e.target) || !app.contains(e.target) || app.classList.contains('desk')) return;
      focused = e.target; root.classList.add('kb');
      reveal(); setTimeout(reveal, 320); setTimeout(reveal, 650);
    });
    document.addEventListener('focusout', () => {
      setTimeout(() => { if (!isField(document.activeElement)) { focused = null; root.classList.remove('kb'); } }, 80);
    });
    if (window.visualViewport) { visualViewport.addEventListener('resize', fit); visualViewport.addEventListener('scroll', fit); }
    window.addEventListener('resize', fit);
    if (TG && TG.onEvent) try { TG.onEvent('viewportChanged', fit); } catch (e) { }
    fit();
  },
  async start() {
    TabBar.init();
    document.addEventListener('click', e => {
      const a = e.target.closest && e.target.closest('a[href]');
      if (!a || a.hasAttribute('data-on-click') || a.closest('#tabbar')) return;
      const href = a.getAttribute('href');
      const r = this.resolve(href);
      if (r) {
        e.preventDefault(); UI.haptic('light');
        // ссылка на вкладку из экрана — с направлением, как в меню
        const set = TabBar.items.map(t => t[0]), i = set.indexOf(r.name);
        this.go(r.name, r.params, i >= 0 && TabBar.idx >= 0 && !Object.keys(r.params).length ? { tab: i >= TabBar.idx ? 1 : -1 } : {});
        return;
      }
      if (/^https?:\/\//.test(href)) { e.preventDefault(); UI.open(href); }
      else if (href === '#') e.preventDefault();
    });
    this.keyboard();
    if (IN_TG) {
      document.documentElement.classList.add('tg');
      try {
        TG.ready(); TG.expand();
        TG.setHeaderColor('#08070A'); TG.setBackgroundColor('#08070A');
        if (TG.setBottomBarColor) TG.setBottomBarColor('#08070A');
        if (TG.disableVerticalSwipes) TG.disableVerticalSwipes();
        TG.BackButton.onClick(() => this.back());
      } catch (e) { }
      // профиль и первый экран грузим параллельно
      await applyThemeCss();
      const meP = api('/me').then(m => {
        G.me = m;
        if (m && m.brand) { G.brand = m.brand.name; try { document.title = m.brand.name; } catch (e) { } }
        if (m && m.theme && m.theme !== G.theme) setTheme(m.theme);   // тема поменялась на другом устройстве или кончился grace plus
      }).catch(() => { G.me = null; });
      // кнопки бота открывают мини-апп сразу на нужной странице: ?page=roulette|profile|referrals (или start_param)
      const sp = (TG.initDataUnsafe && TG.initDataUnsafe.start_param) || '';
      let pg = new URLSearchParams(location.search).get('page') || sp;
      if (G.pb && pg === 'plus') pg = '';
      const first = { roulette: 'Roulette', plus: 'Plus', profile: 'Profile', referrals: 'Referrals', support: 'Support', puzzle: 'Puzzle', ttt: 'Ttt', catch: 'Catch', wordle: 'Wordle' }[pg] || 'Main';
      if (G.pb) await meP;   // партнерский бот: название бренда нужно до разбора шаблонов (статичный текст приводится при загрузке)
      const firstP = this.go(first, {});
      if (first === 'Roulette' || first === 'Puzzle' || first === 'Ttt' || first === 'Catch' || first === 'Wordle') { this.stack = [{ name: 'Main', params: {} }, { name: first, params: {} }]; this.syncBack(); }   // рулетка — не вкладка: сверху кнопка «назад» на главную
      await meP;
      TabBar.refresh(); this.schedule();
      await firstP;
      setTimeout(() => this.prefetchAll(), 300);
      offerSite(pg);
      return;
    }
    // браузер: десктопная админка со входом через бота
    G.desk = true;
    try { G.session = localStorage.getItem('grace_session'); } catch (e) { }
    if (G.session) {
      try { G.me = await api('/me'); } catch (e) { G.me = null; }
      if (G.me && G.me.is_admin) {
        const want = DESK_BY_PATH[deskPage()];   // открыли /orders — попадаем сразу туда
        await this.go(want && want !== 'desk/Login' ? want : 'desk/Dashboard', Object.assign({}, DESK_PARAMS[deskPage()]), { replace: true });
        setTimeout(() => this.prefetchAll(), 300); return;
      }
    }
    this.go('desk/Login', {}, { replace: true });
  },
};

/* зашли в мини-апп с компьютера — предлагаем продолжить на сайте (там удобнее на большом экране).
   окно своё (UI.sheet), а не TG.showPopup: telegram для macOS/iOS открывает ссылку только после нажатия внутри
   мини-аппа, нажатие на кнопку попапа telegram таким не считается. после «нет» (или закрытия окна) не спрашиваем 10 минут —
   время отказа в CloudStorage telegram (общее для устройств клиента) и в localStorage (запасной) */
const DESKTOP_PF = ['tdesktop', 'macos', 'unigram', 'weba', 'webk', 'web'];
const SITE_OFFER_KEY = 'grace_site_offer_no_at', SITE_OFFER_PAUSE = 10 * 60 * 1000;
const SITE_PAGE = { roulette: 'roulette', plus: 'plus', referrals: 'refs', profile: 'profile' };   // адреса разделов сайта (без #)
function siteOfferDeclinedAt() {
  let local = 0;
  try { local = Number(localStorage.getItem(SITE_OFFER_KEY)) || 0; } catch (e) { }
  return new Promise(res => {
    const cs = TG && TG.CloudStorage;
    if (!cs || !TG.isVersionAtLeast || !TG.isVersionAtLeast('6.9')) { res(local); return; }
    let done = false;
    const fin = v => { if (done) return; done = true; res(Math.max(local, Number(v) || 0)); };
    setTimeout(() => fin(0), 1500);   // облако не ответило — не ждём
    try { cs.getItem(SITE_OFFER_KEY, (err, v) => fin(err ? 0 : v)); } catch (e) { fin(0); }
  });
}
function siteOfferDecline() {
  const now = String(Date.now());
  try { localStorage.setItem(SITE_OFFER_KEY, now); } catch (e) { }
  try { if (TG && TG.CloudStorage && TG.isVersionAtLeast && TG.isVersionAtLeast('6.9')) TG.CloudStorage.setItem(SITE_OFFER_KEY, now); } catch (e) { }
}
async function offerSite(page) {
  if (G.pb) return;
  if (page === 'catch' || page === 'wordle') return;   // партнерский бот: сайт grace не предлагаем
  const site = G.me && G.me.site_url;
  if (!IN_TG || !site || !TG || DESKTOP_PF.indexOf(TG.platform) < 0) return;
  if (page === 'puzzle' || page === 'ttt') return;   // событие идет здесь и сейчас — не уводим на сайт (там игр нет)
  if (Date.now() - await siteOfferDeclinedAt() < SITE_OFFER_PAUSE) return;
  const url = site + '/' + (SITE_PAGE[page] || '');
  const btn = 'height:54px;border-radius:27px;border:0;font-family:inherit;font-size:17px;font-weight:700;cursor:pointer';
  const res = await UI.sheet({
    title: 'продолжить на сайте?', text: 'на компьютере так удобнее',
    html: `<div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
      <button type="button" data-no style="${btn};background:#221F26;color:#E7E2E9">нет</button>
      <button type="button" data-yes style="${btn};background:linear-gradient(135deg, #FF8C27, #FCB825);color:#1A0E00;box-shadow:0 12px 30px rgba(255,140,39,0.4)">да</button>
    </div>`,
    onMount(bg, close) {
      // ссылку открываем прямо в обработчике нажатия — иначе telegram может её не открыть
      bg.querySelector('[data-yes]').addEventListener('click', () => { UI.haptic('light'); UI.open(url); close('yes'); });
      bg.querySelector('[data-no]').addEventListener('click', () => { UI.haptic('light'); close('no'); });
    },
  });
  if (res !== 'yes') siteOfferDecline();   // «нет», крестик или нажатие мимо окна
}

window.App = App;
// кнопки браузера «назад/вперёд» на десктопе
window.addEventListener('popstate', () => {
  if (!G.desk || IN_TG) return;
  const name = DESK_BY_PATH[deskPage()];
  if (name && name !== 'desk/Login' && G.me && G.me.is_admin) App.go(name, Object.assign({}, DESK_PARAMS[deskPage()]), { nohistory: true });
});
App.start();
