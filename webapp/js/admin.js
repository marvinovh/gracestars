/* админка (мобильная, в мини-аппе) */
'use strict';

const ORDER_ST = {
  completed: { label: 'Выдан', color: '#32D74B', tint: 'rgba(50,215,75,0.14)', glow: 'rgba(50,215,75,0.22)' },
  fulfilling: { label: 'Выдача', color: '#FF9F0A', tint: 'rgba(255,159,10,0.16)', glow: 'rgba(255,159,10,0.2)' },
  paid: { label: 'Оплачен', color: '#FFA53A', tint: 'rgba(77,163,255,0.16)', glow: 'rgba(255,165,58,0.2)' },
  pending: { label: 'Ждёт оплаты', color: '#AEAEB2', tint: 'rgba(174,174,178,0.14)', glow: 'rgba(174,174,178,0.14)' },
  failed: { label: 'Ошибка', color: '#FF6961', tint: 'rgba(255,105,97,0.16)', glow: 'rgba(255,69,58,0.2)' },
  canceled: { label: 'Отменён', color: '#9A949E', tint: 'rgba(142,142,147,0.12)', glow: 'rgba(142,142,147,0.12)' },
};
const ORDER_GROUPS = [
  { key: 'all', label: 'Все', match: null },
  { key: 'failed', label: 'Проблемные', match: ['failed'] },
  { key: 'work', label: 'В работе', match: ['paid', 'fulfilling', 'pending'] },
  { key: 'completed', label: 'Выданы', match: ['completed'] },
  { key: 'canceled', label: 'Отменены', match: ['canceled'] },
];
const FUNNEL_NAMES = ['Запустили бота', 'Открыли «купить звёзды»', 'Выбрали количество', 'Выбрали получателя', 'Выбрали способ оплаты', 'Создали счёт', 'Оплатили', 'Получили звёзды'];
const GRAD = 'linear-gradient(135deg, #FF8C27, #FCB825)';

function orderTitle(o) {
  if (o.kind === 'topup') return 'Пополнение баланса';
  const to = !o.to || o.to === '—' ? '' : (String(o.to).toLowerCase() === String(o.user).toLowerCase() ? 'себе' : o.to);
  return (o.kind === 'premium' ? o.item : o.item) + (to ? ' → ' + to : '');
}
function smoothPath(pts) {
  if (pts.length < 2) return '';
  let d = 'M' + pts[0][0].toFixed(1) + ' ' + pts[0][1].toFixed(1);
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
    const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6], c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    d += ' C' + c1[0].toFixed(1) + ' ' + c1[1].toFixed(1) + ' ' + c2[0].toFixed(1) + ' ' + c2[1].toFixed(1) + ' ' + p2[0].toFixed(1) + ' ' + p2[1].toFixed(1);
  }
  return d;
}
function bigRub(v) {
  v = Number(v) || 0;
  if (Math.abs(v) >= 1e6) return F.num(v / 1e6, 2).replace(/,?0+$/, '') + ' млн ₽';
  return F.money0(v) + ' ₽';
}
async function fundBot() {
  const v = await UI.sheet({ title: 'Пополнить баланс бота ★', text: 'Звёзды на балансе бота нужны для подарков (мишка за первую покупку). Откроется счёт в Telegram Stars.', fields: [{ label: 'Сколько звёзд', numeric: true, value: '100', ph: 'от 1 до 10 000' }], action: 'Выставить счёт' });
  if (!v) return;
  try {
    const r = await api('/admin/fund', { body: { amount: v[0] } });
    if (IN_TG && TG.openInvoice) TG.openInvoice(r.link, s => { if (s === 'paid') UI.toast('баланс бота пополнен'); });
    else UI.open(r.link);
  } catch (e) { UI.err(e); }
}

/* здоровье интеграций: цвета состояний и итог для шапки блока (мини-апп и десктоп) */
const HSTATE = { ok: '#32D74B', warn: '#FFB340', fail: '#FF453A', none: '#6F6A73' };
function healthSummary(items) {
  const bad = items.filter(i => i.state === 'fail').length, warn = items.filter(i => i.state === 'warn').length;
  if (bad) return { fg: '#FF8A84', text: bad + ' ' + F.plural(bad, 'сбой', 'сбоя', 'сбоев') };
  if (warn) return { fg: '#FFB340', text: warn + ' под вопросом' };
  return { fg: '#4CE06A', text: 'всё в порядке' };
}

class AdminHome extends Screen {
  async load() { this.d = await api('/admin/summary?p=7'); this.every(60000, async () => { try { this.d = await api('/admin/summary?p=7'); App.schedule(); } catch (e) { } }); }
  renderVals() {
    const d = this.d, per = d.period;
    const vals = per.prof.length ? per.prof : [0];
    const max = Math.max(1, ...vals), n = vals.length;
    const pts = vals.map((v, i) => [n > 1 ? i / (n - 1) * 350 : 0, 70 - Math.max(0, v) / max * 58]);
    const line = smoothPath(pts.length > 1 ? pts : [[0, 62], [350, 62]]);
    const tot = Math.max(0.0001, Math.abs(d.base) + Math.abs(d.hour) + Math.abs(d.surge));
    const prob = d.problems.length;
    const H = d.health || { items: [], errors: [], errors_24h: 0 }, hs = healthSummary(H.items);
    const runColor = d.runway == null ? '#9A949E' : d.runway < 3 ? '#FF8A84' : d.runway < 10 ? '#FFB340' : '#4CE06A';
    return {
      salesBg: d.paused ? 'rgba(255,105,97,0.14)' : 'rgba(50,215,75,0.14)', salesFg: d.paused ? '#FF8A84' : '#4CE06A', salesDot: d.paused ? '#FF453A' : '#32D74B', salesText: d.paused ? 'Продажи на паузе' : 'Продажи идут',
      profitToday: F.money0(d.profit_today), profitAll: F.money0(d.profit_all), lineD: line, areaD: line + ' L350 80 L0 80 Z',
      funnelSub: 'старт → оплата ' + F.num(d.funnel7, 1).replace(/,0$/, '') + '%', delSub: d.median24 != null ? 'медиана ' + F.sec(d.median24) : 'выдач за сутки нет',
      probOk: !prob, probBad: !!prob, probBg: prob ? 'rgba(255,105,97,0.08)' : 'rgba(50,215,75,0.08)', probBorder: prob ? 'rgba(255,105,97,0.35)' : 'rgba(50,215,75,0.35)', probFg: prob ? '#FF8A84' : '#4CE06A', probHref: prob ? 'Order.dc.html?id=' + d.problems[0].id : 'Orders.dc.html?f=failed', probSub: prob ? prob + ' ' + F.plural(prob, 'не выдан', 'не выданы', 'не выданы') : 'всё выдано',
      users: F.int(d.users), turnover: bigRub(d.turnover), stars: F.int(d.stars_total), orders: F.int(d.orders_total), balances: F.money0(d.balances),
      subPct: Math.round(d.sub_pct) + '%', subN: F.int(d.sub_passed) + ' из ' + F.int(d.sub_total),
      price: F.num(d.price, 4), markup: F.num(d.markup),
      fb: (Math.abs(d.base) / tot * 100).toFixed(2), fh: (Math.abs(d.hour) / tot * 100).toFixed(2), fs: (Math.abs(d.surge) / tot * 100).toFixed(2),
      chBase: 'база ' + F.num(d.base) + '%', chHour: 'по часам ' + (d.hour > 0 ? '+' : '') + d.hour, chSurge: 'всплеск ' + (d.surge > 0 ? '+' : '') + d.surge,
      chComp: 'конкуренты ' + (d.comp > 0 ? '+' : '') + F.num(d.comp), newbieText: 'Новичкам (0 заказов) всегда фиксированная ' + F.num(d.newbie) + '%',
      cost: F.num(d.cost, 4), frag: F.num(d.frag_total, 4) + ' TON' + (d.frag_comm ? ' + ' + F.num(d.frag_comm) + '%' : ''), tonRub: F.num(d.ton_rub, 2),
      wallet: F.num(d.wallet, 1), approx: F.int(d.approx), runway: d.runway == null ? 'нет продаж' : '~' + Math.round(d.runway) + ' ' + F.plural(Math.round(d.runway), 'день', 'дня', 'дней'),
      runColor, walletPct: Math.min(100, d.runway == null ? 100 : d.runway / 30 * 100).toFixed(0) + '%', fund: fundBot,
      health: H.items.map(i => ({ label: i.label, text: i.text, dot: HSTATE[i.state] || HSTATE.none })),
      healthSum: hs.text, healthFg: hs.fg, hasErrs: H.errors.length > 0, errors24: H.errors_24h,
      errors: H.errors.map(e => ({ text: e.text, when: F.ago(e.ts) })),
    };
  }
}

