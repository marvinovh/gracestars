/* десктопная админка (в браузере, вход через бота) */
'use strict';

const DESK_ST = {
  completed: ['Выдан', '#4CE06A', 'rgba(50,215,75,0.14)'], fulfilling: ['Выдача', '#FFB340', 'rgba(255,159,10,0.16)'], paid: ['Оплачен', '#FFB340', 'rgba(255,159,10,0.16)'],
  pending: ['Ждёт оплаты', '#AEAEB2', 'rgba(174,174,178,0.14)'], failed: ['Проблема', '#FF8A84', 'rgba(255,105,97,0.16)'], canceled: ['Отменён', '#9A949E', 'rgba(142,142,147,0.12)'],
};
const SB = { d: null, ts: 0 };
async function loadSidebar(force) {
  if (!can('stats')) { SB.d = SB.d || { problems: [] }; return SB.d; }   // у роли нет права на сводку: цифры кошелька и прибыли ей не показываем
  if (!force && SB.d && Date.now() - SB.ts < 60000) return SB.d;
  SB.d = await api('/admin/summary?p=t'); SB.ts = Date.now();
  return SB.d;
}
// живое обновление экрана десктопа: раз в LIVE_MS заново тянет данные и перерисовывает. запросы не накладываются друг на друга,
// пока вкладка браузера скрыта — молчит (вернулись на вкладку — обновляет сразу)
const LIVE_MS = 5000;
function deskLive(scr, fn) {
  if (scr._live) return;
  scr._live = true;
  let busy = false;
  const tick = async () => {
    if (busy || !scr.alive || document.hidden || G.refreshing) return;
    busy = true;
    try { await fn(); if (scr.alive) App.schedule(); } catch (e) { } finally { busy = false; }
  };
  scr.every(LIVE_MS, tick);
  const onVis = () => { if (!scr.alive) return document.removeEventListener('visibilitychange', onVis); if (!document.hidden) tick(); };
  document.addEventListener('visibilitychange', onVis);
}
function sidebarVals() {
  const d = SB.d || {};
  const run = d.runway;
  return {
    sbHasProb: !!(d.problems && d.problems.length), sbProb: d.problems ? d.problems.length : 0,
    sbSalesFg: d.paused ? '#FF8A84' : '#4CE06A', sbSalesDot: d.paused ? '#FF453A' : '#32D74B', sbSalesText: d.paused ? 'Продажи на паузе' : 'Продажи идут',
    sbWallet: F.num(d.wallet || 0, 1) + ' TON' + (d.wallet_usdt >= 0.01 ? ' + ' + F.num(d.wallet_usdt, 1) + ' USDT' : ''), sbWalletPct: Math.min(100, run == null ? 100 : run / 30 * 100).toFixed(0) + '%',
    sbApprox: '~' + F.int(d.approx) + ' ⭐',
    sbRunway: run == null ? 'продаж за неделю нет' : 'запаса ~' + Math.round(run) + ' ' + F.plural(Math.round(run), 'день', 'дня', 'дней'),
    sbRunColor: run == null ? '#9A949E' : run < 3 ? '#FF8A84' : run < 10 ? '#FFB340' : '#4CE06A',
    ...(() => {
      const n = d.bot_stars, low = d.stars_low || 50, ok = n != null && n >= low;
      const fg = n == null ? '#9A949E' : ok ? '#4CE06A' : '#FF8A84';
      return { sbStars: n == null ? '—' : F.int(n), sbStarsPct: n == null ? '0%' : Math.min(100, n / (low * 4) * 100).toFixed(0) + '%', sbGiftFg: fg,
        sbGiftDot: n == null ? '#6F6A73' : ok ? '#32D74B' : '#FF453A', sbGiftStatus: n == null ? 'Баланс неизвестен' : ok ? 'Подарки выдаются' : 'Мало звёзд',
        sbGiftSub: n == null ? 'не удалось получить баланс' : ok ? 'порог оповещения ' + F.int(low) + ' ★' : 'пополните — мишки не выдадутся' };
    })(),
    sbRefAnim: G.refreshing ? 'g-rot .8s linear infinite' : 'none', sbRefText: G.refreshing ? 'Обновляем…' : 'Обновить',
    async sbRefresh() {
      // кнопка «обновить»: заново грузим данные текущего экрана и сайдбара, без перезагрузки страницы
      if (G.refreshing || !App.cur) return;
      G.refreshing = true; App.schedule();
      const scr = App.cur;
      try { await Promise.all([scr.load(), loadSidebar(true)]); if (scr.alive) UI.toast('данные обновлены'); } catch (e) { UI.err(e); }
      G.refreshing = false; App.schedule();
    },
  };
}

class DeskLogin extends Screen {
  constructor(p) { super(p); this.state = { waiting: false, error: '' }; }
  async poll(nonce) {
    if (!this.alive) return;
    try {
      const r = await fetch('/api/weblogin/' + nonce).then(x => x.json());
      if (r.status === 'ok') {
        G.session = r.token; try { localStorage.setItem('grace_session', r.token); } catch (e) { }
        G.me = await api('/me'); UI.toast('вы вошли'); App.go('desk/Dashboard'); return;
      }
      if (r.status === 'denied') { this.setState({ waiting: false, error: 'этот аккаунт не администратор' }); return; }
      if (r.error) { this.setState({ waiting: false, error: 'ссылка устарела — нажмите ещё раз' }); return; }
    } catch (e) { }
    this.later(1500, () => this.poll(nonce));
  }
  renderVals() {
    const self = this, st = this.state;
    return {
      text: 'Войдите через Telegram — бот подтвердит, что вы администратор, и эта страница откроется сама.',
      btnText: st.waiting ? 'Открыть бота ещё раз' : 'Войти через Telegram', waiting: st.waiting, error: st.error,
      async login() {
        try {
          if (!self.nonce || !st.waiting) { const r = await fetch('/api/weblogin', { method: 'POST' }).then(x => x.json()); self.nonce = r.nonce; self.link = r.link; self.poll(r.nonce); }
          self.setState({ waiting: true, error: '' });
          window.open(self.link, '_blank', 'noopener');
        } catch (e) { self.setState({ error: 'не удалось начать вход' }); }
      },
    };
  }
}

