/* роутер, плавные переходы, кэш экранов, нижнее меню (liquid glass), вход в браузере */
'use strict';

const ROUTES = {
  'Main': MainScreen, 'Checkout': CheckoutScreen, 'Done': DoneScreen, 'Profile': ProfileScreen, 'Referrals': ReferralsScreen, 'Roulette': RouletteScreen,
  'admin/Home': AdminHome, 'admin/Funnel': AdminFunnel, 'admin/Delivery': AdminDelivery, 'admin/Orders': AdminOrders, 'admin/Order': AdminOrder,
  'admin/Clients': AdminClients, 'admin/User': AdminUser, 'admin/Marketing': AdminMarketing, 'admin/Settings': AdminSettings,
  'desk/Login': DeskLogin, 'desk/Dashboard': DeskDashboard, 'desk/Orders': DeskOrders, 'desk/Clients': DeskClients, 'desk/Marketing': DeskMarketing, 'desk/Settings': DeskSettings,
};
const TABS = new Set(['Main', 'Profile', 'Referrals', 'admin/Home', 'admin/Orders', 'admin/Clients', 'admin/Marketing', 'admin/Settings',
  'desk/Login', 'desk/Dashboard', 'desk/Orders', 'desk/Clients', 'desk/Marketing', 'desk/Settings']);
// экраны, которые показываем мгновенно из кэша и обновляем в фоне (данные только для чтения при открытии)
const SNAP = new Set(['Main', 'Profile', 'Referrals', 'Roulette', 'admin/Home', 'admin/Funnel', 'admin/Delivery', 'admin/Orders', 'admin/Order',
  'admin/Clients', 'admin/User', 'admin/Marketing', 'admin/Settings', 'desk/Dashboard', 'desk/Orders', 'desk/Clients', 'desk/Marketing', 'desk/Settings']);
const SNAP_SKIP = new Set(['params', 'state', 'alive', 'timers', 'tpl', 'ready']);
const sleep = ms => new Promise(r => setTimeout(r, ms));

/* ---------------- нижнее меню: liquid glass, линза переезжает между вкладками, можно вести пальцем ---------------- */
const ICON = {
  star: '<path d="M12 2.5l2.9 6.1 6.6.8-4.9 4.6 1.3 6.6L12 17.3l-5.9 3.3 1.3-6.6-4.9-4.6 6.6-.8z"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4.5 20.5c1.4-3.6 4.3-5.5 7.5-5.5s6.1 1.9 7.5 5.5"/>',
  refs: '<circle cx="9" cy="8.5" r="3.5"/><path d="M2.5 20c1-3.2 3.5-5 6.5-5s5.5 1.8 6.5 5"/><path d="M19 8v6M16 11h6"/>',
  shield: '<path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
  bars: '<rect x="4" y="12" width="4" height="8" rx="1.2"/><rect x="10" y="7" width="4" height="13" rx="1.2"/><rect x="16" y="4" width="4" height="16" rx="1.2"/>',
  receipt: '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9 8h6M9 12h6"/>',
  people: '<circle cx="9" cy="8.5" r="3.5"/><path d="M2.5 20c1-3.2 3.5-5 6.5-5s5.5 1.8 6.5 5"/><circle cx="17" cy="9" r="2.6"/><path d="M17 14.5c2.3 0 4 1.4 4.6 4"/>',
  mega: '<path d="M4 10v4h3l7 4V6L7 10z"/><path d="M18 9a4 4 0 0 1 0 6"/>',
  sliders: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
};
const TABSETS = {
  client: [['Main', 'купить', 'star'], ['Profile', 'профиль', 'user'], ['Referrals', 'рефералы', 'refs'], ['admin/Home', 'админка', 'shield', 'admin']],
  admin: [['admin/Home', 'сводка', 'bars'], ['admin/Orders', 'заказы', 'receipt'], ['admin/Clients', 'клиенты', 'people'], ['admin/Marketing', 'маркетинг', 'mega'], ['admin/Settings', 'настройки', 'sliders']],
};