class AdminFunnel extends Screen {
  constructor(p) { super(p); this.state = { p: 't', v: 'all' }; }
  url() { return '/admin/funnel?p=' + this.state.p + '&v=' + this.state.v; }
  async load() { this.d = await api(this.url()); }
  async pick(k) { this.setState({ p: k }); try { this.d = await api(this.url()); App.schedule(); } catch (e) { UI.err(e); } }
  async pickV(v) { this.setState({ v }); try { this.d = await api(this.url()); App.schedule(); } catch (e) { UI.err(e); } }
  renderVals() {
    const self = this, d = this.d, c = d.counts, top = Math.max(1, c[0]);
    let worst = null;
    const names = FUNNEL_NAMES.slice(); if (this.state.v === 'miniapp') names[0] = 'Открыли мини-апп';
    const steps = names.map((name, i) => {
      if (i > 0 && c[i - 1] > 0) { const r = c[i] / c[i - 1]; if (!worst || r < worst.r) worst = { r, from: names[i - 1], to: name, lost: c[i - 1] - c[i], i }; }
      return { name, n: F.int(c[i]), conv: i === 0 ? '' : (c[i - 1] ? Math.round(c[i] / c[i - 1] * 100) + '%' : '—'), w: Math.max(2, c[i] / top * 100) + '%', delay: (i * 0.07) + 's' };
    });
    steps.forEach((s, i) => {
      const isW = worst && i === worst.i;
      s.bar = isW ? 'linear-gradient(90deg, #FF453A, #FF8A84)' : 'linear-gradient(90deg, #FF8C27, #FCB825)';
      s.convColor = isW ? '#FF8A84' : '#9A949E'; s.labelColor = isW ? '#FF8A84' : '#E7E2E9';
    });
    const labels = { t: 'Сегодня', '7': '7 дней', '30': '30 дней', a: 'Всё время' };
    const on = d.nudges_on;
    const abLines = abTestLines(d.ab_test);
    const nn = ['Брошенная покупка', 'Истёкший счёт', 'Не открывшим бота'];
    return {
      periods: ['t', '7', '30', 'a'].map(k => ({ label: labels[k], bg: k === self.state.p ? GRAD : 'transparent', fg: k === self.state.p ? '#1A0E00' : '#C9C3CC', pick() { UI.haptic('select'); self.pick(k); } })),
      vias: [['all', 'Всё'], ['bot', 'Бот'], ['miniapp', 'Мини-апп']].map(([k, l]) => ({ label: l, bg: k === self.state.v ? 'rgba(255,140,39,0.18)' : 'transparent', fg: k === self.state.v ? '#FFC46B' : '#9A949E', pick() { UI.haptic('select'); self.pickV(k); } })),
      steps, conv: c[0] ? (c[6] / c[0] * 100).toFixed(1).replace('.', ',') + '%' : '—', repeat: F.int(d.repeat),
      worstFrom: worst ? worst.from : '—', worstTo: worst ? worst.to : '—', worstLost: worst ? F.int(worst.lost) : '0', worstConv: worst ? Math.round(worst.r * 100) + '%' : '—',
      subGate: F.int(d.sub_gate), subPass: F.int(d.sub_pass), subConv: d.sub_gate ? Math.round(d.sub_pass / d.sub_gate * 100) + '%' : '—',
      nudges: d.nudges.map((x, i) => ({ name: nn[i], sent: F.int(x[0]), paid: F.int(x[1]) })),
      sources: d.sources.map(s => ({ src: s.src, came: F.int(s.came), bought: F.int(s.bought), pct: s.came ? Math.round(s.bought / s.came * 100) + '%' : '0%', rev: F.money0(s.rev) })),
      abShow: abLines.length > 0, abTitle: 'тест наценки новичков', abLines: abLines.map(t => ({ t })),
      nudgeBg: on ? GRAD : '#3A3540', nudgeKnob: on ? '22px' : '2px', nudgeAria: on ? 'true' : 'false',
      async toggleNudge() { UI.haptic('select'); d.nudges_on = !on; App.schedule(); try { const r = await api('/admin/funnel/nudges', { method: 'POST' }); d.nudges_on = r.nudges_on; App.schedule(); } catch (e) { UI.err(e); } },
    };
  }
}

class AdminDelivery extends Screen {
  constructor(p) { super(p); this.state = { p: '24' }; }
  async load() { this.d = await api('/admin/delivery?p=' + this.state.p); }
  async pick(k) { this.setState({ p: k }); try { this.d = await api('/admin/delivery?p=' + k); App.schedule(); } catch (e) { UI.err(e); } }
  renderVals() {
    const self = this, d = this.d, n = d.n || 0;
    const pct = x => n ? Math.round(x / n * 100) : 0;
    const L = { '24': '24 часа', '7': '7 дней', '30': '30 дней' };
    const share = n ? d.fast / n : 0;
    return {
      periods: ['24', '7', '30'].map(k => ({ label: L[k], bg: k === self.state.p ? GRAD : 'transparent', fg: k === self.state.p ? '#1A0E00' : '#C9C3CC', pick() { UI.haptic('select'); self.pick(k); } })),
      dash: (301.6 * (1 - share)).toFixed(1), median: d.median != null ? F.sec(d.median) : '—', avg: F.sec(d.avg), p95: F.sec(d.p95), max: F.sec(d.max), n: F.int(n),
      fastT: d.fast + ' · ' + pct(d.fast) + '%', fastW: pct(d.fast) + '%', midT: d.mid + ' · ' + pct(d.mid) + '%', midW: pct(d.mid) + '%', slowT: d.slow + ' · ' + pct(d.slow) + '%', slowW: pct(d.slow) + '%',
      attempts: F.int(d.attempts), okPct: d.attempts ? Math.round(d.oks / d.attempts * 100) + '%' : '—', fails: F.int(d.fails),
      fstat: d.f_avg != null ? 'ср. ' + F.num(d.f_avg, 1) + ' с · мед. ' + F.num(d.f_med, 1) + ' с · 95% ' + F.num(d.f_p95, 1) + ' с' : 'нет данных',
      kinds: Object.keys(d.kinds).map(k => k + ' — ' + d.kinds[k]), noKinds: !Object.keys(d.kinds).length,
      problems: d.problems, probHref: d.problems ? 'Orders.dc.html?f=failed' : 'Orders.dc.html',
      ...(prob => ({ probOk: !prob, probBad: !!prob, probBg: prob ? 'rgba(255,105,97,0.08)' : 'rgba(50,215,75,0.08)', probBorder: prob ? 'rgba(255,105,97,0.35)' : 'rgba(50,215,75,0.35)', probFg: prob ? '#FF8A84' : '#4CE06A', probText: prob ? 'Проблемных заказов сейчас: ' + prob : 'Проблемных заказов нет — всё выдано' }))(d.problems || 0),
    };
  }
}