class DeskDashboard extends Screen {
  constructor(p) { super(p); this.state = { p: 't' }; }
  async load() {
    const [s, dl, h, au] = await Promise.all([api('/admin/summary?p=' + this.state.p), api('/admin/delivery?p=24'), api('/admin/health').catch(() => null), can('audit') ? api('/admin/audit?page=1&per=12').catch(() => null) : null, loadSidebar()]);
    this.d = s; this.dl = dl; this.h = h; this.au = au; SB.d = SB.d || s;
    deskLive(this, () => this.refresh());
  }
  async refresh() {
    const p = this.state.p;
    const [d, dl, h, au] = await Promise.all([api('/admin/summary?p=' + p), api('/admin/delivery?p=24'), api('/admin/health').catch(() => null), can('audit') ? api('/admin/audit?page=1&per=12').catch(() => null) : null]);
    if (p !== this.state.p) return;   // пока грузили, выбрали другой период — эти данные уже не нужны
    this.d = d; this.dl = dl; if (h) this.h = h; if (au) this.au = au;
    if (p === 't') { SB.d = d; SB.ts = Date.now(); } else await loadSidebar(true);
  }
  async pick(k) { this.setState({ p: k }); try { this.d = await api('/admin/summary?p=' + k); App.schedule(); } catch (e) { UI.err(e); } }
  renderVals() {
    const self = this, st = this.state, d = this.d, per = d.period, dl = this.dl;
    const labels = { t: 'Сегодня', y: 'Вчера', '7': '7 дней', m: 'Этот месяц', a: 'Всё время' };
    const rev = per.rev.length ? per.rev : [0], prof = per.prof.length ? per.prof : [0];
    const max = Math.max(1, ...rev) * 1.15, n = rev.length;
    const pts = rev.map((v, i) => [n > 1 ? i / (n - 1) * 700 : 0, 220 - v / max * 220]);
    const pp = prof.map((v, i) => [n > 1 ? i / (n - 1) * 700 : 0, 220 - Math.max(0, v) / max * 220]);
    const path = P => P.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
    const line = path(pts);
    const nice = v => v >= 1000 ? Math.round(v / 1000) + 'k' : String(Math.round(v));
    const c = per.funnel; let worst = null;
    for (let i = 1; i < c.length; i++) { if (!c[i - 1]) continue; const r = c[i] / c[i - 1]; if (!worst || r < worst.r) worst = { r, i }; }
    const names = ['Запустили бота', 'Открыли «купить»', 'Выбрали количество', 'Выбрали получателя', 'Выбрали оплату', 'Создали счёт', 'Оплатили', 'Получили звёзды'];
    const funnel = names.map((nm, i) => {
      const w = worst && i === worst.i;
      return { name: nm, n: F.int(c[i]), conv: i ? (c[i - 1] ? Math.round(c[i] / c[i - 1] * 100) + '%' : '—') : '', w: Math.max(2, c[i] / Math.max(1, c[0]) * 100) + '%', d: (i * 0.06) + 's',
        bar: w ? 'linear-gradient(90deg, #FF453A, #FF8A84)' : 'linear-gradient(90deg, #FF8C27, #FCB825)', lc: w ? '#FF8A84' : '#E7E2E9', cc: w ? '#FF8A84' : '#9A949E' };
    });
    const delta = per.prev_profit ? Math.round((per.profit - per.prev_profit) / Math.abs(per.prev_profit) * 100) : null;
    const prevName = { t: 'к вчера', y: 'к позавчера', '7': 'к прошлой неделе', m: 'к прошлому месяцу', '30': 'к прошлому месяцу', a: '' }[st.p];
    const tot = Math.max(0.0001, Math.abs(d.base) + Math.abs(d.weekend || 0) + Math.abs(d.hour) + Math.abs(d.surge));
    const dn = dl.n || 0, pc = x => dn ? Math.round(x / dn * 100) : 0;
    const now = F.msk();
    const days = ['воскресенье', 'понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота'];
    const mon = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
    // состояние систем (раньше отдельная вкладка «здоровье»): интеграции и последние ошибки бота
    const H = this.h || d.health || { items: [], errors: [], errors_24h: 0 }, hSum = healthSummary(H.items);
    return Object.assign(sidebarVals(), {
      hItems: H.items.map(i => ({ label: i.label, text: i.text, dot: HSTATE[i.state] || HSTATE.none, fg: HEALTH_FG[i.state] || HEALTH_FG.none })),
      sumText: hSum.text, sumFg: hSum.fg, hErrors: H.errors.map(e => ({ when: F.ago(e.ts), src: e.src || 'бот', text: e.text })), hasErrs: H.errors.length > 0, noErrs: H.errors.length === 0,
      errors24: F.int(H.errors_24h), errCol: H.errors_24h ? '#FFB340' : '#9A949E',
      dateLine: days[now.getUTCDay()] + ', ' + now.getUTCDate() + ' ' + mon[now.getUTCMonth()] + ' · данные обновляются каждые 5 секунд',
      periods: ['t', 'y', '7', 'm', 'a'].map(k => ({ label: labels[k], bg: k === st.p ? GRAD : 'transparent', fg: k === st.p ? '#1A0E00' : '#C9C3CC', pick() { self.pick(k); } })),
      fund: fundBot,
      k: { profit: F.money0(per.profit) + ' ₽', profitDelta: (st.p === 'a' ? 'за всё время' : delta == null ? 'нет данных для сравнения' : (delta >= 0 ? '▲ ' : '▼ ') + Math.abs(delta) + '% ' + prevName) + fxNote(per.fx) },
      kpis: [
        { label: 'Оборот', value: bigRub(per.turnover), sub: 'с учётом пополнений', subColor: '#9A949E' },
        { label: 'Продано звёзд', value: F.int(per.stars) + ' ★', sub: 'по ' + F.num(d.price, 3) + ' ₽', subColor: '#9A949E' },
        { label: 'Заказы', value: F.int(per.orders), sub: d.problems.length ? d.problems.length + ' ' + F.plural(d.problems.length, 'проблемный', 'проблемных', 'проблемных') : 'проблемных нет', subColor: d.problems.length ? '#FF8A84' : '#4CE06A' },
        { label: 'Пользователи', value: F.int(per.new_users), sub: 'новых · на балансах ' + F.money0(d.balances) + ' ₽', subColor: '#9A949E' },
        { label: 'Курс TON', value: d.ton_rub ? F.num(d.ton_rub, 2) + ' ₽' : '—', sub: d.cost_avg ? 'рынок · куплен по ' + F.num(d.cost_avg, 2) + ' ₽' + (Math.abs(d.paper || 0) >= 1 ? ' · запас ' + fxRub(d.paper) : '') : 'за 1 TON', subColor: Math.abs(d.paper || 0) >= 1 ? (d.paper > 0 ? '#4CE06A' : '#FF8A84') : '#9A949E' },
      ],
      hv: st.hv != null && st.hv < n, hvX: n > 1 && st.hv != null ? (st.hv / (n - 1) * 100) + '%' : '0%',
      hvY1: st.hv != null && pts[st.hv] ? (pts[st.hv][1] / 220 * 100) + '%' : '0%', hvY2: st.hv != null && pp[st.hv] ? (pp[st.hv][1] / 220 * 100) + '%' : '0%',
      hvSide: st.hv != null && n > 1 && st.hv / (n - 1) > 0.6 ? 'right' : 'left', hvOff: st.hv != null && n > 1 ? (st.hv / (n - 1) > 0.6 ? (100 - st.hv / (n - 1) * 100) : (st.hv / (n - 1) * 100)) + '%' : '0%',
      hvLabel: st.hv != null && per.pl ? per.pl[st.hv] : '', hvRev: st.hv != null ? F.int(rev[st.hv]) : '', hvProf: st.hv != null ? F.int(prof[st.hv] || 0) : '',
      hvOrders: st.hv != null && per.pords ? per.pords[st.hv] : '', hvStars: st.hv != null && per.pstars ? F.int(per.pstars[st.hv]) : '',
      chartMove(e) { const r = e.currentTarget.getBoundingClientRect(); const i = n > 1 ? Math.max(0, Math.min(n - 1, Math.round((e.clientX - r.left) / r.width * (n - 1)))) : 0; if (i !== self.state.hv) self.setState({ hv: i }); },
      chartLeave() { if (self.state.hv != null) self.setState({ hv: null }); },
      lineD: line, areaD: line + ' L700 220 L0 220 Z', profitD: path(pp), ax: { a: nice(max), b: nice(max * 2 / 3), c: nice(max / 3) }, xl: per.xl,
      abText: abTestLines(d.ab_test).length ? 'тест наценки новичков\n' + abTestLines(d.ab_test).join('\n') : '',
      ...deviceRows(per.devices),
      funnel, conv: c[0] ? (c[6] / c[0] * 100).toFixed(1).replace('.', ',') + '%' : '—', worst: worst ? names[worst.i - 1] + '» → «' + names[worst.i] : '—',
      price: F.num(d.price, 4), markup: F.num(d.markup), fb: (Math.abs(d.base) / tot * 100).toFixed(2), fh: (Math.abs(d.hour) / tot * 100).toFixed(2), fs: (Math.abs(d.surge) / tot * 100).toFixed(2),
      chBase: 'база ' + F.num(d.base) + '%', hasWeek: !!d.weekend, fw: (Math.abs(d.weekend || 0) / tot * 100).toFixed(2), chWeek: 'выходные ' + (d.weekend > 0 ? '+' : '') + F.num(d.weekend || 0), chHour: 'по часам ' + (d.hour > 0 ? '+' : '') + d.hour, chSurge: 'всплеск ' + (d.surge > 0 ? '+' : '') + d.surge, chComp: 'конкуренты ' + (d.comp > 0 ? '+' : '') + F.num(d.comp),
      newbieText: 'Новичкам (0 заказов) — фиксированная ' + F.num(d.newbie) + '%', costRate: d.cost_rate ? F.num(d.cost_rate, 2) + ' ₽' + (d.cost_prem != null ? ' · рынок ' + (d.cost_prem >= 0 ? '+' : '−') + F.num(Math.abs(d.cost_prem) * 100, 1) + '%' : '') : 'не указан (по рынку)',
      avgRate: d.cost_avg ? F.num(d.cost_avg, 2) + ' ₽' + (Math.abs(d.paper || 0) >= 1 ? ' · запас ' + fxRub(d.paper) : '') : 'не указан (по рынку)', cost: F.num(d.cost, 4), frag: F.num(d.frag_total, 4) + ' TON' + (d.frag_comm ? ' + ' + F.num(d.frag_comm) + '%' : ''), tonRub: F.num(d.ton_rub, 2),
      days7: (() => { const a = d.days7 || [], mx = Math.max(1, ...a.map(x => x.rev)); return a.map(x => ({ label: x.today ? 'сегодня' : x.wd + ' ' + x.dm, sum: F.money0(x.rev) + ' ₽',
        w: (x.rev / mx * 100).toFixed(1), orders: x.orders + ' ' + F.plural(x.orders, 'заказ', 'заказа', 'заказов'), fg: x.today ? '#FFFFFF' : '#C9C3CC', lfg: x.today ? '#FFC46B' : '#9A949E', fw: x.today ? '700' : '600' })); })(),
      days7Sum: F.money0((d.days7 || []).reduce((s, x) => s + x.rev, 0)) + ' ₽', hasDays7: (d.days7 || []).length > 0,
      dash: (276.5 * (1 - (dn ? dl.fast / dn : 0))).toFixed(1), median: dl.median != null ? F.sec(dl.median) : '—', avg: F.sec(dl.avg), p95: F.sec(dl.p95),
      okPct: dl.attempts ? Math.round(dl.oks / dl.attempts * 100) + '%' : '—', f1: Math.max(0.01, pc(dl.fast)), f2: Math.max(0.01, pc(dl.mid)), f3: Math.max(0.01, pc(dl.slow)), p1: pc(dl.fast) + '%', p2: pc(dl.mid) + '%', p3: pc(dl.slow) + '%',
      probN: d.problems.length, probs: d.problems.slice(0, 4).map(p => ({ id: p.id, item: p.item, to: p.to, sum: F.money0(p.sum), reason: p.reason, ago: p.ago + ' назад' })), noProbs: !d.problems.length,
      showAudit: !!this.au, showRecent: !this.au,
      showMargin: can('stats'), showEvents: can('marketing'), openMargin() { showMargin(self.state && self.state.p || 't'); }, openEvents() { showEvents(); }, showApip: can('settings'), openApip() { showApiPartners(); },
      auditRows: this.au ? this.au.rows.map(e => ({ when: F.time(e.ts), who: e.name, role: e.role_name || 'клиент', src: e.src, action: e.action, hasTarget: !!e.target, target: e.target,
        hasDetails: !!e.details, details: e.details, fg: AUDIT_FG(e.result), result: e.result === 'ok' ? 'ок' : e.result })) : [], auditEmpty: !!this.au && !this.au.rows.length,
      recent: d.recent.map(o => { const s = DESK_ST[o.st]; return { id: o.id, user: o.user, item: orderTitle(o), pay: o.pay, sum: F.money0(o.sum), status: s[0], color: s[1], tint: s[2] }; }),
    });
  }
}

