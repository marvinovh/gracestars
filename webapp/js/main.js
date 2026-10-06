/* роутер, back button, вход в браузере */
'use strict';

const ROUTES = {
  'Main': MainScreen, 'Checkout': CheckoutScreen, 'Done': DoneScreen, 'Profile': ProfileScreen, 'Referrals': ReferralsScreen, 'Roulette': RouletteScreen,
  'admin/Home': AdminHome, 'admin/Funnel': AdminFunnel, 'admin/Delivery': AdminDelivery, 'admin/Orders': AdminOrders, 'admin/Order': AdminOrder,
  'admin/Clients': AdminClients, 'admin/User': AdminUser, 'admin/Marketing': AdminMarketing, 'admin/Settings': AdminSettings,
  'desk/Login': DeskLogin, 'desk/Dashboard': DeskDashboard, 'desk/Orders': DeskOrders, 'desk/Clients': DeskClients, 'desk/Marketing': DeskMarketing, 'desk/Settings': DeskSettings,
};
const TABS = new Set(['Main', 'Profile', 'Referrals', 'admin/Home', 'admin/Orders', 'admin/Clients', 'admin/Marketing', 'admin/Settings',
  'desk/Login', 'desk/Dashboard', 'desk/Orders', 'desk/Clients', 'desk/Marketing', 'desk/Settings']);

const App = {
  stack: [], cur: null, curName: null, el: null, styleEl: null, pending: false, seq: 0,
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
    morphdom(this.el, wrap, {
      childrenOnly: true,
      onBeforeElUpdated(from, to) {
        if (from === document.activeElement && from.tagName === 'TEXTAREA') to.textContent = from.value;
        if (from.tagName === 'DETAILS' && from.open) to.setAttribute('open', '');
        return !from.isEqualNode(to);
      },
    });
  },
  resolve(href) {
    if (!href || href === '#') return null;
    const m = href.match(/^([\w./]+)\.dc\.html(?:\?(.*))?$/);
    if (!m) return null;
    let path = m[1];
    const curDir = this.curName && this.curName.indexOf('/') > 0 ? this.curName.split('/')[0] : '';
    let parts = (curDir ? curDir + '/' + path : path).split('/');
    const out = [];
    parts.forEach(p => { if (p === '..') out.pop(); else if (p && p !== '.') out.push(p); });
    let name = out.join('/');
    if (!IN_TG && name.indexOf('admin/') === 0 && G.desk) name = { 'admin/Home': 'desk/Dashboard', 'admin/Orders': 'desk/Orders', 'admin/Clients': 'desk/Clients', 'admin/Marketing': 'desk/Marketing', 'admin/Settings': 'desk/Settings' }[name] || name;
    const params = {};
    if (m[2]) new URLSearchParams(m[2]).forEach((v, k) => { params[k] = v; });
    return { name, params };
  },
  async go(name, params, opts) {
    opts = opts || {};
    if (!ROUTES[name]) return;
    const my = ++this.seq;
    const back = !!opts.back;
    if (opts.back) { /* уже снят со стека */ }
    else if (TABS.has(name) && !opts.push) this.stack = [{ name, params }];
    else if (opts.replace && this.stack.length) this.stack[this.stack.length - 1] = { name, params };
    else this.stack.push({ name, params });
    if (this.cur) this.cur.unmount();
    const scr = new ROUTES[name](params || {});
    this.cur = scr; this.curName = name;
    const desk = name.indexOf('desk/') === 0;
    document.getElementById('app').classList.toggle('desk', desk);
    const holder = document.createElement('div');
    holder.className = 'scr ' + (back ? 'scr-back' : 'scr-in');
    holder.innerHTML = '<div class="g-loading"><div class="g-spin"></div></div>';
    const app = document.getElementById('app');
    app.innerHTML = ''; app.appendChild(holder);
    this.el = holder;
    this.syncBack();
    try {
      scr.tpl = await Tpl.load(name);
      await scr.load();
    } catch (e) {
      if (my !== this.seq) return;
      holder.innerHTML = '<div style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:24px;text-align:center;color:#9A949E;font-size:15px"><span>' + F.esc(e.message || 'ошибка загрузки') + '</span><button type="button" style="height:44px;padding:0 20px;border-radius:22px;border:0;background:rgba(255,140,39,0.16);color:#FFC46B;font-family:inherit;font-size:15px;font-weight:700" onclick="App.reload()">Повторить</button></div>';
      return;
    }
    if (my !== this.seq) return;
    this.styleEl.textContent = scr.tpl.style;
    holder.innerHTML = '';
    scr.ready = true;
    this.render();
    if (scr.mounted) scr.mounted();
    window.scrollTo(0, 0);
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
    G.session = null;
    if (!silent) api('/logout', { method: 'POST' }).catch(() => { });
    this.go('desk/Login');
  },
  async start() {
    this.styleEl = document.createElement('style');
    document.head.appendChild(this.styleEl);
    document.addEventListener('click', e => {
      const a = e.target.closest && e.target.closest('a[href]');
      if (!a || a.hasAttribute('data-on-click')) return;
      const href = a.getAttribute('href');
      const r = this.resolve(href);
      if (r) { e.preventDefault(); UI.haptic('light'); this.go(r.name, r.params); return; }
      if (/^https?:\/\//.test(href)) { e.preventDefault(); UI.open(href); }
      else if (href === '#') e.preventDefault();
    });
    if (IN_TG) {
      try {
        TG.ready(); TG.expand();
        TG.setHeaderColor('#08070A'); TG.setBackgroundColor('#08070A');
        if (TG.setBottomBarColor) TG.setBottomBarColor('#08070A');
        if (TG.disableVerticalSwipes) TG.disableVerticalSwipes();
        TG.BackButton.onClick(() => this.back());
      } catch (e) { }
      try { G.me = await api('/me'); } catch (e) { G.me = null; }
      const sp = (TG.initDataUnsafe && TG.initDataUnsafe.start_param) || '';
      const m = sp.match(/^buy_(\d+)$/);
      this.go(m ? 'Main' : (sp === 'roulette' ? 'Roulette' : 'Main'), {});
      if (sp === 'roulette') this.stack = [{ name: 'Main', params: {} }, { name: 'Roulette', params: {} }];
      return;
    }
    // браузер: десктопная админка со входом через бота
    G.desk = true;
    try { G.session = localStorage.getItem('grace_session'); } catch (e) { }
    if (G.session) {
      try { G.me = await api('/me'); } catch (e) { G.me = null; }
      if (G.me && G.me.is_admin) return this.go('desk/Dashboard');
    }
    this.go('desk/Login');
  },
};

window.App = App;
App.start();