class AdminOrders extends Screen {
  constructor(p) { super(p); this.state = { filter: p.f || 'all', q: p.uid ? String(p.uid) : '' }; }
  async load() { this.rows = (await api('/admin/orders')).rows; }
  renderVals() {
    const self = this, f = this.state.filter, q = String(this.state.q).toLowerCase().replace('#', '').trim();
    const data = this.rows.filter(o => !q || (String(o.id) + ' ' + o.user + ' ' + o.to + ' ' + o.pid + ' ' + o.uid).toLowerCase().indexOf(q) >= 0);
    const fcount = data.filter(dd => dd.st === 'failed').length;
    const chips = ORDER_GROUPS.map(g => {
      const on = g.key === f;
      return { label: g.label, count: String(data.filter(dd => !g.match || g.match.indexOf(dd.st) >= 0).length), bg: on ? GRAD : g.key === 'failed' ? (fcount ? 'rgba(255,105,97,0.12)' : 'rgba(50,215,75,0.10)') : '#141217', fg: on ? '#1A0E00' : g.key === 'failed' ? (fcount ? '#FF8A84' : '#4CE06A') : '#FFFFFF',
        pick() { if (self.moved) { self.moved = false; return; } UI.haptic('select'); self.setState({ filter: g.key }); } };
    });
    const cur = ORDER_GROUPS.find(g => g.key === f);
    const rows = data.filter(dd => !cur.match || cur.match.indexOf(dd.st) >= 0).slice(0, 150).map(o => {
      const s = ORDER_ST[o.st];
      return { title: orderTitle(o), id: o.id, sum: F.money(o.sum), time: F.time(o.created), status: s.label, color: s.color, tint: s.tint, href: typeof o.id === 'number' ? 'Order.dc.html?id=' + o.id : '#' };
    });
    return {
      chips, rows, empty: rows.length === 0, emptyText: q ? 'Ничего не найдено' : 'Нет заказов с этим статусом',
      q: this.state.q, onQ(e) { self.setState({ q: e.target.value }); },
      dragStart(e) { self.drag = { x: e.clientX, left: e.currentTarget.scrollLeft }; self.moved = false; },
      dragMove(e) { if (!self.drag) return; const dx = e.clientX - self.drag.x; if (Math.abs(dx) > 4) self.moved = true; e.currentTarget.scrollLeft = self.drag.left - dx; },
      dragEnd() { self.drag = null; },
    };
  }
}

class AdminOrder extends Screen {
  constructor(p) { super(p); this.state = { busy: false }; }
  async load() { this.o = await api('/admin/order/' + this.params.id); }
  async act(action, question) {
    if (this.state.busy) return;
    if (!(await UI.confirm(question))) return;
    this.setState({ busy: true });
    try {
      await api('/admin/order/' + this.o.id + '/' + action, { method: 'POST' });
      UI.toast(action === 'redeliver' ? 'выдано' : action === 'refund' ? 'деньги возвращены на баланс' : 'заказ закрыт');
      this.o = await api('/admin/order/' + this.o.id);
    } catch (e) { UI.err(e); }
    if (this.alive) this.setState({ busy: false });
  }
  renderVals() {
    const self = this, o = this.o, s = ORDER_ST[o.st];
    const prem = o.kind === 'premium', top = o.kind === 'topup';
    const badge = o.problem ? (prem ? 'Оплачен, Premium не подключён' : 'Оплачен, звёзды не выданы') : s.label;
    const to = o.to && o.to !== '—' ? o.to : '';
    return {
      glow: o.problem ? 'rgba(255,69,58,0.2)' : s.glow,
      bBg: o.problem ? 'rgba(255,105,97,0.16)' : s.tint, bFg: o.problem ? '#FF8A84' : s.color, bDot: o.problem ? '#FF453A' : s.color, bText: badge,
      head: 'Заказ #' + o.id + ' · ' + o.pay, big: top ? F.money(o.sum) + ' ₽' : prem ? o.item : F.money(o.stars),
      forText: (to ? 'для ' + to + ' · ' : '') + F.money(o.sum) + ' ₽',
      userHref: 'User.dc.html?id=' + o.uid, initial: F.initial(o.user), user: o.user, uid: o.uid,
      paidLabel: o.paid_at ? 'Оплачен' : 'Создан', paidText: F.time(o.paid_at || o.created) + ' · ' + F.ago(o.paid_at || o.created),
      hasReason: !!o.reason, reason: o.reason, hasTx: !o.problem && (!!o.tx || o.sec != null), txLabel: o.sec != null ? 'Выдано за ' + F.sec(o.sec) : 'Выдано', tx: o.tx ? 'TON tx: ' + o.tx : '',
      problem: o.problem, busyOp: this.state.busy ? '0.6' : '1', redeliverText: this.state.busy ? 'Выполняем…' : 'Выдать повторно',
      redeliver() { self.act('redeliver', 'Выдать заказ повторно? Fragment спишет TON. Если звёзды уже дошли — получатель получит их дважды.'); },
      refund() { self.act('refund', 'Вернуть ' + F.money(o.sum) + ' ₽ на баланс пользователя и закрыть заказ?'); },
      resolve() { self.act('resolve', 'Засчитать заказ выполненным? Fragment ничего не покупает: продажа уйдёт в лог и прибыль, клиенту придёт «отправлено». Только если получатель точно всё получил.'); },
    };
  }
}

class AdminClients extends Screen {
  constructor(p) { super(p); this.state = { f: 'all', q: '', sort: 'spent' }; }
  async load() { this.d = await api('/admin/clients?f=' + this.state.f); }
  async pick(f) { this.setState({ f }); try { this.d = await api('/admin/clients?f=' + f); App.schedule(); } catch (e) { UI.err(e); } }
  renderVals() {
    const self = this, st = this.state, d = this.d, q = st.q.toLowerCase().replace('@', '').trim();
    let rows = d.rows.filter(u => !q || (u.name + ' ' + u.id).toLowerCase().indexOf(q) >= 0);
    rows = rows.slice().sort(st.sort === 'new' ? (a, b) => (b.since - a.since) || (b.id - a.id) : (a, b) => (b.spent - a.spent) || (b.orders - a.orders));
    const F_ = [['all', 'Все'], ['top', 'Топ'], ['susp', 'Подозрительные']];
    return {
      totalText: F.int(d.total) + ' всего',
      chips: F_.map(([k, l]) => {
        const on = k === st.f, red = k === 'susp';
        return { label: l, bg: on ? GRAD : red ? 'rgba(255,105,97,0.12)' : '#141217', fg: on ? '#1A0E00' : red ? '#FF8A84' : '#FFFFFF', pad: red ? '0 6px 0 14px' : '0 16px',
          count: red && d.susp ? String(d.susp) : '', cbg: on ? 'rgba(26,14,0,0.18)' : 'rgba(255,105,97,0.25)', pick() { UI.haptic('select'); self.pick(k); } };
      }),
      q: st.q, onQ(e) { self.setState({ q: e.target.value }); },
      sortLabel: st.sort === 'new' ? 'Сначала новые' : 'По сумме покупок', toggleSort() { UI.haptic('select'); self.setState({ sort: st.sort === 'new' ? 'spent' : 'new' }); },
      users: rows.slice(0, 120).map((u, i) => ({ name: u.name, initial: F.initial(u.name), orders: u.orders + ' ' + F.plural(u.orders, 'заказ', 'заказа', 'заказов'),
        since: u.since ? MONTHS[F.msk(u.since).getUTCMonth()] : '—', spent: F.money(u.spent), stars: F.int(u.stars), photo: u.av, bg: u.susp ? '#7A3B38' : avatarBg(u.id), href: 'User.dc.html?id=' + u.id })),
      empty: !rows.length,
    };
  }
}