class DeskOrders extends Screen {
  constructor(p) { super(p); this.state = { f: 'all', sel: p.sel ? Number(p.sel) : null, q: '', busy: false, page: 1 }; this.d = { rows: [], counts: {}, found: 0, page: 1, pages: 1, per: 15 }; }
  url(st) { st = st || this.state; return '/admin/orders?f=' + st.f + '&q=' + encodeURIComponent(String(st.q).trim()) + '&page=' + st.page; }
  // выбранный заказ может быть на другой странице — карточку держим отдельно и обновляем, когда он попадает в список
  keepSel(rows) { const o = rows.find(x => x.id === this.state.sel); if (o) this.selRow = o; }
  async load() {
    const [r] = await Promise.all([api(this.url()), loadSidebar()]); this.d = r; this.state.page = r.page;
    if (this.state.sel == null && r.rows[0]) this.state.sel = r.rows[0].id;
    this.keepSel(r.rows);
    if (this.state.sel != null && !this.selRow) { try { this.selRow = await api('/admin/order/' + this.state.sel); } catch (e) { } }
    deskLive(this, async () => {
      if (this.state.busy) return;
      const [r] = await Promise.all([api(this.url()), loadSidebar(true)]);
      if (this.state.busy) return;
      this.d = r; this.keepSel(r.rows);
    });
  }
  async go(patch) {
    const next = Object.assign({}, this.state, patch);
    try { const r = await api(this.url(next)); if (!this.alive) return; this.d = r; this.setState(Object.assign(patch, { page: r.page })); this.keepSel(r.rows); } catch (e) { UI.err(e); }
  }
  search(el) { clearTimeout(this.qt); this.qt = setTimeout(() => { const q = el.value.trim(); if (q !== String(this.state.q).trim()) this.go({ q, page: 1 }); }, 350); }
  async act(o, action, question) {
    if (this.state.busy || !(await UI.confirm(question))) return;
    this.setState({ busy: true });
    try { await api('/admin/order/' + o.id + '/' + action, { method: 'POST' }); UI.toast('готово'); this.d = await api(this.url()); this.selRow = await api('/admin/order/' + o.id); await loadSidebar(true); } catch (e) { UI.err(e); }
    if (this.alive) this.setState({ busy: false });
  }
  renderVals() {
    const self = this, st = this.state;
    const d = this.d, cnt = d.counts || {};
    const groups = [['all', 'Все'], ['failed', 'Проблемные'], ['work', 'В работе'], ['completed', 'Выданы'], ['canceled', 'Отменены']];
    const nFail = cnt.failed || 0;
    const chips = groups.map(g => {
      const on = g[0] === st.f, fail = g[0] === 'failed';
      return { label: g[1], count: cnt[g[0]] || 0, bg: on ? GRAD : (fail ? (nFail ? 'rgba(255,105,97,0.12)' : 'rgba(50,215,75,0.10)') : '#141217'), fg: on ? '#1A0E00' : (fail ? (nFail ? '#FF8A84' : '#4CE06A') : '#FFFFFF'),
        pick() { self.go({ f: g[0], page: 1 }); } };
    });
    const rows = d.rows.map(o => {
      const s = DESK_ST[o.st], on = o.id === st.sel;
      return { colDisp: this.selRow ? 'none' : '', id: o.id, user: o.user, item: orderTitle(o), pay: o.pay, sum: F.money0(o.sum), status: s[0], color: s[1], tint: s[2], time: F.time(o.created),
        selBg: on ? 'rgba(255,140,39,0.08)' : 'transparent', selShadow: on ? 'inset 3px 0 0 #FF8C27' : 'none', pick() { self.selRow = o; self.setState({ sel: o.id }); } };
    });
    const o = st.sel != null ? this.selRow : null;
    let s = {};
    if (o) {
      const ss = DESK_ST[o.st], prob = o.st === 'failed';
      s = { id: o.id, user: o.user, uid: o.uid, item: o.kind === 'topup' ? 'Пополнение' : o.item, to: o.to, pay: o.pay + (o.bal ? ' (' + F.money(o.bal) + ' ₽ с баланса + ' + F.money(o.invoice) + ' ₽ по счёту)' : ''), sum: F.money(o.sum), status: ss[0], color: ss[1], tint: ss[2], time: F.time(o.created), pid: o.pid,
        ...orderProfitVals(o),
        problem: prob, reason: o.reason || 'выдача не завершилась', hasTx: o.st === 'completed' && (o.tx || o.sec != null), dt: o.sec != null ? F.sec(o.sec) : '—', txText: o.tx ? 'TON tx: ' + o.tx : 'хэш транзакции не сохранился',
        border: prob ? 'rgba(255,105,97,0.35)' : 'rgba(255,255,255,0.06)' };
    }
    return Object.assign(sidebarVals(), {
      chips, rows, empty: !rows.length, hasSel: !!o, colDisp: o ? 'none' : '', s, q: st.q, closeCard() { self.selRow = null; self.setState({ sel: null }); }, onQ(e) { self.search(e.target); },
      ...pagerVals(d.page, d.pages, d.found, d.per, n => self.go({ page: n })),
      redeliver() { self.act(o, 'redeliver', 'Выдать заказ #' + o.id + ' повторно? Если звёзды уже дошли — получатель получит их дважды.'); },
      refund() { self.act(o, 'refund', 'Вернуть ' + F.money(o.sum) + ' ₽ на баланс и закрыть заказ #' + o.id + '?'); },
      resolve() { self.act(o, 'resolve', 'Засчитать заказ #' + o.id + ' выполненным? Fragment ничего не покупает: продажа уйдёт в лог и прибыль, клиенту придёт «отправлено». Только если получатель точно всё получил.'); },
    });
  }
}