const TabBar = {
  el: null, lens: null, group: null, items: [], idx: -1, w: 74, drag: null, t: 0,
  init() {
    const el = this.el = document.createElement('nav');
    el.id = 'tabbar'; el.className = 'hide'; el.setAttribute('aria-label', 'разделы');
    document.getElementById('app').appendChild(el);
    el.addEventListener('pointerdown', e => this.down(e));
    el.addEventListener('pointermove', e => this.move(e));
    el.addEventListener('pointerup', e => this.up(e));
    el.addEventListener('pointercancel', () => this.cancel());
    el.addEventListener('click', e => e.preventDefault());
    el.addEventListener('dragstart', e => e.preventDefault());
    el.addEventListener('contextmenu', e => e.preventDefault());
  },
  build(group, force) {
    const set = TABSETS[group].filter(t => t[3] !== 'admin' || (G.me && G.me.is_admin));
    if (!force && this.group === group && this.items.length === set.length) return;
    clearTimeout(this.t);
    this.group = group; this.items = set; this.w = group === 'admin' ? 68 : 74; this.idx = -1;
    this.el.innerHTML = '<span class="lg-lens" style="width:' + this.w + 'px"><i></i></span>' + set.map((t, i) =>
      '<div role="tab" class="lg-tab' + (t[3] ? ' lg-adm' : '') + '" data-i="' + i + '" style="width:' + this.w + 'px">' + (t[3] ? '<span class="lg-dot"></span>' : '') +
      '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + ICON[t[2]] + '</svg><span>' + t[1] + '</span></div>').join('');
    this.lens = this.el.querySelector('.lg-lens');
  },
  xOf(i) { return 4 + i * (this.w + 2); },
  hit(x) { return Math.max(0, Math.min(this.items.length - 1, Math.floor((x - 4) / (this.w + 2)))); },
  place(x, sx, sy) { this.lens.style.transform = 'translateX(' + x + 'px)' + (sx ? ' scale(' + sx + ',' + sy + ')' : ''); },
  mark(i) { this.el.querySelectorAll('.lg-tab').forEach((a, k) => a.classList.toggle('on', k === i)); },
  select(i, animate) {
    if (!this.lens) return;
    const prev = this.idx;
    clearTimeout(this.t);
    this.idx = i; this.mark(i);
    this.lens.style.opacity = i < 0 ? '0' : '1';
    if (i < 0) return;
    if (prev < 0 || !animate || prev === i) {
      this.lens.classList.add('nt'); this.place(this.xOf(i)); void this.lens.offsetWidth; this.lens.classList.remove('nt');
      return;
    }
    // «жидкая» линза: на ходу вытягивается, потом пружинит на место
    const dist = Math.abs(i - prev);
    this.place(this.xOf(i), 1 + Math.min(0.5, 0.24 * dist), 0.88);
    const lens = this.lens;
    this.t = setTimeout(() => { if (this.lens === lens && this.idx === i && !this.drag) this.place(this.xOf(i)); }, 190);
  },
  show(group, name, animate) {
    if (!this.el) return;
    this.build(group);
    const i = this.items.findIndex(t => t[0] === name);
    this.select(i, animate && !this.el.classList.contains('hide'));
    this.el.classList.remove('hide');
  },
  refresh() { if (this.group) { const cur = this.idx >= 0 && this.items[this.idx] ? this.items[this.idx][0] : null; this.build(this.group, true); this.select(this.items.findIndex(t => t[0] === cur), false); } },
  hide() { if (this.el) this.el.classList.add('hide'); },
  down(e) {
    if (!this.items.length) return;
    const r = this.el.getBoundingClientRect();
    this.drag = { x0: e.clientX, left: r.left, moved: false, hover: this.hit(e.clientX - r.left) };
    try { this.el.setPointerCapture(e.pointerId); } catch (err) { }
    this.lens.classList.add('press');
  },
  move(e) {
    const d = this.drag; if (!d) return;
    if (!d.moved && Math.abs(e.clientX - d.x0) < 6) return;
    if (!d.moved) clearTimeout(this.t);
    d.moved = true;
    this.lens.classList.add('drag'); this.lens.style.opacity = '1';
    const x = Math.max(4, Math.min(this.xOf(this.items.length - 1), e.clientX - d.left - this.w / 2));
    const v = Math.min(0.18, Math.abs(e.movementX || 0) / 60);
    this.place(x, 1 + v, 1 - v / 2);
    const i = this.hit(e.clientX - d.left);
    if (i !== d.hover) { d.hover = i; this.mark(i); UI.haptic('select'); }
  },
  up(e) {
    const d = this.drag; if (!d) return;
    this.drag = null;
    this.lens.classList.remove('press', 'drag');
    const i = d.moved ? d.hover : this.hit(e.clientX - d.left);
    this.goTo(i);
  },
  cancel() { if (!this.drag) return; clearTimeout(this.t); this.drag = null; this.lens.classList.remove('press', 'drag'); this.select(this.idx, false); },
  goTo(i) {
    const t = this.items[i];
    if (!t) return;
    if (i === this.idx && App.curName === t[0]) { this.mark(i); this.place(this.xOf(i)); return; }
    UI.haptic('light');
    const dir = this.idx < 0 ? 1 : (i > this.idx ? 1 : -1);
    this.select(i, true);
    App.go(t[0], {}, { tab: dir });
  },
};

/* ---------------- приложение ---------------- */
const App = {
  stack: [], cur: null, curName: null, el: null, pending: false, seq: 0, snaps: {}, firstPaint: true,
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
        if (from === document.activeElement && from.tagName === 'TEXTAREA') to.textContent = from.value;
        if (from.tagName === 'DETAILS' && from.open) to.setAttribute('open', '');
        return !from.isEqualNode(to);
      },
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
    const cur = tpl.nav.cur ? this.resolve(tpl.nav.cur, name) : null;
    TabBar.show(tpl.nav.group, cur ? cur.name : null, animate);
  },
  saveSnap(key, scr) {
    const o = {};
    Object.keys(scr).forEach(k => { if (!SNAP_SKIP.has(k) && k.charAt(0) !== '_' && typeof scr[k] !== 'function') o[k] = scr[k]; });
    try { this.snaps[key] = structuredClone(o); } catch (e) { }
  },
  async go(name, params, opts) {
    opts = opts || {}; params = params || {};
    if (!ROUTES[name]) return;
    const my = ++this.seq;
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
      holder.innerHTML = '<div style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:24px;text-align:center;color:#9A949E;font-size:15px"><span>' + F.esc(lc(e.message || 'ошибка загрузки')) + '</span><button type="button" style="height:44px;padding:0 20px;border-radius:22px;border:0;background:rgba(255,140,39,0.16);color:#FFC46B;font-family:inherit;font-size:15px;font-weight:700" onclick="App.reload()">повторить</button></div>';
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
    if (G.desk) return this.prefetch(['desk/Dashboard', 'desk/Orders', 'desk/Clients', 'desk/Marketing', 'desk/Settings']);
    const adm = G.me && G.me.is_admin;
    Tpl.preload(['Checkout', 'Done'].concat(adm ? ['admin/Funnel', 'admin/Delivery', 'admin/Order', 'admin/User'] : []));
    this.prefetch(['Main', 'Profile', 'Roulette', 'Referrals'].concat(adm ? ['admin/Home', 'admin/Orders', 'admin/Clients', 'admin/Marketing', 'admin/Settings'] : []));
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
      const meP = api('/me').then(m => { G.me = m; }).catch(() => { G.me = null; });
      const sp = (TG.initDataUnsafe && TG.initDataUnsafe.start_param) || '';
      const first = sp === 'roulette' ? 'Roulette' : 'Main';
      const firstP = this.go(first, {});
      if (sp === 'roulette') this.stack = [{ name: 'Main', params: {} }, { name: 'Roulette', params: {} }];
      await meP;
      TabBar.refresh(); this.schedule();
      await firstP;
      setTimeout(() => this.prefetchAll(), 300);
      return;
    }
    // браузер: десктопная админка со входом через бота
    G.desk = true;
    try { G.session = localStorage.getItem('grace_session'); } catch (e) { }
    if (G.session) {
      try { G.me = await api('/me'); } catch (e) { G.me = null; }
      if (G.me && G.me.is_admin) { await this.go('desk/Dashboard'); setTimeout(() => this.prefetchAll(), 300); return; }
    }
    this.go('desk/Login');
  },
};

window.App = App;
App.start();