async function userAction(uid, action, body, ok) {
  try { const r = await api('/admin/user/' + uid + '/' + action, { body: body || {} }); UI.toast(ok); return r; } catch (e) { UI.err(e); return null; }
}
async function showUserOrders(uid) {
  const r = await api('/admin/user/' + uid + '/orders');
  const rows = r.rows.map(it => `<div style="min-height:52px;display:flex;align-items:center;gap:10px;padding:8px 2px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06);font-size:14px"><span style="flex:1;display:flex;flex-direction:column;gap:2px"><span style="font-weight:700">${F.esc(it.kind === 'topup' ? 'Пополнение' : (it.kind === 'premium' ? 'Premium ' + it.stars + ' мес' : F.int(it.stars) + ' ★') + ' → ' + (it.recipient || ''))}</span><span style="font-size:12px;color:#9A949E">${F.esc((it.id ? '#' + it.id : '#T' + it.tid) + ' · ' + F.money(it.amount) + ' ₽ · ' + F.time(it.ts))}</span></span><span style="font-size:12px;color:#C9C3CC;text-align:right;max-width:40%">${F.esc(it.status)}</span></div>`).join('');
  UI.sheet({ title: 'Заказы', html: `<div>${rows || '<div style="color:#9A949E;font-size:14px;text-align:center;padding:20px">заказов нет</div>'}</div>` });
}
async function showUserRefs(uid) {
  const r = await api('/admin/user/' + uid + '/refs');
  const rows = r.rows.map(x => `<a href="User.dc.html?id=${x.id}" style="min-height:52px;display:flex;align-items:center;gap:10px;padding:8px 2px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06);font-size:14px;color:#fff;text-decoration:none"><span style="position:relative;overflow:hidden;width:36px;height:36px;border-radius:18px;background:${avatarBg(x.id)};color:#fff;font-weight:700;display:flex;align-items:center;justify-content:center;flex:none">${F.esc(F.initial(x.name))}<img src="${F.esc(x.av)}" alt="" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover"></span><span style="flex:1;display:flex;flex-direction:column;gap:2px"><span style="font-weight:700">${F.esc(x.name)}</span><span style="font-size:12px;color:#9A949E">${x.orders} зак. · ${F.int(x.stars)} ★</span></span><span style="font-size:13px;color:#FFC46B;font-weight:700">≈ ${F.money(x.income)} ₽</span></a>`).join('');
  UI.sheet({ title: 'Рефералы', html: `<div>${rows || '<div style="color:#9A949E;font-size:14px;text-align:center;padding:20px">рефералов нет</div>'}</div>`, onMount(bg, close) { bg.addEventListener('click', e => { if (e.target.closest('a[href]')) close(null); }); } });
}
// шторка «риск»: за что помечен, связанные аккаунты, придержанные бонусы, журнал баланса и действия (общая для мини-аппа и десктопа)
function showUserRisk(u, reload) {
  const r = u.risk || { reasons: [], linked: [], holds: [], ledger: [] };
  const sec = t => `<div style="font-size:12px;font-weight:700;color:#9A949E;text-transform:none;margin:14px 0 6px">${F.esc(t)}</div>`;
  const row = (a, b, c) => `<div style="display:flex;align-items:baseline;gap:10px;padding:8px 2px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06);font-size:14px;line-height:1.4"><span style="flex:1;min-width:0">${a}</span><span style="flex:none;font-weight:700;color:${c || '#FFFFFF'};white-space:nowrap">${b}</span></div>`;
  const btn = (act, text, bg, fg, extra) => `<button type="button" data-act="${act}" ${extra || ''} style="flex:1;min-width:0;height:44px;border-radius:14px;border:0;background:${bg};color:${fg};font-family:inherit;font-size:14px;font-weight:700;cursor:pointer">${F.esc(text)}</button>`;
  const lvl = { high: 'высокий', mid: 'средний', low: 'низкий', none: 'причин нет' }[r.level] || 'причин нет';
  let h = `<div><div style="font-size:15px;line-height:1.45">Риск: <b style="color:${r.level === 'high' ? '#FF8A84' : r.level === 'mid' ? '#FFC46B' : '#4CE06A'}">${lvl}</b>${r.score ? ' · ' + r.score + ' б.' : ''}${r.frozen ? ' · бонусы заморожены' : ''}</div>`;
  if (r.reasons.length) h += sec('За что помечен') + r.reasons.map(x => row(F.esc(x.text), '+' + x.pts, '#FFC46B')).join('');
  if (r.linked.length) h += sec('Связанные аккаунты') + r.linked.map(x => `<a href="User.dc.html?id=${x.id}" data-uid="${x.id}" style="display:flex;justify-content:space-between;gap:10px;padding:9px 2px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06);font-size:14px;color:#fff;text-decoration:none"><span>${F.esc(x.name)}</span><span style="color:#9A949E">${x.id}</span></a>`).join('');
  if (r.holds.length) h += sec('Придержанные бонусы') + r.holds.map(x => `<div style="padding:10px 2px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06);display:flex;flex-direction:column;gap:8px"><div style="font-size:14px;line-height:1.4"><b>${F.money(x.amount)} ₽</b> за покупку ${F.esc(x.referee)}<br><span style="color:#9A949E">${F.esc(x.reason)}</span></div><div style="display:flex;gap:8px">${btn('hold_ok', 'Начислить', 'rgba(50,215,75,0.16)', '#4CE06A', 'data-id="' + x.id + '"')}${btn('hold_no', 'Отклонить', '#221F26', '#C9C3CC', 'data-id="' + x.id + '"')}</div></div>`).join('');
  h += sec('Журнал баланса') + (r.ledger.length ? r.ledger.map(x => row(`${F.esc(x.reason)}${x.meta ? ' <span style="color:#9A949E">· ' + F.esc(x.meta) + '</span>' : ''}<br><span style="color:#9A949E;font-size:12px">${F.time(x.ts)} · стало ${F.money(x.after)} ₽</span>`, (x.delta > 0 ? '+' : '') + F.money(x.delta) + ' ₽', x.delta > 0 ? '#4CE06A' : '#FF8A84')).join('') : '<div style="color:#9A949E;font-size:14px;padding:6px 2px">операций нет — журнал ведётся с 12.10.2026</div>');
  h += `<div style="display:flex;gap:8px;margin-top:16px">${btn('risk_clear', 'Всё чисто', 'rgba(50,215,75,0.16)', '#4CE06A')}${btn('ref_freeze', r.frozen ? 'Разморозить бонусы' : 'Заморозить бонусы', 'rgba(255,140,39,0.16)', '#FFC46B')}</div></div>`;
  UI.sheet({ title: 'Риск · ' + u.name, html: h, onMount(bg, close) {
    bg.addEventListener('click', async e => {
      if (e.target.closest('a[href]')) { close(null); return; }   // переход на карточку связанного аккаунта делает роутер, как в «рефералах»
      const b = e.target.closest('button[data-act]'); if (!b || b.disabled) return;
      b.disabled = true; b.style.opacity = '0.6';
      const act = b.dataset.act;
      let res;
      if (act === 'hold_ok' || act === 'hold_no') res = await userAction(u.id, 'hold', { id: Number(b.dataset.id), ok: act === 'hold_ok' }, act === 'hold_ok' ? 'бонус начислен' : 'бонус отклонён');
      else if (act === 'risk_clear') res = await userAction(u.id, 'risk_clear', {}, 'отмечено: всё чисто');
      else res = await userAction(u.id, 'ref_freeze', {}, r.frozen ? 'бонусы разморожены' : 'бонусы заморожены');
      close(); if (res) reload();
    });
  } });
}
function userCardActions(self, u, reload) {
  const rk = u.risk || { level: 'none', score: 0, holds: [], reasons: [] };
  return {
    riskText: (rk.level === 'high' ? 'Риск высокий' : rk.level === 'mid' ? 'Риск средний' : 'Риск и журнал баланса') + (rk.score ? ' · ' + rk.score + ' б.' : '') + (rk.holds.length ? ' · бонусов ждёт ' + rk.holds.length : '') + (rk.frozen ? ' · заморожен' : ''),
    riskBg: rk.level === 'high' ? 'rgba(255,105,97,0.14)' : rk.level === 'mid' || rk.holds.length ? 'rgba(255,140,39,0.16)' : '#141217',
    riskFg: rk.level === 'high' ? '#FF8A84' : rk.level === 'mid' || rk.holds.length ? '#FFC46B' : '#FFFFFF',
    showRisk() { showUserRisk(u, reload); },
    showOrders() { showUserOrders(u.id).catch(UI.err); },
    showRefs() { showUserRefs(u.id).catch(UI.err); },
    async giveBalance() {
      const v = await UI.sheet({ title: 'Выдать баланс', text: 'Сумма в рублях, можно с минусом для списания.', fields: [{ label: 'Сумма', numeric: true, ph: 'например, 100' }], action: 'Начислить' });
      if (v && await userAction(u.id, 'balance', { amount: v[0] }, 'баланс изменён')) reload();
    },
    async sendGift() {
      const v = await UI.sheet({ title: 'Отправить подарок', text: 'Мишка (15 ★ с баланса бота) с вашей подписью.', fields: [{ label: 'Текст к подарку', ph: 'поздравляем!' }], action: 'Отправить' });
      if (v) api('/admin/user/' + u.id + '/gift', { body: { text: v[0] } }).then(r => UI.toast(r && r.queued ? 'звезд бота мало — подарок в очереди' : 'подарок отправлен')).catch(e => UI.err(e));
    },
    async sendMsg() {
      const v = await UI.sheet({ title: 'Сообщение', fields: [{ label: 'Текст', textarea: true, ph: 'текст сообщения…' }], action: 'Отправить' });
      if (v && v[0].trim()) userAction(u.id, 'message', { text: v[0] }, 'сообщение отправлено');
    },
    blockText: u.blocked ? 'Разблокировать' : 'Заблокировать',
    async block() {
      if (u.blocked) { if (await UI.confirm('Разблокировать пользователя?') && await userAction(u.id, 'unblock', {}, 'разблокирован')) reload(); return; }
      const v = await UI.sheet({ title: 'Заблокировать', text: 'Причину увидит пользователь.', fields: [{ label: 'Причина', ph: 'например, мошенничество' }], action: 'Заблокировать', danger: true });
      if (v && v[0].trim() && await userAction(u.id, 'block', { reason: v[0] }, 'заблокирован')) reload();
    },
    async del() {
      if (!(await UI.confirm('Удалить аккаунт ' + u.name + '? Баланс ' + F.money(u.balance) + ' ₽ пропадёт, история заказов останется.'))) return;
      if (await userAction(u.id, 'delete', {}, 'аккаунт удалён')) App.back();
    },
  };
}