class DeskClients extends Screen {
  constructor(p) { super(p); this.state = { f: p.f || 'all', sel: p.sel ? Number(p.sel) : null, q: '', page: 1 }; this.cards = {}; }
  url(st) { st = st || this.state; return '/admin/clients?f=' + st.f + '&sort=' + (st.f === 'all' ? 'new' : 'spent') + '&q=' + encodeURIComponent(String(st.q).trim()) + '&page=' + st.page; }
  async load() {
    const [r] = await Promise.all([api(this.url()), loadSidebar()]); this.d = r; this.state.page = r.page; if (this.state.sel == null && r.rows[0]) this.state.sel = r.rows[0].id; this.fetchCard(this.state.sel);
    deskLive(this, async () => {
      const st0 = Object.assign({}, this.state), sel = st0.sel;
      const [r, card] = await Promise.all([api(this.url(st0)), sel ? api('/admin/user/' + sel) : null, loadSidebar(true)]);
      if (st0.f === this.state.f && st0.page === this.state.page && st0.q === this.state.q) this.d = r;
      if (card && !document.querySelector('.g-sheet')) this.cards[sel] = card;   // открыта шторка по клиенту — карточку под ней не трогаем
    });
  }
  async go(patch) {
    const next = Object.assign({}, this.state, patch);
    try { const r = await api(this.url(next)); if (!this.alive) return; this.d = r; this.setState(Object.assign(patch, { page: r.page })); } catch (e) { UI.err(e); }
  }
  pickF(f) { return this.go({ f, page: 1 }); }
  search(el) { clearTimeout(this.qt); this.qt = setTimeout(() => { const q = el.value.trim(); if (q !== String(this.state.q).trim()) this.go({ q, page: 1 }); }, 350); }
  async fetchCard(id, force) { if (!id || (this.cards[id] && !force)) return; try { this.cards[id] = await api('/admin/user/' + id); App.schedule(); } catch (e) { } }
  renderVals() {
    const self = this, st = this.state, d = this.d;
    const list = d.rows;
    const isRefs = st.f === 'refs';
    const rows = list.map((u, i) => {
      const on = u.id === st.sel;
      return { colDisp: this.cards[st.sel] ? 'none' : '', id: u.id, name: u.name, photo: u.av, initial: F.initial(u.name), bal: F.money0(u.bal), orders: u.orders, stars: F.int(u.stars), spent: F.money0(u.spent), src: u.plus ? 'до ' + F.dm(u.plus.until) + ' · ' + (u.plus.auto ? 'автопродление' + (u.plus.card ? ' ' + u.plus.card : '') : 'без автопродления') : u.src, since: F.dm(u.since),
        refs: F.int(u.refs), buyers: F.int(u.buyers), rev: F.money0(u.rev), earned: F.money0(u.earned), earned30: F.money0(u.earned30),
        av: u.susp ? '#7A3B38' : avatarBg(u.id), selBg: on ? 'rgba(255,140,39,0.08)' : 'transparent', selShadow: on ? 'inset 3px 0 0 #FF8C27' : 'none',
        pick() { self.setState({ sel: u.id }); self.fetchCard(u.id); } };
    });
    const u = this.cards[st.sel];
    const s = u ? { photo: u.av, initial: F.initial(u.name), name: u.name, id: u.id, since: F.dm(u.created), bal: F.money(u.balance), orders: u.orders, stars: F.int(u.stars), spent: F.money0(u.spent),
      disc: u.discount ? F.num(u.discount) + '%' + (u.discount_until ? ' до ' + F.dm(u.discount_until) : '') : 'нет', streak: u.streak + ' дн · ' + u.bonus,
      roul: u.spins + ' ' + F.plural(u.spins, 'спин', 'спина', 'спинов') + ' · ' + (u.promos.length ? u.promos.map(p => p.toUpperCase()).join(', ') : 'нет'),
      ref: u.ref ? u.ref.name : u.src, refs: u.refs ? u.refs + ' · заработал ' + F.money0(u.refs_income) + ' ₽' : '0',
      refsBuy: (u.refs_buyers || 0) + ' · оборот ' + F.money0(u.refs_rev) + ' ₽', earned30: F.money0(u.refs_earned30) + ' ₽' } : {};
    const F_ = [['all', 'Все'], ['top', 'Топ покупателей'], ['plus', 'Grace Plus'], ['refs', 'Рефоводы'], ['susp', 'Подозрительные'], ['staff', 'Команда'], ['partners', 'Партнёры']];
    const ps = st.f === 'plus' && d.plus;
    return Object.assign(sidebarVals(), u ? userCardActions(this, u, () => this.fetchCard(u.id, true)) : {}, {
      hasPlus: !!ps, plusTiles: ps ? plusTiles(ps) : [], plusDays: ps ? plusDays(ps) : [], plusDaysSum: ps ? F.money0(ps.days14.reduce((a, x) => a + x.sum, 0)) + ' ₽ за 14 дн.' : '',
      srcHead: st.f === 'plus' ? 'Grace Plus' : 'Источник',
      headLine: F.int(d.total) + ' ' + F.plural(d.total, 'пользователь', 'пользователя', 'пользователей') + ' · на балансах ' + F.money0(d.balances) + ' ₽',
      chips: F_.map(([k, l]) => { const on = k === st.f, red = k === 'susp'; return { label: l, bg: on ? GRAD : (red ? 'rgba(255,105,97,0.12)' : '#141217'), fg: on ? '#1A0E00' : (red ? '#FF8A84' : '#FFFFFF'), pick() { self.pickF(k); } }; }),
      rows: isRefs ? [] : rows, rrows: isRefs ? rows : [], isRefs, tblDisp: isRefs ? 'none' : '', refsDisp: isRefs ? '' : 'none',
      refsLine: isRefs ? F.int(d.refs_n) + ' ' + F.plural(d.refs_n, 'рефовод', 'рефовода', 'рефоводов') + ' · привели ' + F.int(d.refs_referred) + ' · заработали ' + F.money0(d.refs_earned) + ' ₽' : '',
      isSusp: st.f === 'susp', hasSel: !!u, colDisp: u ? 'none' : '', s, q: st.q, closeCard() { self.setState({ sel: null }); }, onQ(e) { self.search(e.target); },
      ...pagerVals(d.page, d.pages, d.found, d.per, n => self.go({ page: n })),
    });
  }
}

class DeskMarketing extends Screen {
  constructor(p) { super(p); this.state = { ptype: 'discount', pval: '', puses: '', pcode: '', pdeadline: '', ftitle: '', fpct: 7, fdur: 24, fseg: 'all', seg: 'all', msg: '', btn: 'buy', psel: null, pstat: null }; }
  async load() {
    const [d] = await Promise.all([api('/admin/marketing'), loadSidebar()]); this.d = d;
    deskLive(this, async () => { const [d] = await Promise.all([api('/admin/marketing'), loadSidebar(true)]); this.d = d; });
  }
  async showPromo(code) {
    const request = this.promoRequest = {};
    this.setState({ psel: code, pstat: null });
    try {
      const r = await api('/admin/promo/' + encodeURIComponent(code));
      if (this.promoRequest === request && this.state.psel === code) this.setState({ pstat: r });
    } catch (e) {
      if (this.promoRequest === request && this.state.psel === code) {
        this.setState({ psel: null });
        UI.err(e);
      }
    }
  }
  async changePromo(code, active = null) {
    if (this.state.pbusy) return;
    this.setState({ pbusy: true });
    try {
      if (active === null && !(await UI.confirm('удалить промокод ' + code.toUpperCase() + '? код перестанет работать, статистика сохранится'))) return;
      const path = '/admin/promo/' + encodeURIComponent(code);
      await api(path + (active === null ? '/delete' : '/active'), { body: active === null ? {} : { active } });
      UI.toast(active === null ? 'промокод удалён' : active ? 'промокод включён' : 'промокод деактивирован');
      if (this.state.psel === code) await this.showPromo(code);
      const fresh = await api('/admin/marketing');
      this.d.promos = fresh.promos;
      this.d.promos_deleted = fresh.promos_deleted;
    } catch (e) { UI.err(e); }
    finally { this.setState({ pbusy: false }); }
  }
  saveOddsSoon() { clearTimeout(this.oddsT); this.oddsT = setTimeout(() => Mk.saveOdds(this, this.d.odds.map(o => o.chance)), 700); }
  renderVals() {
    const self = this, st = this.state, d = this.d;
    const PTD = { balance: ['На баланс', 'Сумма, ₽', '100'], discount: ['На скидку', 'Скидка, %', '10'], stars: ['На звёзды', 'Звёзд', '50'] };
    const pv = parseInt(String(st.pval).replace(/\D/g, ''), 10), uses = parseInt(String(st.puses).replace(/\D/g, ''), 10);
    const code = String(st.pcode).toUpperCase().replace(/\s/g, '');
    const valErr = st.ptype === 'stars' && !isNaN(pv) && pv < 50;
    const pvL = isNaN(pv) ? '' : (st.ptype === 'balance' ? '+' + pv + ' ₽' : st.ptype === 'discount' ? '−' + pv + '%' : '+' + pv + ' ★');
    const chip = (arr, cur, key, f) => arr.map(v => { const on = v === cur; return { label: f(v), border: on ? '#FF9F30' : 'rgba(255,255,255,0.08)', bg: on ? 'rgba(255,140,39,0.18)' : '#1D1A21', fg: on ? '#FFC46B' : '#FFFFFF', pick() { const o = {}; o[key] = v; self.setState(o); } }; });
    const FS = { all: 'Все', new: 'Новички', buyers: 'Покупавшие', lapsed: 'Давно не покупали' };
    const B = [['buy', 'купить звёзды'], ['roulette', 'рулетка'], ['ref', 'рефералы'], ['app', 'открыть мини-апп'], ['none', 'без кнопки']];
    const bcur = B.find(b => b[0] === st.btn);
    const total = d.odds.reduce((a, o) => a + o.chance, 0);
    const act = d.flashes.find(f => f.active), now = Date.now() / 1000;
    const ps = st.pstat, pst = ps ? ps.stats : null, sel = st.psel;
    const pRow = p => ({ code: p.code.toUpperCase(), status: p.status, val: promoVal(p), uses: p.used + ' / ' + (p.used + p.left), w: Math.round(p.used / Math.max(1, p.used + p.left) * 100) + '%', open() { self.showPromo(p.code); } });
    const money = v => F.money0(v) + ' ₽';
    const pStats = pst ? [
      { label: 'привели людей', value: F.int(pst.users), color: '#FFFFFF' },
      { label: 'из них новых', value: F.int(pst.new_users), color: '#FFFFFF' },
      { label: 'купили', value: F.int(pst.buyers), color: '#FFFFFF' },
      { label: 'заказов', value: F.int(pst.orders), color: '#FFFFFF' },
      { label: 'оборот', value: money(pst.revenue), color: '#FFFFFF' },
      { label: 'себестоимость', value: money(pst.cost), color: '#FFFFFF' },
      { label: 'прибыль', value: money(pst.profit), color: '#FFFFFF' },
      { label: 'раздали', value: pst.type === 'discount' ? 'в цене' : money(pst.spent), color: '#FFFFFF' },
      { label: 'итого', value: (pst.net > 0 ? '+' : '') + money(pst.net), color: pst.net < 0 ? '#FF8A84' : '#FFC46B' },
    ] : [];
    const pNote = pst ? ('оборот — сколько заплатили привлечённые после активации; прибыль = оборот − себестоимость выдач' + (pst.ref_bonuses ? ' − рефбонусы ' + money(pst.ref_bonuses) : '') + (pst.type === 'discount' ? '. скидка уже в цене покупок' : '; итого = прибыль − раздано по промокоду') + (pst.estimated ? '. у ' + pst.estimated + ' старых продаж себестоимость оценена' : '') + '. без комиссии платёжки') : '';
    return Object.assign(sidebarVals(), {
      promos: d.promos.map(pRow), promosDeleted: d.promos_deleted.map(pRow), hasDeleted: d.promos_deleted.length > 0,
      pShow: !!sel, pLoading: !!sel && !ps, pReady: !!ps, pCode: sel ? String(sel).toUpperCase() : '', pVal: ps ? promoVal(ps) : '',
      pClose() { self.setState({ psel: null, pstat: null }); }, pStats, pNote,
      pOnKey(e) { if (e.key === 'Escape') self.setState({ psel: null, pstat: null }); },
      pCanDel: !!ps && !ps.deleted, pDeleted: !!ps && !!ps.deleted, pDelDate: ps && ps.deleted_at ? F.dm(ps.deleted_at) : '',
      pStatus: ps && ps.status, pDeadline: ps && ps.deadline, pBusy: !!st.pbusy,
      pCanToggle: !!ps && !ps.deleted && (!ps.deactivated || !ps.expires_at || ps.expires_at > now),
      pToggleLabel: ps && ps.deactivated ? 'Включить промокод' : 'Деактивировать промокод',
      pToggle() { if (ps) self.changePromo(ps.code, ps.deactivated); },
      pDelete() { if (ps) self.changePromo(ps.code); },
      totalUses: F.int([...d.promos, ...d.promos_deleted].reduce((a, p) => a + p.used, 0)),
      ptypes: ['balance', 'discount', 'stars'].map(k => ({ label: PTD[k][0], bg: st.ptype === k ? GRAD : 'transparent', fg: st.ptype === k ? '#1A0E00' : '#C9C3CC', pick() { self.setState({ ptype: k }); } })),
      valLabel: PTD[st.ptype][1], valPh: PTD[st.ptype][2],
      pval: st.pval, onPval(e) { self.setState({ pval: e.target.value }); }, puses: st.puses, onPuses(e) { self.setState({ puses: e.target.value }); },
      pcode: st.pcode, onPcode(e) { self.setState({ pcode: e.target.value.replace(/\s/g, '') }); }, gen() { self.setState({ pcode: genCode() }); },
      pdeadline: st.pdeadline, onPdeadline(e) { self.setState({ pdeadline: e.target.value }); }, pCreating: !!st.pcreating,
      valErr, canCreate: (code && !isNaN(pv) && !isNaN(uses) && !valErr) ? '1' : '0.45',
      preview: code ? code + (pvL ? ' · ' + pvL : '') + (isNaN(uses) ? '' : ' · ' + uses + ' акт.') : 'промокод', createPromo() { Mk.createPromo(self); },
      flashActive: !!act, noFlash: !act, fTitle: act ? act.title + ' −' + F.num(act.pct) + '%' : '',
      fSub: act ? act.seg_name + ' · ещё ' + F.left(act.ends - now) + ' · ' + act.orders + ' ' + F.plural(act.orders, 'покупка', 'покупки', 'покупок') : '', stopFlash() { if (act) Mk.stopFlash(self, act); },
      flashHist: d.flashes.filter(f => !f.active).map(f => ({ title: f.title + ' −' + F.num(f.pct) + '%', state: 'завершена · ' + f.orders + ' ' + F.plural(f.orders, 'покупка', 'покупки', 'покупок') })),
      ftitle: st.ftitle, onFtitle(e) { self.setState({ ftitle: e.target.value }); },
      pcts: chip([3, 5, 7, 10, 15], st.fpct, 'fpct', v => v + '%'), durs: chip([3, 6, 12, 24, 48], st.fdur, 'fdur', h => h < 24 ? h + ' ч' : (h / 24) + ' дн'),
      fsegs: chip(['all', 'new', 'buyers', 'lapsed'], st.fseg, 'fseg', k => FS[k]), launchNotify() { Mk.launch(self, true); }, launchSilent() { Mk.launch(self, false); },
      segments: [['all', 'Всем'], ['0', 'Не покупали'], ['1', 'Купили 1 раз'], ['2plus', 'Купили 2+']].map(([k, l]) => { const on = k === st.seg; return { label: l, n: F.int(d.segments[k] || 0), border: on ? '#FF9F30' : 'rgba(255,255,255,0.08)', bg: on ? 'rgba(255,140,39,0.16)' : '#1D1A21', pick() { self.setState({ seg: k }); } }; }),
      msg: st.msg, onMsg(e) { self.setState({ msg: e.target.value }); }, msgPreview: st.msg || 'Текст сообщения',
      btns: B.map(b => { const on = b[0] === st.btn; return { label: b[1], border: on ? '#FF9F30' : 'rgba(255,255,255,0.08)', bg: on ? 'rgba(255,140,39,0.16)' : '#1D1A21', pick() { self.setState({ btn: b[0] }); } }; }),
      hasBtn: st.btn !== 'none', btnLabel: bcur[1], bcN: F.int(d.segments[st.seg] || 0), sendBc() { Mk.sendBc(self); },
      odds: d.odds.map((o, i) => {
        const set = dd => { const nv = Math.max(0, Math.min(100, o.chance + dd)); if (total - o.chance + nv > 100) return; o.chance = nv; App.schedule(); self.saveOddsSoon(); };
        return { label: o.label === '50★' ? '50 ★' : o.label, pct: F.num(o.chance), w: Math.min(100, o.chance / 30 * 100) + '%', dec() { set(-1); }, inc() { set(1); } };
      }),
      emptyPct: F.num(Math.max(0, 100 - total)), sumColor: total > 100 ? '#FF8A84' : '#9A949E',
      async resetOdds() { if (!(await UI.confirm('Вернуть стандартные шансы рулетки?'))) return; try { const r = await api('/admin/odds', { body: { reset: true } }); d.odds = r.odds; UI.toast('шансы сброшены'); App.schedule(); } catch (e) { UI.err(e); } },
      history() { Mk.history().catch(UI.err); }, resetUser() { Mk.resetUser(); },
    });
  }
}