class AdminUser extends Screen {
  async load() { this.u = await api('/admin/user/' + this.params.id); }
  async reload() { try { this.u = await api('/admin/user/' + this.u.id); App.schedule(); } catch (e) { UI.err(e); } }
  renderVals() {
    const u = this.u;
    return Object.assign({
      initial: F.initial(u.name), photo: u.av, name: u.name, uid: u.id, balance: F.money(u.balance), orders: F.int(u.orders), stars: F.int(u.stars),
      created: F.date(u.created), buys: u.sold_n ? F.int(u.sold_stars) + ' ★ на ' + F.money0(u.sold_sum) + ' ₽ · посл. ' + F.dm(u.last_buy) : 'нет',
      topups: u.topups_n + ' на ' + F.money0(u.topups_sum) + ' ₽', disc: u.discount ? F.num(u.discount) + '%' + (u.discount_until ? ' до ' + F.dm(u.discount_until) : '') : 'нет',
      streak: u.streak + ' дн. · ' + u.bonus, roul: 'спинов ' + u.spins + (u.last_spin ? ' · посл. ' + F.dm(u.last_spin) : ''),
      promos: u.promos.map(p => p.toUpperCase()), noPromos: !u.promos.length,
      fast: (u.fast_buy ? 'вкл' : 'выкл') + (u.alert ? ' · ниже ' + F.num(u.alert, 2) + ' ₽' : ''),
      ref: !!u.ref, noRef: !u.ref, refHref: u.ref ? 'User.dc.html?id=' + u.ref.id : '#', refName: u.ref ? u.ref.name : '', srcText: u.src,
      refs: u.refs, refsText: u.refs ? u.refs + ' · реф. доход ≈ ' + F.money0(u.refs_income) + ' ₽' : '0',
      blocked: u.blocked, blockReason: u.block_reason || 'без причины',
    }, userCardActions(this, u, () => this.reload()));
  }
}