class DeskSettings extends Screen {
  constructor(p) { super(p); this.state = { saved: 0, hsel: F.msk().getUTCHours() }; }
  async load() {
    const [d, hm] = await Promise.all([api('/admin/settings'), api('/admin/heatmap?days=30'), loadSidebar()]); this.d = d; this.hm = hm; this.reset();
    deskLive(this, async () => {
      const [d, hm] = await Promise.all([api('/admin/settings'), api('/admin/heatmap?days=30'), loadSidebar(true)]);
      this.hm = hm;
      if (!this.dirty()) { this.d = d; this.reset(); }   // есть несохраненные правки — значения формы не трогаем
    });
  }
  dirty() {
    const st = this.state, sn = this.snap;
    if (!st.v || !sn) return false;
    return st.base !== sn.base || JSON.stringify(st.v) !== JSON.stringify(sn.v) || JSON.stringify(st.hours) !== JSON.stringify(sn.hours) || JSON.stringify(st.comps) !== JSON.stringify(sn.comps)
      || !!document.querySelector('.g-sheet') || /^(INPUT|TEXTAREA)$/.test((document.activeElement || {}).tagName || '');
  }
  reset() {
    const d = this.d, v = {};
    Object.keys(CFG_DEF).forEach(k => { if (d.fields[k]) v[k] = CFG_DEF[k].toggle ? String(d.fields[k].value ? 1 : 0) : String(Math.round(d.fields[k].value * 100) / 100).replace('.', ','); });
    this.snap = { v, base: String(d.base).replace('.', ','), hours: d.hours.slice(), comps: d.comps.map(c => c.price != null ? String(c.price).replace('.', ',') : '') };
    Object.assign(this.state, { v: Object.assign({}, v), base: this.snap.base, hours: this.snap.hours.slice(), comps: this.snap.comps.slice() });
  }
  num(s) { return parseFloat(String(s).replace(',', '.').replace(/[^\d.\-]/g, '')); }
  renderVals() {
    if (!this.state.v) this.reset();   // экран открыт из кэша: данные есть, а состояние формы в кэш не попадает
    const self = this, st = this.state, d = this.d, snap = this.snap;
    let changed = 0, bad = 0;
    const fmtN = n => String(n).replace('.', ',').replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
    const groups = Object.keys(CFG_GROUPS).map(g => ({ name: CFG_GROUPS[g], ...wordleGroupExtra(g, d), items: Object.keys(CFG_DEF).filter(k => CFG_DEF[k].g === g && d.fields[k]).map(k => {
      const f = CFG_DEF[k], fv = d.fields[k], raw = st.v[k], ch = raw !== snap.v[k];
      if (ch) changed++;
      if (f.toggle) {
        const on = raw === '1';
        return { title: f.t, hint: on ? 'включена' : 'выключена', hintColor: '#9A949E', isToggle: true, isNum: false, aria: on ? 'true' : 'false', swBg: on ? GRAD : '#3A3540', swKnob: on ? '22px' : '2px', rowBg: ch ? 'rgba(255,140,39,0.07)' : 'transparent',
          toggle() { const nv = Object.assign({}, st.v); nv[k] = on ? '0' : '1'; self.setState({ v: nv, saved: 0 }); } };
      }
      const n = self.num(raw), err = isNaN(n) || n < fv.min || n > fv.max;
      if (err) bad++;
      return { title: f.t, hint: err ? 'допустимо ' + fmtN(fv.min) + ' – ' + fmtN(fv.max) : 'от ' + fmtN(fv.min) + ' до ' + fmtN(fv.max), hintColor: err ? '#FF8A84' : '#6F6A73', isToggle: false, isNum: true, v: raw, u: fv.unit,
        border: err ? '#FF6961' : ch ? 'rgba(255,165,58,0.7)' : 'rgba(255,255,255,0.1)', fg: ch ? '#FFC46B' : '#FFFFFF', rowBg: ch ? 'rgba(255,140,39,0.07)' : 'transparent',
        on(e) { const nv = Object.assign({}, st.v); nv[k] = e.target.value; self.setState({ v: nv, saved: 0 }); } };
    }) }));
    const baseN = this.num(st.base), baseBad = isNaN(baseN) || baseN < 1 || baseN > 100;
    if (st.base !== snap.base) changed++;
    if (baseBad) bad++;
    if (st.hours.some((h, i) => h !== snap.hours[i])) changed++;
    st.comps.forEach((c, i) => { if (c !== snap.comps[i]) { changed++; const n = self.num(c); if (c && (isNaN(n) || n < 0.1 || n > 100)) bad++; } });
    const hours = st.hours.map((v, i) => {
      const on = i === st.hsel;
      return { up: (v > 0 ? Math.min(v, 5) / 5 * 100 : 0) + '%', down: (v < 0 ? Math.min(-v, 5) / 5 * 100 : 0) + '%', d: (i * 0.02) + 's', lbl: i % 3 === 0 ? String(i).padStart(2, '0') : '',
        sel: on ? 'rgba(255,140,39,0.14)' : 'transparent', ring: on ? 'inset 0 0 0 1.5px rgba(255,165,58,0.7)' : 'none', aria: i + ':00, ' + (v > 0 ? '+' : '') + v + ' п.п.', pick() { self.setState({ hsel: i }); } };
    });
    const hv = st.hours[st.hsel];
    const setH = dd => { const h = st.hours.slice(); h[st.hsel] = Math.max(-10, Math.min(10, h[st.hsel] + dd)); self.setState({ hours: h, saved: 0 }); };
    const plural = n => F.plural(n, 'параметр', 'параметра', 'параметров');
    const DAYS_SHORT = ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс'];
    const hmax = Math.max(1, ...this.hm.grid.flat());
    const heat = [{ lbl: '', bg: 'transparent', t: '' }].concat(Array.from({ length: 24 }, (_, h) => ({ lbl: h % 3 ? '' : String(h).padStart(2, '0'), bg: 'transparent', t: '' })));
    this.hm.grid.forEach((row, di) => {
      heat.push({ lbl: DAYS_SHORT[di], bg: 'transparent', t: '' });
      row.forEach((n, h) => heat.push({ lbl: '', bg: n ? 'rgba(255,140,39,' + (0.15 + 0.85 * n / hmax).toFixed(2) + ')' : 'rgba(255,255,255,0.04)',
        t: DAYS_SHORT[di] + ' ' + String(h).padStart(2, '0') + ':00 — ' + n + ' ' + F.plural(n, 'покупка', 'покупки', 'покупок') }));
    });
    return Object.assign(sidebarVals(), {
      base: st.base, onBase(e) { self.setState({ base: e.target.value, saved: 0 }); },
      baseDec() { self.setState({ base: String(Math.round(((isNaN(baseN) ? d.base : baseN) - 0.5) * 2) / 2).replace('.', ','), saved: 0 }); },
      baseInc() { self.setState({ base: String(Math.round(((isNaN(baseN) ? d.base : baseN) + 0.5) * 2) / 2).replace('.', ','), saved: 0 }); },
      baseBorder: baseBad ? '#FF6961' : st.base !== snap.base ? 'rgba(255,165,58,0.8)' : 'rgba(255,165,58,0.35)',
      priceNow: F.num(d.price, 3), cost: F.num(d.cost, 4),
      hours, hourLabel: 'Час ' + String(st.hsel).padStart(2, '0') + ':00', hourVal: (hv > 0 ? '+' : hv < 0 ? '−' : '') + Math.abs(hv) + ' п.п.',
      autoText: d.hours_auto ? 'Авто в 00:00: вкл' : 'Авто в 00:00: выкл', autoColor: d.hours_auto ? '#4CE06A' : '#9A949E',
      async toggleAuto() {
        const on = !d.hours_auto;
        if (on && !(await UI.confirm('Каждую ночь в 00:00 по москве расписание наценки по часам будет пересчитываться по покупкам за 30 дней (если их не меньше 100). Ручные правки расписания перезапишутся. Включить?'))) return;
        try { await api('/admin/settings', { body: { hours_auto: on } }); d.hours_auto = on; UI.toast(on ? 'автонастройка включена' : 'автонастройка выключена'); App.schedule(); } catch (er) { UI.err(er); }
      },
      async suggestHours() {
        let r; try { r = await api('/admin/hours_suggest'); } catch (e) { return UI.err(e); }
        if (!r.enough) return UI.toast('мало данных: ' + r.total + ' покупок за 30 дней, нужно ' + r.need, 'err');
        if (!r.changed) return UI.toast('расписание уже совпадает со статистикой');
        self.setState({ hours: r.hours.slice(), saved: 0 });   // только в черновик: проверьте и нажмите «сохранить»
        UI.toast('предложено по ' + r.total + ' покупкам: изменится ' + r.changed + ' ' + F.plural(r.changed, 'час', 'часа', 'часов') + ' — проверьте и сохраните');
      },
      hDec() { setH(-1); }, hInc() { setH(1); }, resetHours() { self.setState({ hours: d.hours_default.slice(), saved: 0 }); },
      comps: d.comps.map((c, i) => ({ name: c.name + (c.src === 'авто' ? ' · авто' : ''), v: st.comps[i], on(e) { const cc = st.comps.slice(); cc[i] = e.target.value; self.setState({ comps: cc, saved: 0 }); } })),
      heat, heatTotal: this.hm.total,
      groups, methods: d.methods.map(m => ({ name: m[0], via: m[1], state: m[2] ? 'подключено' : 'не подключено', bg: m[2] ? 'rgba(50,215,75,0.14)' : 'rgba(142,142,147,0.14)', fg: m[2] ? '#4CE06A' : '#9A949E' })),
      pauseText: d.paused ? 'активна' : 'не активна', pauseColor: d.paused ? '#FF8A84' : '#4CE06A',
      dirty: changed > 0, dirtyText: 'Изменено ' + changed + ' ' + plural(changed) + (bad ? ' · есть ошибки' : ''), saveOp: bad ? '0.45' : '1',
      revert() { self.reset(); self.setState({ saved: 0 }); },
      async save() {
        if (bad) return;
        const payload = { cfg: {} };
        Object.keys(st.v).forEach(k => { if (st.v[k] !== snap.v[k]) payload.cfg[k] = String(st.v[k]).replace(',', '.').replace(/\s/g, ''); });
        if (st.base !== snap.base) payload.base = String(st.base).replace(',', '.');
        if (st.hours.some((h, i) => h !== snap.hours[i])) payload.hours = st.hours;
        const comps = {}; st.comps.forEach((c, i) => { if (c !== snap.comps[i] && c) comps[d.comps[i].name] = String(c).replace(',', '.'); });
        if (Object.keys(comps).length) payload.comps = comps;
        try {
          const r = await api('/admin/settings', { body: payload });
          if (r.errors && r.errors.length) UI.toast(r.errors[0], 'err');
          self.d = await api('/admin/settings'); self.reset();
          const id = Date.now(); self.setState({ saved: id }); self.later(2200, () => { if (self.state.saved === id) self.setState({ saved: 0 }); });
        } catch (e) { UI.err(e); }
      },
      saved: !!st.saved && changed === 0,
    });
  }
}

const HEALTH_FG = { ok: '#9A949E', warn: '#FFB340', fail: '#FF8A84', none: '#9A949E' };
const CMP_PERIODS = [1, 3, 7, 30, 90];
const cmpPeriodLabel = v => v === 1 ? 'сегодня' : v + ' ' + F.plural(v, 'день', 'дня', 'дней');
function cmpStepPath(pts, X, Y) {
  if (!pts.length) return '';
  let d = '';
  pts.forEach((p, i) => { const x = X(p.ts).toFixed(2), y = Y(p.price).toFixed(2); d += i ? ' H' + x + ' V' + y : 'M' + x + ' ' + y; });
  return d + ' H100';
}
function cmpLag(sec) { const m = Math.max(1, Math.round(sec / 60)); return m < 60 ? m + ' мин' : Math.round(m / 60) + ' ч'; }

class DeskCompetitors extends Screen {
  constructor(p) { super(p); this.state = { days: 30, busy: false, hts: null }; }
  async load() {
    const [d] = await Promise.all([api('/admin/competitors?days=' + this.state.days), loadSidebar()]);
    this.d = d;
    deskLive(this, async () => {
      const days = this.state.days;
      const [d] = await Promise.all([api('/admin/competitors?days=' + days), loadSidebar(true)]);
      if (days === this.state.days && !this.state.busy) this.d = d;
    });
  }
  async pick(days) {
    if (days === this.state.days) return;
    this.setState({ days, busy: true });
    try { this.d = await api('/admin/competitors?days=' + days); } catch (e) { UI.err(e); }
    this.setState({ busy: false });
  }
  renderVals() {
    const self = this, st = this.state;
    const d = this.d || { bots: [], ours: [], our_changes: 0, since: 0, now: 0, window_h: 6 };
    const span = Math.max(1, d.now - d.since);
    const X = ts => Math.max(0, Math.min(100, (ts - d.since) / span * 100));
    const ourNowP = d.ours.length ? d.ours[d.ours.length - 1].price : null;
    const ourMarks = d.ours.filter(p => p.ts > d.since);
    const bots = d.bots.map(b => {
      const bp = b.points, all = bp.concat(d.ours).map(p => p.price);
      const lo = all.length ? Math.min(...all) : 0, hi = all.length ? Math.max(...all) : 0;
      const Y = p => hi > lo ? 92 - (p - lo) / (hi - lo) * 84 : 50;
      const last = b.last;
      const cmp = last != null && ourNowP != null
        ? (last < ourNowP ? 'дешевле нас на ' + F.num(ourNowP - last, 2) + ' ₽' : last > ourNowP ? 'дороже нас на ' + F.num(last - ourNowP, 2) + ' ₽' : 'цена как у нас') : '';
      const om = d.our_changes;
      let note = om ? 'реакций на наши изменения: ' + b.reacted + ' из ' + om : 'наших изменений цены за период не было';
      if (om && b.avg_lag != null) note += ', обычно через ' + cmpLag(b.avg_lag);
      const hts = st.hts, hover = hts != null && d.since > 0;
      const frac = hover ? Math.max(0, Math.min(1, (hts - d.since) / span)) : 0;
      const at = pts => { let r = null; for (const p of pts) { if (p.ts <= hts) r = p; else break; } return r; };
      const botAt = hover ? at(bp) : null, ourAt = hover ? at(d.ours) : null;
      const diff = botAt && ourAt ? (botAt.price < ourAt.price ? 'дешевле нас на ' + F.num(ourAt.price - botAt.price, 2) + ' ₽'
        : botAt.price > ourAt.price ? 'дороже нас на ' + F.num(botAt.price - ourAt.price, 2) + ' ₽' : 'цена как у нас') : '';
      return {
        handle: b.handle, last: last != null ? F.num(last, 2) + ' ₽' : '—', cmp,
        cmpFg: last != null && ourNowP != null && last < ourNowP ? '#FF8A84' : '#4CE06A',
        dBot: cmpStepPath(bp, X, Y), dOurs: cmpStepPath(d.ours, X, Y),
        marks: ourMarks.map(p => ({ x: X(p.ts).toFixed(2) + '%', tip: F.time(p.ts) + ' · мы: ' + F.num(p.price, 2) + ' ₽' })),
        dots: bp.filter(p => p.ts > d.since).map(p => ({ x: X(p.ts).toFixed(2) + '%', y: Y(p.price).toFixed(2) + '%', tip: F.time(p.ts) + ' · ' + F.num(p.price, 2) + ' ₽' })),
        hv: hover, hvX: (frac * 100).toFixed(2) + '%', hvSide: frac > 0.5 ? 'right' : 'left', hvOff: (frac > 0.5 ? 100 - frac * 100 : frac * 100).toFixed(2) + '%',
        hvTime: hover ? F.time(hts) : '', hvBot: botAt ? F.num(botAt.price, 2) + ' ₽' : 'нет данных', hvOur: ourAt ? F.num(ourAt.price, 2) + ' ₽' : 'нет данных', hvDiff: diff,
        hvHasBot: !!botAt, hvBotY: botAt ? Y(botAt.price).toFixed(2) + '%' : '0%', hvHasOur: !!ourAt, hvOurY: ourAt ? Y(ourAt.price).toFixed(2) + '%' : '0%',
        move(e) {
          if (!d.since) return;
          const r = e.currentTarget.getBoundingClientRect();
          const f = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
          const t = d.since + f * span;
          if (self.state.hts == null || Math.abs(t - self.state.hts) > span / 300) self.setState({ hts: t });
        },
        leave() { if (self.state.hts != null) self.setState({ hts: null }); },
        note, changesTxt: 'сам сменил цену ' + b.changes + ' ' + F.plural(b.changes, 'раз', 'раза', 'раз') + ' за период',
      };
    });
    return Object.assign(sidebarVals(), {
      periods: CMP_PERIODS.map(v => { const on = v === st.days; return { label: cmpPeriodLabel(v), bg: on ? GRAD : '#1D1A21', fg: on ? '#1A0E00' : '#FFFFFF', pick() { self.pick(v); } }; }),
      bots, noData: d.bots.every(b => !b.points.length),
      ourNow: ourNowP != null ? F.num(ourNowP, 2) + ' ₽' : '—', ourChanges: F.int(d.our_changes),
      rangeTxt: d.since ? 'с ' + F.dm(d.since) + ' по ' + F.dm(d.now) : '', windowH: String(d.window_h),
    });
  }
}

const TK_SEEN_KEY = 'desk_ticket_seen';
let tkSeenMem = null, tkTimer = null;
function tkSeen() { try { const v = localStorage.getItem(TK_SEEN_KEY); return v === null ? tkSeenMem : Number(v); } catch (e) { return tkSeenMem; } }
function tkSetSeen(v) { tkSeenMem = v; try { localStorage.setItem(TK_SEEN_KEY, String(v)); } catch (e) { } }
function notifySupported() { return 'Notification' in window; }
async function ticketAlertsCheck() {
  let s;
  try { s = await api('/admin/tickets/state'); } catch (e) { return; }
  const seen = tkSeen();
  if (seen == null) { tkSetSeen(s.max_id); return; }
  if (s.max_id <= seen) return;
  tkSetSeen(s.max_id);
  const t = s.latest;
  if (!t || !notifySupported() || Notification.permission !== 'granted') return;
  try {
    const n = new Notification('новое обращение · ' + t.label, { body: t.text || 'без текста', tag: 'ticket-' + t.id });
    n.onclick = () => { window.focus(); App.go('desk/Support', { sel: t.id }); n.close(); };
  } catch (e) { }
}
function startTicketAlerts() {
  if (tkTimer) return;
  ticketAlertsCheck();
  tkTimer = setInterval(ticketAlertsCheck, 20000);
}
async function ticketNotifyAsk() {
  if (!notifySupported()) { UI.toast('браузер не поддерживает уведомления', 'err'); return; }
  try {
    const p = await Notification.requestPermission();
    if (p === 'granted') UI.toast('уведомления включены');
    else if (p === 'denied') UI.toast('уведомления запрещены в настройках браузера', 'err');
  } catch (e) { UI.err(e); }
  App.schedule();
}