/* ---------------- маркетинг ---------------- */
const PT = { balance: ['На баланс', 'Сумма', '₽', '100'], discount: ['На скидку', 'Процент скидки', '%', '10'], stars: ['На звёзды', 'Количество звёзд', '★', '50'] };
const BC_BTNS = [['buy', '«купить звёзды»'], ['roulette', '«рулетка»'], ['ref', '«рефералы»'], ['app', '«открыть мини-апп»'], ['none', 'без кнопки']];
const BC_SEGS = [['all', 'Всем'], ['0', 'Не покупали'], ['1', 'Купили 1 раз'], ['2plus', 'Купили 2+ раз']];
const FSEG = { all: 'Все пользователи', new: 'Новички (0 заказов)', buyers: 'Покупавшие (1+)', lapsed: 'Давно не покупали (30+ дн)' };
function promoVal(p) { return p.type === 'balance' ? '+' + F.num(p.value) + ' ₽' : p.type === 'discount' ? '−' + F.num(p.value) + '%' : '+' + F.num(p.value) + ' ★'; }
function genCode() { const a = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'; let c = 'GRACE'; for (let i = 0; i < 4; i++) c += a.charAt(Math.floor(Math.random() * a.length)); return c; }

const Mk = {
  async createPromo(scr) {
    const st = scr.state, pv = parseInt(String(st.pval).replace(/\D/g, ''), 10), uses = parseInt(String(st.puses).replace(/\D/g, ''), 10);
    const code = String(st.pcode).toUpperCase().replace(/\s/g, '');
    if (!code || isNaN(pv) || isNaN(uses)) return UI.toast('заполните сумму, активации и код', 'err');
    try {
      const r = await api('/admin/promo', { body: { type: st.ptype, value: pv, uses, code } });
      UI.toast('промокод создан');
      UI.copy(r.link, 'ссылка на промокод скопирована');
      scr.setState({ sheet: null, pval: '', puses: '', pcode: '' });
      scr.d = await api('/admin/marketing'); App.schedule();
      return true;
    } catch (e) { UI.err(e); }
  },
  async launch(scr, notify) {
    const st = scr.state;
    if (!st.ftitle || st.ftitle.trim().length < 2) return UI.toast('введите название акции', 'err');
    try {
      await api('/admin/flash', { body: { title: st.ftitle.trim(), pct: st.fpct, hours: st.fdur, segment: st.fseg, notify } });
      UI.toast(notify ? 'акция запущена, уведомления рассылаются' : 'акция запущена');
      scr.setState({ sheet: null, ftitle: '' });
      scr.d = await api('/admin/marketing'); App.schedule();
    } catch (e) { UI.err(e); }
  },
  async stopFlash(scr, f) {
    if (!(await UI.confirm('Остановить акцию «' + f.title + '»?'))) return;
    try { await api('/admin/flash/' + f.id + '/stop', { method: 'POST' }); UI.toast('акция остановлена'); scr.d = await api('/admin/marketing'); App.schedule(); } catch (e) { UI.err(e); }
  },
  async sendBc(scr) {
    const st = scr.state, n = scr.d.segments[st.seg] || 0;
    if (!st.msg.trim()) return UI.toast('напишите текст рассылки', 'err');
    if (!(await UI.confirm('Отправить рассылку ' + n + ' ' + F.plural(n, 'пользователю', 'пользователям', 'пользователям') + '?'))) return;
    try { const r = await api('/admin/broadcast', { body: { segment: st.seg, text: st.msg, button: st.btn } }); UI.toast('рассылка запущена: ' + r.count + ' получателей'); scr.setState({ msg: '' }); } catch (e) { UI.err(e); }
  },
  async saveOdds(scr, chances) {
    try { const r = await api('/admin/odds', { body: { chances } }); scr.d.odds = r.odds; UI.toast('шансы сохранены'); App.schedule(); } catch (e) { UI.err(e); }
  },
  async history() {
    const r = await api('/admin/roulette/history');
    const rows = r.rows.map(x => `<div style="min-height:44px;display:flex;align-items:center;gap:10px;padding:6px 2px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06);font-size:14px"><span style="flex:1">${F.esc(x.name)}</span><span style="color:${x.label === 'пусто' ? '#6F6A73' : '#FFC46B'};font-weight:700">${F.esc(x.label)}</span><span style="width:84px;text-align:right;color:#9A949E;font-size:12px">${F.esc(F.time(x.ts))}</span></div>`).join('');
    UI.sheet({ title: 'История спинов', html: `<div>${rows || '<div style="color:#9A949E;text-align:center;padding:20px">спинов ещё не было</div>'}</div>` });
  },
  async resetUser() {
    const v = await UI.sheet({ title: 'Сброс рулетки', text: 'id или @username — чтобы пользователь мог крутить сразу. 0 — сбросить всем.', fields: [{ label: 'Пользователь', ph: '@username, id или 0' }], action: 'Сбросить', danger: true });
    if (!v || !v[0].trim()) return;
    try { await api('/admin/roulette/reset', { body: { user_id: v[0].trim() } }); UI.toast('кулдаун сброшен'); } catch (e) { UI.err(e); }
  },
  promoStats(d) {
    const rows = d.promos.map(p => `<div style="min-height:44px;display:flex;align-items:center;gap:10px;padding:6px 2px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06);font-size:14px"><span style="flex:1;font-family:ui-monospace,'SF Mono',monospace;font-weight:700">${F.esc(p.code.toUpperCase())}</span><span style="color:#FFC46B;font-weight:700">${F.esc(promoVal(p))}</span><span style="width:90px;text-align:right;color:#9A949E;font-size:13px">${p.used} / ${p.used + p.left}</span></div>`).join('');
    UI.sheet({ title: 'Промокоды', text: 'активаций всего: ' + d.promos.reduce((a, p) => a + p.used, 0), html: `<div>${rows || '<div style="color:#9A949E;text-align:center;padding:20px">промокодов нет</div>'}</div>` });
  },
};

class AdminMarketing extends Screen {
  constructor(p) { super(p); this.state = { tab: 'promo', seg: 'all', sheet: null, ptype: 'discount', pval: '', puses: '', pcode: '', ftitle: '', fpct: 7, fdur: 24, fseg: 'all', msg: '', btn: 'buy' }; }
  async load() { this.d = await api('/admin/marketing'); }
  renderVals() {
    const self = this, st = this.state, d = this.d;
    const ptypes = ['balance', 'discount', 'stars'].map(k => ({ label: PT[k][0], bg: st.ptype === k ? GRAD : 'transparent', fg: st.ptype === k ? '#1A0E00' : '#C9C3CC', pick() { self.setState({ ptype: k }); } }));
    const pv = parseInt(String(st.pval).replace(/\D/g, ''), 10);
    const valErr = st.ptype === 'stars' && !isNaN(pv) && pv < 50;
    const code = String(st.pcode).toUpperCase().replace(/\s/g, '');
    const uses = parseInt(String(st.puses).replace(/\D/g, ''), 10);
    const pvLabel = isNaN(pv) ? '—' : (st.ptype === 'balance' ? '+' + pv + ' ₽' : st.ptype === 'discount' ? '−' + pv + '%' : '+' + pv + ' ★');
    const mk = (arr, cur, key, fmt) => arr.map(v => { const on = v === cur; return { label: fmt(v), border: on ? '#FF9F30' : 'rgba(255,255,255,0.08)', bg: on ? 'rgba(255,140,39,0.18)' : '#1D1A21', fg: on ? '#FFC46B' : '#FFFFFF', pick() { const o = {}; o[key] = v; self.setState(o); } }; });
    const durTxt = h => h < 24 ? h + ' ч' : (h / 24) + ' дн';
    const fsegs = ['all', 'new', 'buyers', 'lapsed'].map(k => ({ label: FSEG[k], border: st.fseg === k ? '#FF9F30' : 'rgba(255,255,255,0.08)', bg: st.fseg === k ? 'rgba(255,140,39,0.18)' : '#1D1A21', pick() { self.setState({ fseg: k }); } }));
    const labels = { promo: 'Промо', flash: 'Акции', bc: 'Рассылка', roul: 'Рулетка' };
    const act = d.flashes.find(f => f.active);
    const now = Date.now() / 1000;
    const total = d.odds.reduce((a, o) => a + o.chance, 0);
    const odds = d.odds.map((o, i) => ({ label: o.label === '50★' ? '50 ★' : o.label, pct: F.num(o.chance) + '%', w: Math.max(2, o.chance / 40 * 100) + '%', bar: GRAD,
      async edit() {
        const v = await UI.sheet({ title: 'Шанс: ' + o.label, text: 'Сумма всех шансов — не больше 100%. Остаток — пустой сектор.', fields: [{ label: 'Шанс, %', numeric: true, value: String(o.chance) }], action: 'Сохранить' });
        if (!v) return;
        const ch = d.odds.map(x => x.chance); ch[i] = parseFloat(String(v[0]).replace(',', '.')) || 0;
        Mk.saveOdds(self, ch);
      } }));
    odds.push({ label: 'пусто', pct: F.num(Math.max(0, 100 - total)) + '%', w: Math.max(2, (100 - total) / 40 * 100) + '%', bar: '#3A3540', edit() { } });
    return {
      tabs: ['promo', 'flash', 'bc', 'roul'].map(k => ({ label: labels[k], bg: k === st.tab ? GRAD : 'transparent', fg: k === st.tab ? '#1A0E00' : '#C9C3CC', pick() { UI.haptic('select'); self.setState({ tab: k }); } })),
      isPromo: st.tab === 'promo', isFlash: st.tab === 'flash', isBc: st.tab === 'bc', isRoul: st.tab === 'roul',
      promos: d.promos.map(p => ({ code: p.code.toUpperCase(), val: promoVal(p), uses: p.used + ' / ' + (p.used + p.left), w: Math.round(p.used / Math.max(1, p.used + p.left) * 100) + '%',
        open() { const link = 'https://t.me/' + G.me.bot_username + '?start=promo_' + p.code; UI.copy(link, 'ссылка на промокод скопирована'); } })),
      promoStats() { Mk.promoStats(d); },
      flashActive: !!act, noFlash: !act, fTitle: act ? act.title + ' −' + F.num(act.pct) + '%' : '',
      fSub: act ? act.seg_name + ' · ещё ' + F.left(act.ends - now) + ' · ' + act.orders + ' ' + F.plural(act.orders, 'покупка', 'покупки', 'покупок') : '',
      stopFlash() { if (act) Mk.stopFlash(self, act); },
      flashHist: d.flashes.filter(f => !f.active).map(f => ({ state: 'Завершена · ' + f.orders + ' пок.', title: f.title + ' −' + F.num(f.pct) + '%' })), noHist: !d.flashes.filter(f => !f.active).length,
      segments: BC_SEGS.map(([k, l]) => ({ label: l, n: F.int(d.segments[k] || 0), border: st.seg === k ? '#FF9F30' : 'rgba(255,255,255,0.07)', bg: st.seg === k ? 'rgba(255,140,39,0.16)' : '#141217', pick() { self.setState({ seg: k }); } })),
      bcN: F.int(d.segments[st.seg] || 0), msg: st.msg, onMsg(e) { self.setState({ msg: e.target.value }); },
      btnLabel: BC_BTNS.find(b => b[0] === st.btn)[1], cycleBtn() { const i = BC_BTNS.findIndex(b => b[0] === st.btn); self.setState({ btn: BC_BTNS[(i + 1) % BC_BTNS.length][0] }); },
      sendBc() { Mk.sendBc(self); }, odds, history() { Mk.history().catch(UI.err); }, resetUser() { Mk.resetUser(); },
      promoOpen: st.sheet === 'promo', flashOpen: st.sheet === 'flash',
      openBal() { self.setState({ sheet: 'promo', ptype: 'balance' }); }, openDisc() { self.setState({ sheet: 'promo', ptype: 'discount' }); }, openStars() { self.setState({ sheet: 'promo', ptype: 'stars' }); },
      openFlash() { self.setState({ sheet: 'flash' }); }, closeSheet() { self.setState({ sheet: null }); },
      ptypes, valLabel: PT[st.ptype][1], valUnit: PT[st.ptype][2], valPh: 'например, ' + PT[st.ptype][3],
      pval: st.pval, onPval(e) { self.setState({ pval: e.target.value }); }, valErr, valErrText: 'Минимум 50 звёзд',
      puses: st.puses, onPuses(e) { self.setState({ puses: e.target.value }); },
      pcode: st.pcode, onPcode(e) { self.setState({ pcode: e.target.value.replace(/\s/g, '') }); }, genCode() { self.setState({ pcode: genCode() }); },
      previewCode: code || 'КОД', previewUses: isNaN(uses) ? 'активаций: —' : 'активаций: ' + uses, previewVal: pvLabel,
      canCreate: (code && !isNaN(pv) && !isNaN(uses) && !valErr) ? '1' : '0.45', createPromo() { Mk.createPromo(self); },
      ftitle: st.ftitle, onFtitle(e) { self.setState({ ftitle: e.target.value }); },
      pcts: mk([3, 5, 7, 10, 15], st.fpct, 'fpct', v => v + '%'), durs: mk([3, 6, 12, 24, 48], st.fdur, 'fdur', durTxt),
      fsegs, fPreviewTitle: st.ftitle || 'Акция', fPct: st.fpct, fDur: durTxt(st.fdur), fSegName: FSEG[st.fseg].toLowerCase(),
      launchNotify() { Mk.launch(self, true); }, launchSilent() { Mk.launch(self, false); },
    };
  }
}

/* ---------------- настройки ---------------- */
const CFG_DEF = {
  NEWBIE_MARKUP: { t: 'Наценка новичков (0 заказов)', step: 0.5, g: 'markup' },
  SURGE_MIN_ORDERS: { t: 'Всплеск: заказов за окно', step: 1, g: 'markup' },
  SURGE_WINDOW: { t: 'Всплеск: размер окна', step: 5, g: 'markup' },
  SURGE_HOLD: { t: 'Всплеск: сколько держится надбавка', step: 10, g: 'markup' },
  SURGE_PCT: { t: 'Всплеск: размер надбавки', step: 0.5, g: 'markup' },
  VOL_SMALL_MAX: { t: 'Мелкий заказ: до скольки звёзд', step: 10, g: 'markup' },
  VOL_SMALL_ADJ: { t: 'Мелкий заказ: поправка к наценке', step: 0.5, g: 'markup' },
  VOL_BIG_MIN: { t: 'Крупный заказ: от скольки звёзд', step: 100, g: 'markup' },
  VOL_BIG_ADJ: { t: 'Крупный заказ: поправка к наценке', step: 0.5, g: 'markup' },
  PREMIUM_MARKUP: { t: 'Наценка на Telegram Premium', step: 0.5, g: 'markup' },
  COMP_ADJ_ON: { t: 'Подстройка под конкурентов', toggle: true, g: 'comp' },
  COMP_UNDERCUT: { t: 'Быть дешевле самого дешёвого на', step: 0.01, g: 'comp' },
  COMP_MAX_DOWN: { t: 'Подстройка: максимум вниз', step: 0.5, g: 'comp' },
  COMP_MIN_MARKUP: { t: 'Ниже этой наценки не опускаем', step: 0.5, g: 'comp' },
  AB_NEWBIE_ON: { t: 'Тест наценки новичков', toggle: true, g: 'markup' },
  AB_NEWBIE_EXTRA: { t: 'Тест: добавка в тестовые сутки', step: 0.5, g: 'markup' },
  REF_FIRST_PCT: { t: '% с первой покупки друга', step: 0.5, g: 'ref' },
  REF_NEXT_PCT: { t: '% с остальных покупок', step: 0.5, g: 'ref' },
  DISCOUNT_TTL_DAYS: { t: 'Срок жизни скидки из рулетки и серии', step: 1, g: 'streak' },
  STREAK_SPIN_DAYS: { t: 'Дней подряд до бонусного спина', step: 1, g: 'streak' },
  STREAK_DISCOUNT_DAYS: { t: 'Дней подряд до скидки', step: 1, g: 'streak' },
  STREAK_DISCOUNT_PCT: { t: 'Размер скидки за серию', step: 1, g: 'streak' },
  MIN_STARS: { t: 'Минимум звёзд в заказе', step: 10, g: 'limits' },
  MAX_STARS: { t: 'Максимум звёзд в заказе', step: 1000, g: 'limits' },
  MIN_TOPUP: { t: 'Минимум пополнения баланса', step: 10, g: 'limits' },
  MAX_TOPUP: { t: 'Максимум пополнения баланса', step: 1000, g: 'limits' },
  LOW_STARS_LIMIT: { t: 'Алерт, если звёзд у бота меньше', step: 50, g: 'limits' },
  RUNWAY_ALERT_DAYS: { t: 'Алерт, если запаса кошелька не больше', step: 1, g: 'limits' },
};
const CFG_GROUPS = { markup: 'Наценка и всплеск спроса', comp: 'Подстройка под конкурентов', ref: 'Реферальная программа', streak: 'Серия покупок и скидки', limits: 'Лимиты и пороги' };
function cfgFmt(n) { const neg = n < 0; n = Math.abs(n); const s = (Math.round(n * 100) / 100).toString().split('.'); return (neg ? '−' : '') + s[0].replace(/\B(?=(\d{3})+(?!\d))/g, ' ') + (s[1] ? ',' + s[1] : ''); }
async function saveSettings(payload) { const r = await api('/admin/settings', { body: payload }); if (r.errors && r.errors.length) throw new Error(r.errors[0]); return r; }

class AdminSettings extends Screen {
  constructor(p) { super(p); this.state = { edit: null, draft: '', toast: 0, toastText: '' }; }
  async load() { this.d = await api('/admin/settings'); this.orig = JSON.parse(JSON.stringify(this.d.fields)); }
  showToast(text) { const id = Date.now(); this.setState({ toast: id, toastText: text }); this.later(2200, () => { if (this.state.toast === id) this.setState({ toast: 0 }); }); }
  async refresh() { try { const d = await api('/admin/settings'); this.d = d; App.schedule(); } catch (e) { } }
  renderVals() {
    const self = this, st = this.state, d = this.d;
    const open = e => { UI.haptic('select'); self.setState({ edit: e, draft: String(e.cur).replace('.', ',') }); };
    const groups = Object.keys(CFG_GROUPS).map(g => ({
      name: CFG_GROUPS[g],
      items: Object.keys(CFG_DEF).filter(k => CFG_DEF[k].g === g && d.fields[k]).map(k => {
        const f = CFG_DEF[k], fv = d.fields[k], val = fv.value;
        if (f.toggle) {
          return { title: f.t, isToggle: true, isNum: false, changed: false, swBg: val ? GRAD : '#3A3540', swKnob: val ? '22px' : '2px',
            async edit() { UI.haptic('select'); fv.value = val ? 0 : 1; App.schedule(); try { await saveSettings({ cfg: { [k]: val ? 0 : 1 } }); self.showToast(val ? 'Подстройка выключена' : 'Подстройка включена'); self.refresh(); } catch (e) { fv.value = val; UI.err(e); App.schedule(); } } };
        }
        const sign = (k === 'VOL_SMALL_ADJ' || k === 'VOL_BIG_ADJ') && val > 0 ? '+' : '';
        return { title: f.t, isToggle: false, isNum: true, changed: false, label: sign + cfgFmt(val) + ' ' + fv.unit,
          edit() { open({ kind: 'cfg', key: k, title: f.t, min: fv.min, max: fv.max, step: fv.int ? Math.max(1, f.step) : f.step, unit: fv.unit, cur: val }); } };
      }),
    }));
    const hours = d.hours.map((v, i) => {
      const sel = st.edit && st.edit.kind === 'hour' && st.edit.key === i;
      return { up: (v > 0 ? Math.min(v, 5) / 5 * 100 : 0) + '%', down: (v < 0 ? Math.min(-v, 5) / 5 * 100 : 0) + '%', d: (i * 0.02) + 's', sel: sel ? 'rgba(255,140,39,0.18)' : 'transparent',
        aria: String(i).padStart(2, '0') + ':00, ' + (v > 0 ? '+' : '') + v + ' п.п.',
        edit() { open({ kind: 'hour', key: i, title: 'Наценка в ' + String(i).padStart(2, '0') + ':00–' + String((i + 1) % 24).padStart(2, '0') + ':00', min: -10, max: 10, step: 1, unit: 'п.п.', cur: v }); } };
    });
    const comps = d.comps.map((c, i) => ({ name: c.name, price: c.price != null ? cfgFmt(c.price) : '—',
      edit() { open({ kind: 'comp', key: i, title: 'Цена ' + c.name + (c.src === 'авто' ? ' (сейчас из парсера)' : ''), min: 0.5, max: 5, step: 0.01, unit: '₽', cur: c.price || 1.4 }); } }));
    const e = st.edit;
    const num = e ? parseFloat(String(st.draft).replace(',', '.').replace(/[^\d.\-]/g, '')) : 0;
    const err = e ? (isNaN(num) || num < e.min || num > e.max) : false;
    const clamp = x => Math.min(e.max, Math.max(e.min, Math.round(x / e.step) * e.step));
    const setNum = x => self.setState({ draft: String(Math.round(clamp(x) * 100) / 100).replace('.', ',') });
    return {
      baseLabel: cfgFmt(d.base) + '%', priceNow: F.num(d.price, 3),
      editBase() { open({ kind: 'base', title: 'Базовая наценка', min: 1, max: 100, step: 0.5, unit: '%', cur: d.base }); },
      async resetHours() {
        if (!(await UI.confirm('Сбросить расписание наценки по часам к стандартному?'))) return;
        try { await saveSettings({ hours: d.hours_default }); d.hours = d.hours_default.slice(); self.showToast('Расписание сброшено'); self.refresh(); } catch (er) { UI.err(er); }
      },
      hours, comps, groups,
      methods: d.methods.map(m => ({ name: m[0], via: m[1], state: m[2] ? 'подключено' : 'не подключено', bg: m[2] ? 'rgba(50,215,75,0.14)' : 'rgba(142,142,147,0.14)', fg: m[2] ? '#4CE06A' : '#9A949E' })),
      sheetOpen: !!e, eTitle: e ? e.title : '', eUnit: e ? e.unit : '', eMin: e ? e.min : 0, eMax: e ? e.max : 0, eStep: e ? e.step : 1,
      eMinL: e ? cfgFmt(e.min) + ' ' + e.unit : '', eMaxL: e ? cfgFmt(e.max) + ' ' + e.unit : '', eOrigL: e ? cfgFmt(e.cur) + ' ' + e.unit : '',
      eVal: st.draft, eNum: isNaN(num) ? 0 : num, eErr: err, saveOp: err ? '0.45' : '1',
      onVal(ev) { self.setState({ draft: ev.target.value }); }, onRange(ev) { setNum(parseFloat(ev.target.value)); },
      dec() { UI.haptic('select'); setNum((isNaN(num) ? e.cur : num) - e.step); }, inc() { UI.haptic('select'); setNum((isNaN(num) ? e.cur : num) + e.step); },
      closeSheet() { self.setState({ edit: null }); },
      async save() {
        if (err) return;
        const val = Math.round(num * 100) / 100;
        let payload;
        if (e.kind === 'base') payload = { base: val };
        else if (e.kind === 'hour') { const h = d.hours.slice(); h[e.key] = Math.round(val); payload = { hours: h }; }
        else if (e.kind === 'comp') payload = { comps: { [d.comps[e.key].name]: val } };
        else payload = { cfg: { [e.key]: val } };
        try {
          await saveSettings(payload);
          self.setState({ edit: null });
          self.showToast('Сохранено · применяется сразу');
          self.refresh();
        } catch (er) { UI.err(er); }
      },
      toastOn: !!st.toast, toastText: st.toastText,
    };
  }
}