class DeskSupport extends Screen {
  constructor(p) { super(p); this.state = { f: 'open', sel: p.sel ? Number(p.sel) : null }; this.cards = {}; }
  async load() {
    const [r] = await Promise.all([api('/admin/tickets'), loadSidebar()]);
    this.d = r;
    if (this.state.sel == null && r.rows[0]) this.state.sel = r.rows[0].id;
    if (this.state.sel != null) this.fetchCard(this.state.sel, true);
    if (!this.polling) { this.polling = true; this.every(4000, () => this.refresh()); }
  }
  async refresh() {
    try {
      this.d = await api('/admin/tickets');
      if (this.state.sel != null) await this.fetchCard(this.state.sel, true);
      this.setState({});
    } catch (e) { }
  }
  async fetchCard(id, force) {
    if (!id || (this.cards[id] && !force)) return;
    try { this.cards[id] = await api('/admin/tickets/' + id); App.schedule(); } catch (e) { }
  }
  pickF(f) { this.setState({ f }); }
  afterRender() {
    const box = document.querySelector('[data-chat]');
    if (!box) return;
    const c = this.state.sel != null ? this.cards[this.state.sel] : null;
    const key = this.state.sel + ':' + (c ? c.messages.length : 0);
    if (key === this._chatKey) return;
    this._chatKey = key;
    box.scrollTop = box.scrollHeight;
  }
  onReplyDraft(e) { this.state.draft = e.target.value; }
  onReplyKey(e) {
    const ev = e.nativeEvent;
    if (e.key !== 'Enter' || ev.shiftKey || ev.isComposing) return;
    e.preventDefault();
    this.sendReply();
  }
  async sendReply() {
    const id = this.state.sel, text = (this.state.draft || '').trim();
    if (!id || this.state.sending) return;
    if (!text) return UI.toast('напишите ответ', 'err');
    this.state.sending = true;
    try {
      await api('/admin/tickets/' + id + '/reply', { body: { text } });
      this.clearReply();
    } catch (e) {
      UI.err(e);
      if (/сохранено/.test(e.message)) this.clearReply();
    }
    this.state.sending = false;
    await this.fetchCard(id, true);
    this.setState({});
  }
  clearReply() {
    this.state.draft = '';
    const ta = document.querySelector('[data-desk-reply]');
    if (ta) ta.value = '';
  }
  async closeSel() {
    const id = this.state.sel;
    if (!id) return;
    if (!(await UI.confirm('закрыть обращение? топик в группе удалится, клиент получит уведомление'))) return;
    try { await api('/admin/tickets/' + id + '/close', { method: 'POST' }); UI.toast('обращение закрыто'); await this.load(); } catch (e) { UI.err(e); }
  }
  renderVals() {
    const self = this, st = this.state, d = this.d || { rows: [] };
    const openN = d.rows.filter(t => t.status === 'open').length;
    const list = d.rows.filter(t => st.f === 'all' || t.status === 'open');
    const rows = list.map(t => {
      const on = t.id === st.sel, open = t.status === 'open';
      const tag = !open ? ['закрыто', '#6F6A73'] : t.last_side === 'user' ? ['ждёт ответа', '#FFB340'] : ['ждём клиента', '#9A949E'];
      const txt = (t.last_text || 'нет сообщений').replace(/\s+/g, ' ');
      return { id: t.id, label: t.label, when: F.ago(t.last), preview: txt.length > 70 ? txt.slice(0, 70) + '…' : txt, tag: tag[0], tagFg: tag[1],
        selBg: on ? 'rgba(255,140,39,0.08)' : '#141217', selShadow: on ? 'inset 3px 0 0 #FF8C27' : 'none',
        pick() { self.setState({ sel: t.id }); self.fetchCard(t.id, true); } };
    });
    const c = st.sel != null ? this.cards[st.sel] : null;
    const msgs = c ? c.messages.map(m => {
      const user = m.side === 'user';
      return { justify: user ? 'flex-start' : 'flex-end', bg: user ? '#1D1A21' : GRAD, fg: user ? '#E6E1EA' : '#1A0E00',
        who: user ? 'клиент' : 'поддержка', time: F.time(m.ts), text: m.text };
    }) : [];
    const perm = notifySupported() ? Notification.permission : 'unsupported';
    const F_ = [['open', 'открытые · ' + F.int(openN)], ['all', 'все · ' + F.int(d.rows.length)]];
    return Object.assign(sidebarVals(), {
      chips: F_.map(([k, l]) => { const on = k === st.f; return { label: l, bg: on ? GRAD : '#141217', fg: on ? '#1A0E00' : '#FFFFFF', pick() { self.pickF(k); } }; }),
      rows, hasRows: rows.length > 0, noRows: rows.length === 0,
      hasSel: !!c, noSel: !c,
      sLabel: c ? c.label : '', sId: c ? 'id ' + c.id : '', sCreated: c ? 'создано ' + F.date(c.created) : '',
      sStatus: c ? (c.status === 'open' ? 'открыто' : 'закрыто') : '', sStFg: c && c.status === 'open' ? '#4CE06A' : '#9A949E',
      sStBg: c && c.status === 'open' ? 'rgba(50,215,75,0.14)' : 'rgba(142,142,147,0.12)',
      canClose: !!c && c.status === 'open', canReply: !!c && c.status === 'open', msgs, hasMsgs: msgs.length > 0, noMsgs: msgs.length === 0,
      replySend() { self.sendReply(); }, onReplyDraft(e) { self.onReplyDraft(e); }, onReplyKey(e) { self.onReplyKey(e); },
      askNotify: perm === 'default', notifyOn: perm === 'granted', notifyBlocked: perm === 'denied', notifyNA: perm === 'unsupported',
      notifyAsk() { ticketNotifyAsk(); }, closeSel() { self.closeSel(); },
    });
  }
}

class DeskPlus extends Screen {
  constructor(p) { super(p); this.state = { f: 'active', q: '', page: 1 }; }
  url(st) { st = st || this.state; return '/admin/plus?f=' + st.f + '&q=' + encodeURIComponent(String(st.q).trim()) + '&page=' + st.page; }
  async load() {
    const [d] = await Promise.all([api(this.url()), loadSidebar()]);
    this.d = d; this.state.page = d.page;
    deskLive(this, async () => { const st0 = Object.assign({}, this.state); const d = await api(this.url(st0)); if (st0.page === this.state.page && st0.q === this.state.q && st0.f === this.state.f) this.d = d; });
  }
  async go(patch) {
    const next = Object.assign({}, this.state, patch);
    try { const d = await api(this.url(next)); if (!this.alive) return; this.d = d; this.setState(Object.assign(patch, { page: d.page })); } catch (e) { UI.err(e); }
  }
  search(el) { clearTimeout(this.qt); this.qt = setTimeout(() => { const q = el.value.trim(); if (q !== String(this.state.q).trim()) this.go({ q, page: 1 }); }, 350); }
  renderVals() {
    const self = this, st = this.state, d = this.d, s = d.stats;
    return Object.assign(sidebarVals(), {
      tiles: plusTiles(s), days: plusDays(s), daysSum: F.money0(s.days14.reduce((a, x) => a + x.sum, 0)) + ' ₽ за 14 дн.',
      chips: plusChips(self, d, st), q: st.q, onQ(e) { self.search(e.target); },
      rows: plusRows(d, r => App.go('desk/Clients', { sel: r.id })), empty: !d.rows.length,
    }, pagerVals(d.page, d.pages, d.found, d.per, n => self.go({ page: n })));
  }
}

class DeskPartners extends Screen {
  constructor(p) { super(p); this.state = { f: 'all', q: '' }; }
  async load() {
    const [d] = await Promise.all([api('/admin/partners'), loadSidebar()]); this.d = d;
    deskLive(this, async () => { const [d] = await Promise.all([api('/admin/partners'), loadSidebar(true)]); if (!document.querySelector('.g-sheet')) this.d = d; });
  }
  async reload() { try { const d = await api('/admin/partners'); if (!this.alive) return; this.d = d; this.setState({}); } catch (e) { UI.err(e); } }
  renderVals() { return Object.assign(sidebarVals(), partnerVals(this, b => App.go('desk/Clients', { f: 'partners', sel: b.owner }))); }
}

class DeskAudit extends Screen {
  constructor(p) { super(p); this.state = { q: '', actor: 0, page: 1 }; this.t = { team: [], roles: [] }; }
  url(st) { st = st || this.state; return '/admin/audit?q=' + encodeURIComponent(String(st.q).trim()) + '&actor=' + st.actor + '&page=' + st.page; }
  async load() {
    const [d, t] = await Promise.all([api(this.url()), can('roles') ? api('/admin/team') : null, loadSidebar()]);
    this.d = d; if (t) this.t = t; this.state.page = d.page;
    deskLive(this, async () => { const st0 = Object.assign({}, this.state); const d = await api(this.url(st0)); if (st0.page === this.state.page && st0.q === this.state.q && st0.actor === this.state.actor) this.d = d; });
  }
  async go(patch) {
    const next = Object.assign({}, this.state, patch);
    try { const d = await api(this.url(next)); if (!this.alive) return; this.d = d; this.setState(Object.assign(patch, { page: d.page })); } catch (e) { UI.err(e); }
  }
  search(el) { clearTimeout(this.qt); this.qt = setTimeout(() => { const q = el.value.trim(); if (q !== String(this.state.q).trim()) this.go({ q, page: 1 }); }, 350); }
  renderVals() {
    const self = this, st = this.state, d = this.d, t = this.t;
    const who = [{ id: 0, label: 'Все' }].concat(t.team.slice(0, 8).map(m => ({ id: m.id, label: m.name })));
    return Object.assign(sidebarVals(), {
      headLine: F.int(d.found) + ' ' + F.plural(d.found, 'запись', 'записи', 'записей') + ' · обновляется само',
      q: st.q, onQ(e) { self.search(e.target); },
      who: who.map(w => ({ label: w.label, bg: w.id === st.actor ? GRAD : '#141217', fg: w.id === st.actor ? '#1A0E00' : '#FFFFFF', pick() { self.go({ actor: w.id, page: 1 }); } })),
      rows: d.rows.map(e => ({ when: F.time(e.ts), who: e.name, role: e.role_name || 'клиент', src: e.src, action: e.action, hasTarget: !!e.target, target: e.target,
        hasDetails: !!e.details, details: e.details, fg: AUDIT_FG(e.result), result: e.result === 'ok' ? 'ок' : e.result })),
      empty: !d.rows.length,
      team: t.team.map(m => ({ name: m.name, initial: F.initial(m.name), role: m.role_name, bg: m.role === 'owner' ? GRAD : avatarBg(m.id), open() { if (!m.locked) App.go('desk/Clients', { sel: m.id }); } })),
      roles: t.roles.map(r => ({ name: r.name, desc: r.desc })),
    }, pagerVals(d.page, d.pages, d.found, d.per, n => self.go({ page: n })));
  }
}
