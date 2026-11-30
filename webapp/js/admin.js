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

/* переключатель страниц внизу списка (клиенты, заказы; мини-апп и десктоп). go(n) — перейти на страницу n.
   показываем первую, последнюю, текущую и по одной соседней, между ними «…» */
function pagerVals(page, pages, found, per, go) {
  const nums = [];
  for (let i = 1; i <= pages; i++) if (i === 1 || i === pages || Math.abs(i - page) <= 1) nums.push(i);
  const items = [];
  nums.forEach((n, i) => {
    if (i && n - nums[i - 1] > 1) items.push({ label: '…', bg: 'transparent', fg: '#6F6A73', go() { } });
    const on = n === page;
    items.push({ label: String(n), bg: on ? GRAD : '#141217', fg: on ? '#1A0E00' : '#FFFFFF', go() { if (!on) { UI.haptic('select'); go(n); } } });
  });
  const from = (page - 1) * per + 1, to = Math.min(found, page * per);
  return { pgShow: pages > 1, pgItems: items, pgInfo: found ? from + '–' + to + ' из ' + F.int(found) : '',
    pgPrevOp: page > 1 ? '1' : '0.35', pgNextOp: page < pages ? '1' : '0.35',
    pgPrev() { if (page > 1) { UI.haptic('select'); go(page - 1); } }, pgNext() { if (page < pages) { UI.haptic('select'); go(page + 1); } } };
}
const PAGER_HTML = '<template data-if="pgShow"><div style="display: flex; align-items: center; justify-content: center; gap: 4px; padding: 16px 0 4px"><button type="button" onClick="{{pgPrev}}" aria-label="назад" style="flex: 1 1 0; max-width: 36px; min-width: 0; height: 36px; padding: 0; border-radius: 12px; border: 0; background: #141217; color: #FFFFFF; font-family: inherit; font-size: 18px; font-weight: 700; cursor: pointer; opacity: {{pgPrevOp}}">‹</button><template data-for="pgItems" data-as="p"><button type="button" onClick="{{p.go}}" style="flex: 1 1 0; max-width: 36px; min-width: 0; height: 36px; padding: 0; border-radius: 12px; border: 0; background: {{p.bg}}; color: {{p.fg}}; font-family: inherit; font-size: 14px; font-weight: 700; cursor: pointer">{{p.label}}</button></template><button type="button" onClick="{{pgNext}}" aria-label="вперёд" style="flex: 1 1 0; max-width: 36px; min-width: 0; height: 36px; padding: 0; border-radius: 12px; border: 0; background: #141217; color: #FFFFFF; font-family: inherit; font-size: 18px; font-weight: 700; cursor: pointer; opacity: {{pgNextOp}}">›</button></div><div style="text-align: center; font-size: 12px; color: #9A949E; padding-bottom: 4px">{{pgInfo}}</div></template>';

/* чистая прибыль заказа для карточки (мини-апп и десктоп): цена − себестоимость − рефбонус − кэшбэк, без комиссии платёжки */
/* курсовая разница (11.11.2026): прибыль считается по курсу, по которому куплен TON; рост курса после покупки — плюс, падение — минус */
function fxRub(v) { return (v >= 0 ? '+' : '−') + F.money0(Math.abs(v)) + ' ₽'; }
function fxNote(v) { return v != null && Math.abs(v) >= 1 ? ' · курс TON ' + fxRub(v) : ''; }
function orderProfitVals(o) {
  const p = o && o.profit;
  const rv = o && o.review;
  const rev = !rv ? { hasReview: false, reviewStars: '', reviewText: '', reviewFg: '#FFFFFF' }
    : rv.rating ? { hasReview: true, reviewStars: '★'.repeat(rv.rating) + '☆'.repeat(5 - rv.rating) + ' · ' + rv.rating + ' из 5', reviewText: rv.text, reviewFg: rv.rating <= 3 ? '#FF8A84' : '#FFC46B' }
      : { hasReview: true, reviewStars: 'вопрос задан — клиент пока не ответил', reviewText: '', reviewFg: '#9A949E' };
  const pbi = o && o.pb;
  Object.assign(rev, { hasPb: !!pbi, pbBot: pbi ? '@' + pbi.bot : '', pbText: pbi ? 'владелец ' + pbi.owner + ' · наценка партнёра ' + F.num(pbi.markup) + '% · партнёру ' + F.money(pbi.cut) + ' ₽ ' + (pbi.credited ? '(начислено)' : '(начислится после выдачи)') : '' });
  const w = o && o.why, why = Object.assign(rev, { hasWhy: !!(w && w.lines && w.lines.length), whyHead: w ? w.head : '', whyLines: w ? w.lines.map(t => ({ t })) : [] });
  if (!p) return Object.assign({ hasProfit: false, profitText: '', profitSub: '', profitFg: '#FFFFFF' }, why);
  return Object.assign(why, { hasProfit: true, profitFg: p.profit >= 0 ? '#4CE06A' : '#FF8A84', profitText: (p.profit >= 0 ? '+' : '−') + F.money(Math.abs(p.profit)) + ' ₽ · ' + F.num(p.margin, 1) + '%',
    profitSub: 'цена ' + F.money(p.price) + ' ₽ − себестоимость ' + F.money(p.cost) + ' ₽' + (p.bonus ? ' − рефбонус ' + F.money(p.bonus) + ' ₽' : '') + (p.partner ? ' − партнёру ' + F.money(p.partner) + ' ₽' : '') + (p.pb_ref ? ' (половину рефбонуса, ' + F.money(p.pb_ref) + ' ₽, оплатил партнёр)' : '')
      + (p.cashback ? ' − кэшбэк grace plus ' + F.money(p.cashback) + ' ₽' : '')
      + (p.fx != null && Math.abs(p.fx) >= 0.5 ? ' · в т.ч. курс ' + (p.fx_cur || 'TON') + ' ' + (p.fx >= 0 ? '+' : '−') + F.money(Math.abs(p.fx)) + ' ₽ (куплен ' + (p.fx >= 0 ? 'дешевле' : 'дороже') + ', чем стоил при продаже)' : '') + ' · без комиссии платёжки' });
}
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
  constructor(p) { super(p); this.state = { p: 't' }; }
  async fetch() {
    const p = this.state.p;
    const [d, tk] = await Promise.all([api('/admin/summary?p=' + p), api('/admin/tickets/state').catch(() => null)]);
    if (p !== this.state.p) return;   // пока грузили, выбрали другой период
    this.d = d; this.tk = tk;
  }
  async load() { await this.fetch(); this.every(30000, async () => { try { await this.fetch(); App.schedule(); } catch (e) { } }); }
  async pick(p) { if (p === this.state.p) return; UI.haptic('select'); this.setState({ p }); try { await this.fetch(); App.schedule(); } catch (e) { UI.err(e); } }
  renderVals() {
    const self = this, st = this.state, d = this.d, per = d.period;
    const labels = { t: 'Сегодня', y: 'Вчера', '7': '7 дней', m: 'Месяц', a: 'Всё время' };
    const lcase = { t: 'сегодня', y: 'вчера', '7': 'за 7 дней', m: 'за месяц', a: 'за всё время' }[st.p];
    const delta = per.prev_profit ? Math.round((per.profit - per.prev_profit) / Math.abs(per.prev_profit) * 100) : null;
    const prevName = { t: 'к вчера', y: 'к позавчера', '7': 'к прошлой неделе', m: 'к прошлому месяцу', a: '' }[st.p];
    const openTk = this.tk ? this.tk.open : 0;
    const stars = d.bot_stars, low = d.stars_low || 50, giftOk = stars != null && stars >= low;
    const days7 = d.days7 || [], mx7 = Math.max(1, ...days7.map(x => x.rev));
    const vals = per.prof.length ? per.prof : [0];
    const max = Math.max(1, ...vals), n = vals.length;
    const pts = vals.map((v, i) => [n > 1 ? i / (n - 1) * 350 : 0, 70 - Math.max(0, v) / max * 58]);
    const line = smoothPath(pts.length > 1 ? pts : [[0, 62], [350, 62]]);
    const tot = Math.max(0.0001, Math.abs(d.base) + Math.abs(d.weekend || 0) + Math.abs(d.hour) + Math.abs(d.surge));
    const prob = d.problems.length;
    const H = d.health || { items: [], errors: [], errors_24h: 0 }, hs = healthSummary(H.items);
    const runColor = d.runway == null ? '#9A949E' : d.runway < 3 ? '#FF8A84' : d.runway < 10 ? '#FFB340' : '#4CE06A';
    return {
      salesBg: d.paused ? 'rgba(255,105,97,0.14)' : 'rgba(50,215,75,0.14)', salesFg: d.paused ? '#FF8A84' : '#4CE06A', salesDot: d.paused ? '#FF453A' : '#32D74B', salesText: d.paused ? 'Продажи на паузе' : 'Продажи идут',
      profitLabel: 'Чистая прибыль · ' + lcase, profitToday: F.money0(per.profit),
      profitSub: (st.p === 'a' ? 'за всё время' : (delta == null ? 'нет данных для сравнения' : (delta >= 0 ? '▲ ' : '▼ ') + Math.abs(delta) + '% ' + prevName) + (st.p !== 'a' ? ' · всего ' + F.money0(d.profit_all) + ' ₽' : '')) + fxNote(per.fx),
      lineD: line, areaD: line + ' L350 80 L0 80 Z',
      periods: ['t', 'y', '7', 'm', 'a'].map(k => ({ label: labels[k], bg: k === st.p ? GRAD : '#141217', fg: k === st.p ? '#1A0E00' : '#FFFFFF', pick() { self.pick(k); } })),
      kpis: [
        { label: 'Оборот', value: bigRub(per.turnover), sub: 'с учётом пополнений' },
        { label: 'Продано звёзд', value: F.int(per.stars) + ' ★', sub: 'по ' + F.num(d.price, 3) + ' ₽' },
        { label: 'Заказы', value: F.int(per.orders), sub: d.problems.length ? d.problems.length + ' ' + F.plural(d.problems.length, 'проблемный', 'проблемных', 'проблемных') : 'проблемных нет' },
        { label: 'Новые клиенты', value: F.int(per.new_users), sub: 'подписка ' + (per.sub_total ? Math.round(per.sub_passed / per.sub_total * 100) + '%' : '—') },
      ],
      showFunnel: can('stats'), showProblems: can('orders_view'), showSupport: can('support'), showAudit: can('audit') || can('roles'), showPlus: can('stats'), showMargin: can('stats'), showEvents: can('marketing'), openMargin() { showMargin('t'); }, openEvents() { showEvents(); }, showApip: can('settings'), openApip() { showApiPartners(); },
      supBg: openTk ? 'rgba(255,179,64,0.08)' : '#141217', supBorder: openTk ? 'rgba(255,179,64,0.35)' : 'rgba(255,255,255,0.06)', supIcon: openTk ? '#FFB340' : '#4CE06A', supFg: openTk ? '#FFB340' : '#9A949E',
      supSub: openTk ? openTk + ' ' + F.plural(openTk, 'открытое', 'открытых', 'открытых') : 'открытых нет',
      days7: days7.map(x => ({ label: x.today ? 'сегодня' : x.wd + ' ' + x.dm, sum: F.money0(x.rev) + ' ₽', w: (x.rev / mx7 * 100).toFixed(1), fg: x.today ? '#FFFFFF' : '#C9C3CC', lfg: x.today ? '#FFC46B' : '#9A949E', fw: x.today ? '700' : '600' })),
      days7Sum: F.money0(days7.reduce((a, x) => a + x.rev, 0)) + ' ₽',
      giftStars: stars == null ? '—' : F.int(stars), giftPct: stars == null ? '0%' : Math.min(100, stars / (low * 4) * 100).toFixed(0) + '%', giftFg: stars == null ? '#9A949E' : giftOk ? '#4CE06A' : '#FF8A84',
      giftDot: stars == null ? '#6F6A73' : giftOk ? '#32D74B' : '#FF453A', giftStatus: stars == null ? 'баланс неизвестен' : giftOk ? 'подарки выдаются' : 'мало звёзд',
      giftSub: stars == null ? 'не удалось получить баланс' : giftOk ? 'порог оповещения ' + F.int(low) + ' ★' : 'пополните — мишки не выдадутся',
      funnelSub: 'старт → оплата ' + F.num(d.funnel7, 1).replace(/,0$/, '') + '%', delSub: d.median24 != null ? 'медиана ' + F.sec(d.median24) : 'выдач за сутки нет',
      probOk: !prob, probBad: !!prob, probBg: prob ? 'rgba(255,105,97,0.08)' : 'rgba(50,215,75,0.08)', probBorder: prob ? 'rgba(255,105,97,0.35)' : 'rgba(50,215,75,0.35)', probFg: prob ? '#FF8A84' : '#4CE06A', probHref: prob ? 'Order.dc.html?id=' + d.problems[0].id : 'Orders.dc.html?f=failed', probSub: prob ? prob + ' ' + F.plural(prob, 'не выдан', 'не выданы', 'не выданы') : 'всё выдано',
      users: F.int(d.users), turnover: bigRub(d.turnover), stars: F.int(d.stars_total), orders: F.int(d.orders_total), balances: F.money0(d.balances),
      subPct: Math.round(d.sub_pct) + '%', subN: F.int(d.sub_passed) + ' из ' + F.int(d.sub_total),
      price: F.num(d.price, 4), markup: F.num(d.markup),
      fb: (Math.abs(d.base) / tot * 100).toFixed(2), fh: (Math.abs(d.hour) / tot * 100).toFixed(2), fs: (Math.abs(d.surge) / tot * 100).toFixed(2),
      chBase: 'база ' + F.num(d.base) + '%', hasWeek: !!d.weekend, fw: (Math.abs(d.weekend || 0) / tot * 100).toFixed(2), chWeek: 'выходные ' + (d.weekend > 0 ? '+' : '') + F.num(d.weekend || 0), chHour: 'по часам ' + (d.hour > 0 ? '+' : '') + d.hour, chSurge: 'всплеск ' + (d.surge > 0 ? '+' : '') + d.surge,
      chComp: 'конкуренты ' + (d.comp > 0 ? '+' : '') + F.num(d.comp), newbieText: 'Новичкам (0 заказов) всегда фиксированная ' + F.num(d.newbie) + '%',
      costRate: d.cost_rate ? F.num(d.cost_rate, 2) + ' ₽' + (d.cost_prem != null ? ' · рынок ' + (d.cost_prem >= 0 ? '+' : '−') + F.num(Math.abs(d.cost_prem) * 100, 1) + '%' : '') : 'не указан (по рынку)', cost: F.num(d.cost, 4), frag: F.num(d.frag_total, 4) + ' TON' + (d.frag_comm ? ' + ' + F.num(d.frag_comm) + '%' : ''), tonRub: F.num(d.ton_rub, 2),
      avgRate: d.cost_avg ? F.num(d.cost_avg, 2) + ' ₽' + (Math.abs(d.paper || 0) >= 1 ? ' · запас ' + fxRub(d.paper) : '') : 'не указан (по рынку)',
      wallet: F.num(d.wallet, 1) + ' TON', walletUsdt: d.wallet_usdt >= 0.01 ? '+ ' + F.num(d.wallet_usdt, 1) + ' USDT · ' : '', approx: F.int(d.approx), runway: d.runway == null ? 'нет продаж' : '~' + Math.round(d.runway) + ' ' + F.plural(Math.round(d.runway), 'день', 'дня', 'дней'),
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
      ...deviceRows(d.devices),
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
  constructor(p) { super(p); this.state = { filter: p.f || 'all', q: p.uid ? String(p.uid) : '', page: 1 }; }
  url(st) { st = st || this.state; return '/admin/orders?f=' + st.filter + '&q=' + encodeURIComponent(String(st.q).trim()) + '&page=' + st.page; }
  async load() { this.d = await api(this.url()); }
  async go(patch) {
    const next = Object.assign({}, this.state, patch);
    try {
      const d = await api(this.url(next));
      if (!this.alive) return;
      this.d = d; this.setState(Object.assign(patch, { page: d.page }));
      const sc = document.querySelector('#app .scr [style*="overflow-y"]'); if (sc) sc.scrollTop = 0;
    } catch (e) { UI.err(e); }
  }
  search(el) {   // поиск по всей базе заказов, с задержкой, чтобы не слать запрос на каждую букву
    clearTimeout(this.qt);
    this.qt = setTimeout(() => { const q = el.value.trim(); if (q !== String(this.state.q).trim()) this.go({ q, page: 1 }); }, 350);
  }
  renderVals() {
    const self = this, st = this.state, d = this.d, f = st.filter;
    const cnt = d.counts || {};
    const chips = ORDER_GROUPS.map(g => {
      const on = g.key === f, fcount = cnt.failed || 0;
      return { label: g.label, count: String(cnt[g.key] || 0), bg: on ? GRAD : g.key === 'failed' ? (fcount ? 'rgba(255,105,97,0.12)' : 'rgba(50,215,75,0.10)') : '#141217', fg: on ? '#1A0E00' : g.key === 'failed' ? (fcount ? '#FF8A84' : '#4CE06A') : '#FFFFFF',
        cbg: on ? 'rgba(26,14,0,0.18)' : g.key === 'failed' ? (fcount ? 'rgba(255,105,97,0.25)' : 'rgba(50,215,75,0.2)') : 'rgba(255,255,255,0.08)',
        pick() { if (self.moved) { self.moved = false; return; } UI.haptic('select'); self.go({ filter: g.key, page: 1 }); } };
    });
    const rows = d.rows.map(o => {
      const s = ORDER_ST[o.st];
      return { title: orderTitle(o), id: o.id, sum: F.money(o.sum), time: F.time(o.created), status: s.label, color: s.color, tint: s.tint, href: 'Order.dc.html?id=' + o.id };
    });
    return Object.assign({
      chips, rows, empty: rows.length === 0, emptyText: String(st.q).trim() ? 'Ничего не найдено' : 'Нет заказов с этим статусом',
      q: st.q, onQ(e) { self.search(e.target); },
      dragStart(e) { self.drag = { x: e.clientX, left: e.currentTarget.scrollLeft }; self.moved = false; },
      dragMove(e) { if (!self.drag) return; const dx = e.clientX - self.drag.x; if (Math.abs(dx) > 4) self.moved = true; e.currentTarget.scrollLeft = self.drag.left - dx; },
      dragEnd() { self.drag = null; },
    }, pagerVals(d.page, d.pages, d.found, d.per, n => self.go({ page: n })));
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
    const prem = o.kind === 'premium', top = o.kind === 'topup', plus = o.kind === 'plus';
    const badge = o.problem ? (prem ? 'Оплачен, Premium не подключён' : 'Оплачен, звёзды не выданы') : s.label;
    const to = o.to && o.to !== '—' ? o.to : '';
    return {
      glow: o.problem ? 'rgba(255,69,58,0.2)' : s.glow,
      bBg: o.problem ? 'rgba(255,105,97,0.16)' : s.tint, bFg: o.problem ? '#FF8A84' : s.color, bDot: o.problem ? '#FF453A' : s.color, bText: badge,
      head: 'Заказ #' + o.id + ' · ' + o.pay, big: top ? F.money(o.sum) + ' ₽' : prem || plus ? o.item : F.money(o.stars),
      forText: (to ? 'для ' + to + ' · ' : '') + F.money(o.sum) + ' ₽' + (o.bal ? ' (' + F.money(o.bal) + ' ₽ с баланса + ' + F.money(o.invoice) + ' ₽ по счёту)' : ''),
      userHref: 'User.dc.html?id=' + o.uid, initial: F.initial(o.user), user: o.user, uid: o.uid,
      paidLabel: o.paid_at ? 'Оплачен' : 'Создан', paidText: F.time(o.paid_at || o.created) + ' · ' + F.ago(o.paid_at || o.created),
      ...orderProfitVals(o),
      hasReason: !!o.reason, reason: o.reason, hasTx: !o.problem && (!!o.tx || o.sec != null), txLabel: o.sec != null ? 'Выдано за ' + F.sec(o.sec) : 'Выдано', tx: o.tx ? 'TON tx: ' + o.tx : '',
      problem: o.problem, busyOp: this.state.busy ? '0.6' : '1', redeliverText: this.state.busy ? 'Выполняем…' : 'Выдать повторно',
      redeliver() { self.act('redeliver', 'Выдать заказ повторно? Fragment спишет TON. Если звёзды уже дошли — получатель получит их дважды.'); },
      refund() { self.act('refund', 'Вернуть ' + F.money(o.sum) + ' ₽ на баланс пользователя и закрыть заказ?'); },
      resolve() { self.act('resolve', 'Засчитать заказ выполненным? Fragment ничего не покупает: продажа уйдёт в лог и прибыль, клиенту придёт «отправлено». Только если получатель точно всё получил.'); },
    };
  }
}

class AdminClients extends Screen {
  constructor(p) { super(p); this.state = { f: p.f || 'all', q: '', sort: p.f && p.f !== 'all' ? 'spent' : 'new', page: 1 }; }
  url(st) { st = st || this.state; return '/admin/clients?f=' + st.f + '&sort=' + st.sort + '&q=' + encodeURIComponent(String(st.q).trim()) + '&page=' + st.page; }
  async load() { this.d = await api(this.url()); }
  async go(patch) {
    const next = Object.assign({}, this.state, patch);
    try {
      const d = await api(this.url(next));
      if (!this.alive) return;
      this.d = d; this.setState(Object.assign(patch, { page: d.page }));
      const sc = document.querySelector('#app .scr [style*="overflow-y"]'); if (sc) sc.scrollTop = 0;
    } catch (e) { UI.err(e); }
  }
  search(el) {   // поиск по всей базе клиентов (@username, имя, id), с задержкой
    clearTimeout(this.qt);
    this.qt = setTimeout(() => { const q = el.value.trim(); if (q !== String(this.state.q).trim()) this.go({ q, page: 1 }); }, 350);
  }
  renderVals() {
    const self = this, st = this.state, d = this.d, isRefs = st.f === 'refs';
    const F_ = [['all', 'Все'], ['top', 'Топ'], ['plus', 'Grace Plus'], ['refs', 'Рефоводы'], ['susp', 'Подозрительные'], ['staff', 'Команда'], ['partners', 'Партнёры']];
    const ps = st.f === 'plus' && d.plus;
    return Object.assign({
      hasPlus: !!ps, plusTiles: ps ? plusTiles(ps) : [], plusDays: ps ? plusDays(ps) : [], plusDaysSum: ps ? F.money0(ps.days14.reduce((a, x) => a + x.sum, 0)) + ' ₽ за 14 дн.' : '',
      totalText: F.int(d.total) + ' всего' + (String(st.q).trim() || st.f !== 'all' ? ' · найдено ' + F.int(d.found) : ''),
      chips: F_.map(([k, l]) => {
        const on = k === st.f, red = k === 'susp';
        return { label: l, bg: on ? GRAD : red ? 'rgba(255,105,97,0.12)' : '#141217', fg: on ? '#1A0E00' : red ? '#FF8A84' : '#FFFFFF', pad: red ? '0 6px 0 14px' : '0 16px',
          count: red && d.susp ? String(d.susp) : '', cbg: on ? 'rgba(26,14,0,0.18)' : 'rgba(255,105,97,0.25)', pick() { UI.haptic('select'); self.go({ f: k, sort: k === 'all' ? 'new' : 'spent', page: 1 }); } };
      }),
      q: st.q, onQ(e) { self.search(e.target); },
      showSort: !isRefs, sortLabel: st.sort === 'new' ? 'Сначала новые' : 'По сумме покупок', toggleSort() { UI.haptic('select'); self.go({ sort: st.sort === 'new' ? 'spent' : 'new', page: 1 }); },
      users: d.rows.map(u => isRefs
        ? { name: u.name, initial: F.initial(u.name), orders: u.refs + ' ' + F.plural(u.refs, 'приглашённый', 'приглашённых', 'приглашённых') + ' · купили ' + u.buyers, sinceText: '', spent: '+' + F.money0(u.earned),
            stars: 'оборот ' + F.money0(u.rev) + ' ₽', photo: u.av, bg: avatarBg(u.id), href: 'User.dc.html?id=' + u.id }
        : u.plus ? { name: u.name, initial: F.initial(u.name), orders: 'plus до ' + F.dm(u.plus.until) + ' · ' + (u.plus.days_left < 1 ? 'меньше дня' : F.int(u.plus.days_left) + ' дн.'),
            sinceText: ' · ' + (u.plus.auto ? 'автопродление' : 'без автопродления'), spent: F.money(u.spent), stars: F.int(u.stars), photo: u.av, bg: avatarBg(u.id), href: 'User.dc.html?id=' + u.id }
        : { name: u.name, initial: F.initial(u.name), orders: u.orders + ' ' + F.plural(u.orders, 'заказ', 'заказа', 'заказов'),
            sinceText: ' · с ' + (u.since ? MONTHS[F.msk(u.since).getUTCMonth()] : '—'), spent: F.money(u.spent), stars: F.int(u.stars), photo: u.av, bg: u.susp ? '#7A3B38' : avatarBg(u.id), href: 'User.dc.html?id=' + u.id }),
      empty: !d.rows.length,
    }, pagerVals(d.page, d.pages, d.found, d.per, n => self.go({ page: n })));
  }
}

async function userAction(uid, action, body, ok) {
  try { const r = await api('/admin/user/' + uid + '/' + action, { body: body || {} }); UI.toast(ok); return r; } catch (e) { UI.err(e); return null; }
}
async function showUserOrders(uid) {
  const r = await api('/admin/user/' + uid + '/orders');
  const rows = r.rows.map(it => `<div style="min-height:52px;display:flex;align-items:center;gap:10px;padding:8px 2px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06);font-size:14px"><span style="flex:1;display:flex;flex-direction:column;gap:2px"><span style="font-weight:700">${F.esc(it.kind === 'topup' ? 'Пополнение' : it.kind === 'plus' ? 'Grace Plus · ' + it.stars + ' дн.' : (it.kind === 'premium' ? 'Premium ' + it.stars + ' мес' : F.int(it.stars) + ' ★') + ' → ' + (it.recipient || ''))}</span><span style="font-size:12px;color:#9A949E">${F.esc((it.id ? '#' + it.id : '#T' + it.tid) + ' · ' + F.money(it.amount) + ' ₽ · ' + F.time(it.ts))}</span></span><span style="font-size:12px;color:#C9C3CC;text-align:right;max-width:40%">${F.esc(it.status)}</span></div>`).join('');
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
// шторка «аналитика клиента»: прибыль, статус и ритм, оценки, воронка, привычки, что выдавали (общая для мини-аппа и десктопа)
const INS_ST = { active: ['#4CE06A', 'rgba(50,215,75,0.14)'], new: ['#FFC46B', 'rgba(255,140,39,0.16)'], sleep: ['#FFC46B', 'rgba(255,140,39,0.16)'], lost: ['#FF8A84', 'rgba(255,105,97,0.14)'], none: ['#C9C3CC', '#141217'] };
function insHead(u) {
  const i = u.ins; if (!i) return { insText: 'Аналитика', insBg: '#141217', insFg: '#FFFFFF' };
  const c = INS_ST[i.seg.status] || INS_ST.none;
  return { insText: 'Аналитика · ' + i.seg.text + (i.profit ? ' · прибыль ' + (i.profit.profit > 0 ? '+' : '') + F.money0(i.profit.profit) + ' ₽' : ''), insBg: c[1], insFg: c[0] };
}
function showUserInsights(u) {
  const i = u.ins; if (!i) return;
  const sec = t => `<div style="font-size:12px;font-weight:700;color:#9A949E;margin:16px 0 6px">${F.esc(t)}</div>`;
  const row = (a, b, c) => `<div style="display:flex;align-items:baseline;gap:10px;padding:8px 2px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06);font-size:14px;line-height:1.4"><span style="flex:1;min-width:0;color:#C9C3CC">${a}</span><span style="flex:none;max-width:60%;text-align:right;font-weight:700;color:${c || '#FFFFFF'}">${b}</span></div>`;
  const note = t => `<div style="color:#9A949E;font-size:14px;padding:6px 2px">${F.esc(t)}</div>`;
  const ago = d => d == null ? '—' : d < 1 ? 'сегодня' : F.int(d) + ' дн. назад';
  const sg = i.seg, c = INS_ST[sg.status] || INS_ST.none;
  let h = `<div style="padding-bottom:6px">`;
  h += sec('Статус') + row('Сейчас', F.esc(sg.text), c[0]);
  if (i.n) {
    h += row('Средний чек', F.money0(sg.avg_check) + ' ₽') + row('Последняя покупка', ago(sg.since_days));
    if (sg.med_days != null) h += row('Обычно покупает раз в', sg.med_days < 1 ? 'меньше суток' : F.num(sg.med_days) + ' дн.');
    if (sg.next_ts) {   // по календарным дням МСК (next_in_days считает сервер): прошедшая дата — всегда «опаздывает», не «ждём»
      const dd = sg.next_in_days != null ? sg.next_in_days : Math.round((sg.next_ts - Date.now() / 1000) / 86400);
      h += dd < 0 ? row('Должен был купить', F.dm(sg.next_ts) + ' · опаздывает на ' + F.int(-dd) + ' ' + F.plural(-dd, 'день', 'дня', 'дней'), '#FFC46B')
        : dd === 0 ? row('Ждём следующую', 'сегодня, ' + F.dm(sg.next_ts))
        : row('Ждём следующую примерно', F.dm(sg.next_ts) + (dd === 1 ? ' · завтра' : ' · через ' + F.int(dd) + ' ' + F.plural(dd, 'день', 'дня', 'дней')));
    }
    if (i.habits.hours) h += row('Любимое время', i.habits.hours);
  }
  if (i.profit) {
    const p = i.profit;
    h += sec('Прибыль с клиента') + row('Чистая прибыль', (p.profit > 0 ? '+' : '') + F.money(p.profit) + ' ₽ · ' + F.num(p.margin) + '%', p.profit < 0 ? '#FF8A84' : '#4CE06A')
      + row('Выручка', F.money(p.rev) + ' ₽') + row('Себестоимость звёзд', '−' + F.money(p.cost) + ' ₽') + row('Рефбонусы с его покупок', '−' + F.money(p.ref) + ' ₽');
    if (p.free) h += row('Бесплатно начислено ему', '−' + F.money(p.free) + ' ₽');
    if (p.neg) h += row('Убыточных покупок', p.neg + ' из ' + i.n, '#FF8A84');
    if (p.unknown) h += note('у ' + p.unknown + ' старых покупок нет записи себестоимости — они не входят в прибыль');
  }
  const r = i.reviews;
  h += sec('Оценки и отзывы');
  if (r.n) {
    h += row('Средняя оценка', '★ ' + F.num(r.avg) + ' · ' + r.n + ' из ' + r.asked + ' спрошенных', r.avg <= 3 ? '#FF8A84' : '#FFC46B');
    h += r.last.map(x => row(F.time(x.ts) + (x.text ? '<br><span data-raw style="color:#FFFFFF;font-weight:400">' + F.esc(x.text) + '</span>' : ''), '★'.repeat(x.rating) + '☆'.repeat(5 - x.rating), x.rating <= 3 ? '#FF8A84' : '#FFC46B')).join('');
  } else h += note(r.asked ? 'спрашивали ' + r.asked + ' раз, не ответил' : 'не спрашивали');
  const f = i.funnel;
  h += sec('Воронка');
  h += row('Счетов выставлено · оплачено', f.invoices + ' · ' + f.paid, f.invoices > f.paid ? '#FFC46B' : '#FFFFFF');
  if (f.stop) h += row('Последнее действие', F.esc(f.stop) + '<br><span style="color:#9A949E;font-weight:400;font-size:12px">' + F.time(f.stop_ts) + '</span>');
  h += f.unpaid.map(x => row('Неоплаченный счёт #' + x.id + '<br><span style="color:#9A949E;font-size:12px">' + F.esc(x.item) + ' · ' + F.time(x.ts) + '</span>', F.money(x.sum) + ' ₽ ' + (x.open ? '· ждёт' : '· истёк'), x.open ? '#FFC46B' : '#9A949E')).join('');
  if (f.nudges.length) h += f.nudges.map(x => row('Напоминание: ' + F.esc(x.name) + '<br><span style="color:#9A949E;font-size:12px">' + F.time(x.ts) + '</span>', x.bought ? 'купил' : 'не купил', x.bought ? '#4CE06A' : '#9A949E')).join('');
  if (f.events.length) h += sec('Последние шаги') + f.events.map(e => row(F.esc(e.name) + (e.app ? ' <span style="color:#9A949E">· мини-апп</span>' : ''), F.time(e.ts), '#C9C3CC')).join('');
  const b = i.habits;
  h += sec('Привычки');
  if (i.n) {
    h += row('Как платит', b.pay.map(x => F.esc(x.name) + ' ×' + x.n).join(', ') || '—');
    if (b.app + b.bot) h += row('Где покупает', 'бот ' + b.bot + ' · мини-апп ' + b.app);
    if (b.packs.length) h += row('Любимые пакеты', b.packs.map(x => F.int(x.stars) + ' ★ ×' + x.n).join(', '));
    h += row('Кому покупает', 'себе ' + b.self + ' · другим ' + b.other + (b.others_uniq ? ' (' + b.others_uniq + ' чел.)' : ''));
    if (b.premium) h += row('Premium', b.premium + ' раз');
  } else h += note('покупок нет');
  const g = i.given;
  h += sec('Что ему выдавали');
  h += row('Рулетка', g.spins_all ? g.spins_all + ' спинов' : 'не крутил');
  h += g.spins.map(x => row(F.esc(x.name), F.dm(x.ts), '#C9C3CC')).join('');
  if (g.disc_n) h += row('Покупок со скидкой', g.disc_n + ' · сэкономил ≈ ' + F.money0(g.saved) + ' ₽');
  if (g.bonus_stars) h += row('Бонусных звёзд получил', '+' + F.int(g.bonus_stars) + ' ★');
  h += row('Достижения', g.ach.length + ' из ' + g.ach_total + (g.ach.length ? ' · ' + F.esc(g.ach.join(', ')) : ''));
  h += g.free.map(x => row('Начислено на баланс · ' + F.esc(x.name), '+' + F.money(x.sum) + ' ₽ (' + x.n + ')', '#4CE06A')).join('');
  UI.sheet({ title: 'Аналитика · ' + u.name, html: h + '</div>' });
}
/* куда уходит маржа: наценка с продаж → скидки (уже в цене) → расходы → чистая прибыль (24.10.2026) */
const MARGIN_P = [['t', 'сегодня'], ['y', 'вчера'], ['7', '7 дней'], ['m', 'месяц'], ['a', 'всё время']];
async function showMargin(p) {
  p = p || 't';
  let d;
  try { d = await api('/admin/margin?p=' + p); } catch (e) { return UI.err(e); }
  const row = (a, b, c, sub) => `<div style="display:flex;align-items:baseline;gap:10px;padding:8px 2px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06);font-size:14px;line-height:1.4"><span style="flex:1;min-width:0;color:#C9C3CC">${a}${sub ? `<span style="display:block;font-size:12px;color:#6F6A73">${sub}</span>` : ''}</span><b style="text-align:right;white-space:nowrap;color:${c || '#FFFFFF'}">${b}</b></div>`;
  const sec = t => `<div style="font-size:12px;font-weight:700;color:#9A949E;margin:14px 0 4px">${t}</div>`;
  const pct = v => d.gross > 0 ? ' · ' + Math.round(v / d.gross * 100) + '%' : '';
  let h = `<div style="display:flex;gap:6px;flex-wrap:wrap">${MARGIN_P.map(([k, n]) => `<button type="button" data-mp="${k}" style="height:34px;padding:0 12px;border-radius:17px;border:0;font-family:inherit;font-size:13px;font-weight:700;cursor:pointer;background:${k === p ? 'linear-gradient(135deg,#FF8C27,#FCB825)' : '#221F26'};color:${k === p ? '#1A0E00' : '#C9C3CC'}">${n}</button>`).join('')}</div>`;
  h += sec('Наценка с продаж') + row('Выручка · ' + d.sales + ' продаж', F.money(d.revenue) + ' ₽') + (d.plus ? row('Grace Plus', '+' + F.money(d.plus) + ' ₽') : '')
    + (Math.abs(d.fx || 0) >= 0.5
      ? row('Себестоимость по курсу в цене', '−' + F.money(d.cost_mkt) + ' ₽', '#FF8A84', 'рынок + обычная переплата обменнику — так считается цена клиенту')
        + row('Курс TON', (d.fx >= 0 ? '+' : '−') + F.money(Math.abs(d.fx)) + ' ₽', d.fx >= 0 ? '#4CE06A' : '#FF8A84', 'TON куплен ' + (d.fx >= 0 ? 'дешевле' : 'дороже') + ', чем стоил в момент продажи' + (d.fx_partial ? ' · считается с 06.11' : ''))
      : row('Себестоимость (TON)', '−' + F.money(d.cost) + ' ₽', '#FF8A84'))
    + (d.api_n ? row('API-партнёры · ' + d.api_n + ' выдач', '+' + F.money(d.api) + ' ₽', null, 'наш процент сверху себестоимости') : '') + row('<b>Наценка</b>', F.money(d.gross) + ' ₽', '#FFC46B');
  h += sec('Расходы из наценки · ' + F.money(d.exp_total) + ' ₽' + pct(d.exp_total));
  h += d.expenses.length ? d.expenses.map(x => row(F.esc(x.name), '−' + F.money(x.sum) + ' ₽', '#FF8A84', x.n + ' шт.' + pct(x.sum))).join('') : '<div style="color:#9A949E;font-size:14px;padding:6px 2px">нет</div>';
  h += row('<b>Чистая прибыль</b>', (d.net >= 0 ? '+' : '−') + F.money(Math.abs(d.net)) + ' ₽', d.net >= 0 ? '#4CE06A' : '#FF8A84');
  h += sec('Скидки клиентам · ' + F.money(d.disc_total) + ' ₽') + '<div style="font-size:12px;color:#6F6A73;margin-bottom:4px">уже внутри цены — столько недополучили от полной цены</div>';
  h += d.discounts.length ? d.discounts.map(x => row(F.esc(x.name), F.money(x.sum) + ' ₽', '#FFC46B', x.n + ' заказ.')).join('') : '<div style="color:#9A949E;font-size:14px;padding:6px 2px">нет</div>';
  if (d.loss_n) {
    h += sec('Проданы почти в ноль или в минус · ' + d.loss_n);
    h += d.loss.map(x => row(F.esc(x.name) + ' · ' + (x.pm ? 'premium ' + x.pm + ' мес' : F.int(x.stars) + ' ★'), (x.margin >= 0 ? '+' : '−') + F.money(Math.abs(x.margin)) + ' ₽', x.margin >= 0 ? '#FFC46B' : '#FF8A84',
      'цена ' + F.money(x.price) + ' − себестоимость ' + F.money(x.cost) + ' · ' + F.esc(x.why))).join('');
  }
  UI.sheet({ title: 'Куда уходит маржа', html: h, onMount(bg, close) {
    bg.querySelectorAll('[data-mp]').forEach(b => b.onclick = () => { close(null); setTimeout(() => showMargin(b.dataset.mp), 380); });
  } });
}

/* календарь событий дня: золотой час, головоломка, турнир, акции, отложенные рассылки — запустить сейчас, перенести, отменить */
async function showEvents() {
  let d;
  try { d = await api('/admin/events_plan'); } catch (e) { return UI.err(e); }
  const hm = ts => ts ? F.time(ts).replace(/^.*?(\d\d:\d\d).*$/, '$1') : '—';
  const ST = { planned: ['по плану', '#FFC46B'], done: ['прошло / запущено', '#4CE06A'], none: ['сегодня не будет', '#9A949E'], off: ['выключено', '#9A949E'] };
  const btn = (attrs, t, red) => `<button type="button" ${attrs} style="height:34px;padding:0 12px;border-radius:12px;border:0;font-family:inherit;font-size:13px;font-weight:700;cursor:pointer;background:${red ? 'rgba(255,105,97,0.14)' : '#221F26'};color:${red ? '#FF8A84' : '#FFFFFF'}">${t}</button>`;
  let h = '';
  if (d.live.length) h += '<div style="font-size:12px;font-weight:700;color:#9A949E;margin:6px 0">Идёт сейчас</div>' + d.live.map(x => `<div style="padding:10px 2px;font-size:15px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06)"><b style="color:#4CE06A">● ${F.esc(x.name)}</b> <span style="color:#9A949E">до ${hm(x.ends)}</span></div>`).join('');
  h += '<div style="font-size:12px;font-weight:700;color:#9A949E;margin:14px 0 6px">Сегодня по плану</div>';
  h += d.events.map(e => { const s = ST[e.state] || ST.none;
    return `<div style="padding:10px 2px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06);display:flex;flex-direction:column;gap:8px"><div style="display:flex;align-items:baseline;gap:10px"><b style="flex:1;font-size:15px">${F.esc(e.name)}</b><span style="font-size:15px;font-weight:700">${e.at ? hm(e.at) : ''}</span><span style="font-size:12px;color:${s[1]}">${s[0]}</span></div>
      <div style="display:flex;gap:6px;flex-wrap:wrap">${btn(`data-ev="${e.kind}" data-act="now"`, 'запустить сейчас')}${e.state === 'planned' ? btn(`data-ev="${e.kind}" data-act="move"`, 'перенести') + btn(`data-ev="${e.kind}" data-act="cancel"`, 'отменить', true) : btn(`data-ev="${e.kind}" data-act="move"`, 'назначить на время')}</div></div>`; }).join('');
  if (d.flash.length) h += '<div style="font-size:12px;font-weight:700;color:#9A949E;margin:14px 0 6px">Акции</div>' + d.flash.map(x => `<div style="padding:8px 2px;font-size:14px">«${F.esc(x.name)}» −${F.num(x.pct)}% <span style="color:#9A949E">до ${F.time(x.ends)}</span></div>`).join('');
  if (d.posts.length) h += '<div style="font-size:12px;font-weight:700;color:#9A949E;margin:14px 0 6px">Отложенные рассылки</div>' + d.posts.map(x => `<div style="padding:10px 2px;display:flex;align-items:center;gap:8px;flex-wrap:wrap"><span style="flex:1;font-size:14px">${F.esc(x.key)} · ${F.time(x.at)}${x.status === 'running' ? ' · идёт' : ''}</span>${x.status === 'pending' ? btn(`data-post="${x.id}" data-act="move"`, 'перенести') + btn(`data-post="${x.id}" data-act="cancel"`, 'отменить', true) : ''}</div>`).join('');
  h += '<div style="font-size:12px;color:#6F6A73;margin-top:12px;line-height:1.4">время случайных событий на день выбирается в 00:00 мск; «запустить сейчас» — с рассылкой всем по обычным правилам (лимит уведомлений и активные за 14 дней)</div>';
  UI.sheet({ title: 'Календарь событий', html: h, onMount(bg, close) {
    bg.querySelectorAll('[data-act]').forEach(b => b.onclick = async () => {
      const act = b.dataset.act, body = b.dataset.post ? { kind: 'post', id: b.dataset.post, action: act } : { kind: b.dataset.ev, action: act };
      if (act === 'move') {
        close(null);
        const v = await UI.sheet({ title: 'На какое время?', text: 'сегодня, по москве (для рассылки — ближайшее такое время)', fields: [{ label: 'время', ph: '18:30' }], action: 'перенести' });
        if (!v || !v[0]) return;
        body.at = v[0];
      } else if (!(await UI.confirm(act === 'now' ? 'запустить сейчас?' : 'отменить на сегодня?'))) return;
      try { await api('/admin/events_plan', { body }); UI.toast('готово'); } catch (e) { return UI.err(e); }
      close(null); setTimeout(showEvents, 380);
    });
  } });
}

/* «5 букв» (02.11.2026): слова в настройках (мини-апп и десктоп) — добавить, удалить, загадывать / только как попытка */
function wordleGroupExtra(g, d) {
  if (g !== 'wordle' || !d.wordle_words) return { hasWords: false };
  return { hasWords: true, wordsText: 'Слова: загадываемых ' + F.int(d.wordle_words.answers) + ' · всего ' + F.int(d.wordle_words.total), openWords() { showWordleWords(); } };
}

async function showWordleWords(f = 'answer', q = '', page = 1) {
  let d;
  try { d = await api('/admin/wordle?f=' + f + '&q=' + encodeURIComponent(q) + '&page=' + page); } catch (e) { return UI.err(e); }
  const btn = (attrs, t, on) => `<button type="button" ${attrs} style="height:34px;padding:0 12px;border-radius:12px;border:0;font-family:inherit;font-size:13px;font-weight:700;cursor:pointer;background:${on ? 'linear-gradient(135deg,#FF8C27,#FCB825)' : '#221F26'};color:${on ? '#1A0E00' : '#FFFFFF'}">${t}</button>`;
  const pct = d.games7 ? Math.round(d.solved7 / d.games7 * 100) : 0, mx = Math.max(1, ...d.dist.map(x => x.c));
  let h = `<div style="display:flex;gap:8px;flex-wrap:wrap;font-size:13px;color:#9A949E">загадываемых <b style="color:#FFC46B">${F.int(d.answers)}</b> · всего в словаре <b style="color:#FFFFFF">${F.int(d.total)}</b></div>`;
  h += `<div style="margin-top:10px;padding:12px;border-radius:16px;background:#141217;border:0.5px solid rgba(255,255,255,0.07);font-size:13px;color:#C9C3CC">за 7 дней: игр <b style="color:#fff">${F.int(d.games7)}</b> · игроков <b style="color:#fff">${F.int(d.players7)}</b> · угадали <b style="color:#4CE06A">${pct}%</b>`
    + `<div style="display:flex;flex-direction:column;gap:4px;margin-top:8px">${d.dist.map(x => `<div style="display:flex;align-items:center;gap:8px"><span style="width:16px;color:#9A949E">${x.n}</span><span style="flex:1;height:14px;border-radius:4px;background:#221F26;overflow:hidden"><span style="display:block;height:100%;width:${x.c / mx * 100}%;background:#2E9E48"></span></span><span style="width:28px;text-align:right">${x.c}</span></div>`).join('')}</div></div>`;
  h += `<div style="margin-top:14px;font-size:12px;font-weight:700;color:#9A949E">Добавить слова</div>
    <textarea data-wadd rows="2" placeholder="через пробел или запятую: книга, ветер, замок" style="flex:none;min-height:76px;line-height:1.4;margin-top:6px;width:100%;box-sizing:border-box;border-radius:14px;border:0.5px solid rgba(255,255,255,0.12);background:#0F0D11;color:#fff;font-family:inherit;font-size:15px;padding:10px 12px;resize:vertical"></textarea>
    <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px">${btn('data-wact="add1"', '+ загадывать', true)}${btn('data-wact="add0"', '+ только как попытка')}${btn('data-wact="del"', 'удалить эти слова')}</div>
    <div style="font-size:11px;color:#6F6A73;margin-top:6px;line-height:1.4">«загадывать» — слово может выпасть игроку; «только как попытка» — его можно вводить, но загадано не будет. уже существующее слово просто переключится. 5 русских букв, ё = е</div>`;
  h += `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:16px">${btn('data-wf="answer"', 'Загадываемые', f === 'answer')}${btn('data-wf="extra"', 'Только попытки', f === 'extra')}${btn('data-wf="all"', 'Все', f === 'all')}</div>
    <input data-wq value="${F.esc(q)}" placeholder="поиск по началу слова" style="flex:none;margin-top:8px;width:100%;box-sizing:border-box;height:42px;border-radius:14px;border:0.5px solid rgba(255,255,255,0.12);background:#0F0D11;color:#fff;font-family:inherit;font-size:15px;padding:0 12px">
    <div style="font-size:12px;color:#9A949E;margin:8px 2px">найдено ${F.int(d.found)}${d.pages > 1 ? ' · стр. ' + d.page + ' из ' + d.pages : ''}</div>`;
  h += `<div style="display:flex;flex-wrap:wrap;gap:6px">${d.rows.map(r => `<span style="display:inline-flex;align-items:center;gap:4px;height:34px;padding:0 4px 0 10px;border-radius:12px;background:${r.answer ? 'rgba(46,158,72,0.16)' : '#1A171D'};border:0.5px solid ${r.answer ? 'rgba(46,158,72,0.5)' : 'rgba(255,255,255,0.08)'};font-size:15px;font-weight:700">${F.esc(r.w)}`
    + `<button type="button" data-wtog="${F.esc(r.w)}" data-on="${r.answer ? 0 : 1}" title="${r.answer ? 'не загадывать' : 'загадывать'}" style="width:26px;height:26px;border:0;border-radius:8px;background:transparent;color:${r.answer ? '#4CE06A' : '#6F6A73'};cursor:pointer;font-size:14px">★</button>`
    + `<button type="button" data-wdel="${F.esc(r.w)}" title="удалить" style="width:26px;height:26px;border:0;border-radius:8px;background:transparent;color:#FF8A84;cursor:pointer;font-size:15px">×</button></span>`).join('') || '<span style="color:#9A949E;font-size:14px">ничего не нашлось</span>'}</div>`;
  if (d.pages > 1) h += `<div style="display:flex;gap:6px;justify-content:center;margin-top:12px">${d.page > 1 ? btn('data-wp="' + (d.page - 1) + '"', '‹ назад') : ''}${d.page < d.pages ? btn('data-wp="' + (d.page + 1) + '"', 'дальше ›') : ''}</div>`;
  h += '<div style="font-size:11px;color:#6F6A73;margin-top:12px;line-height:1.4">★ зелёная — слово загадывается. удалённое слово нельзя будет ввести; у тех, кому оно уже загадано, игра доиграется</div>';
  UI.sheet({ title: '5 букв · слова', html: h, onMount(bg, close) {
    const reopen = (nf = f, nq = q, np = page) => { close(null); setTimeout(() => showWordleWords(nf, nq, np), 380); };
    const act = async (action, words, answer) => {
      try { const r = await api('/admin/wordle', { body: { action, words, answer } }); UI.toast((action === 'del' ? 'удалено: ' : 'готово: ') + r.done + (r.bad && r.bad.length ? ' · не подошли: ' + r.bad.join(', ') : '')); }
      catch (e) { return UI.err(e); }
      reopen();
    };
    bg.querySelectorAll('[data-wf]').forEach(b => b.onclick = () => reopen(b.dataset.wf, q, 1));
    bg.querySelectorAll('[data-wp]').forEach(b => b.onclick = () => reopen(f, q, +b.dataset.wp));
    const qi = bg.querySelector('[data-wq]'); let tq;
    if (qi) qi.oninput = () => { clearTimeout(tq); tq = setTimeout(() => reopen(f, qi.value.trim(), 1), 600); };
    bg.querySelectorAll('[data-wtog]').forEach(b => b.onclick = () => act('answer', b.dataset.wtog, b.dataset.on === '1'));
    bg.querySelectorAll('[data-wdel]').forEach(b => b.onclick = async () => { if (await UI.confirm('удалить слово «' + b.dataset.wdel + '»?')) act('del', b.dataset.wdel); });
    bg.querySelectorAll('[data-wact]').forEach(b => b.onclick = async () => {
      const ta = bg.querySelector('[data-wadd]'), v = ta ? ta.value.trim() : '';
      if (!v) return UI.toast('впишите слова', 'err');
      const a = b.dataset.wact;
      if (a === 'del' && !(await UI.confirm('удалить эти слова из словаря?'))) return;
      act(a === 'del' ? 'del' : 'add', v, a === 'add1');
    });
  } });
}

/* API-партнёры (25.10.2026): свой бот и платёжка у партнёра, мы выдаём звёзды по себестоимости + процент с его депозита в TON */
async function showApiPartners() {
  let d;
  try { d = await api('/admin/apip'); } catch (e) { return UI.err(e); }
  const row = (a, b, c) => `<div style="display:flex;align-items:baseline;gap:10px;padding:7px 2px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06);font-size:14px;line-height:1.4"><span style="flex:1;min-width:0;color:#9A949E">${a}</span><b style="text-align:right;color:${c || '#FFFFFF'}">${b}</b></div>`;
  const btn = (attrs, t, red) => `<button type="button" ${attrs} style="height:36px;padding:0 12px;border-radius:12px;border:0;font-family:inherit;font-size:13px;font-weight:700;cursor:pointer;background:${red ? 'rgba(255,105,97,0.14)' : '#221F26'};color:${red ? '#FF8A84' : '#FFFFFF'}">${t}</button>`;
  let h = `<button type="button" data-apnew style="height:50px;border-radius:25px;border:0;background:linear-gradient(135deg,#FF8C27,#FCB825);color:#1A0E00;font-family:inherit;font-size:16px;font-weight:800;cursor:pointer">+ Новый API-партнёр</button>`;
  if (!d.rows.length) h += '<div style="color:#9A949E;font-size:14px;padding:10px 2px">пока никого — создайте первого: владелец (@ник или id человека, который запускал grace), @бот партнёра и процент сверху себестоимости</div>';
  for (const p of d.rows) {
    h += `<div style="margin-top:14px;padding:12px;border-radius:16px;background:#141217;border:0.5px solid rgba(255,255,255,0.07)">
      <div style="display:flex;align-items:baseline;gap:8px;flex-wrap:wrap"><a href="https://t.me/${F.esc(p.bot)}" style="font-size:17px;font-weight:700;color:#FFC46B">@${F.esc(p.bot)}</a>
      <span style="font-size:13px;color:${p.status === 'active' ? '#4CE06A' : '#FF8A84'}">${p.status === 'active' ? 'работает' : 'заблокирован'}</span></div>`;
    h += row('Владелец', F.esc(p.owner)) + row('Депозит', F.num(p.balance, 4) + ' TON · ≈ ' + F.money0(p.balance_rub) + ' ₽', '#FFC46B')
      + row('Процент · лимит', F.num(p.fee) + '% · ' + p.rate + ' заказов/мин') + row('Выдач · звёзд', F.int(p.orders) + ' · ' + F.int(p.stars) + ' ★' + (p.failed ? ' · отказов ' + p.failed : ''))
      + row('Оборот (списано)', F.num(p.turnover_ton, 3) + ' TON · ≈ ' + F.money0(p.turnover_rub) + ' ₽') + row('За 30 дней', F.int(p.orders30) + ' · ≈ ' + F.money0(p.turnover30_rub) + ' ₽')
      + row('Пополнено всего', F.num(p.deposits, 3) + ' TON') + row('Наш доход', (p.our_profit >= 0 ? '+' : '') + F.money(p.our_profit) + ' ₽', p.our_profit >= 0 ? '#4CE06A' : '#FF8A84')
      + row('Ключей · уведомления', p.keys + ' · ' + (p.webhook ? 'адрес задан' : 'нет адреса')) + row('Последний заказ', p.last ? F.time(p.last) : '—');
    h += `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px">${btn(`data-ap="${p.id}" data-k="fee" data-v="${p.fee}"`, 'процент')}${btn(`data-ap="${p.id}" data-k="rate" data-v="${p.rate}"`, 'лимит')}${btn(`data-ap="${p.id}" data-k="adjust"`, 'баланс ±')}${btn(`data-ap="${p.id}" data-k="bot" data-v="${F.esc(p.bot)}"`, 'бот')}${btn(`data-ap="${p.id}" data-k="status" data-v="${p.status === 'active' ? 'blocked' : 'active'}"`, p.status === 'active' ? 'заблокировать' : 'разблокировать', p.status === 'active')}${btn(`data-apdel="${p.id}" data-bal="${p.balance}" data-bot="${F.esc(p.bot)}"`, 'удалить', true)}</div></div>`;
  }
  h += '<div style="font-size:12px;color:#6F6A73;margin-top:12px;line-height:1.45">депозит в TON, пополнение через cryptobot (от 1 TON, невозвратный). заказ списывает себестоимость (цена fragment + сеть) + процент. наш доход = списано − реально ушло TON, по курсу на момент выдачи; он уже в чистой прибыли. кабинет партнёра — сайт /panel-api, документация — /docs-api</div>';
  const reopen = close => { close(null); setTimeout(showApiPartners, 380); };
  UI.sheet({ title: 'API-партнёры', html: h, onMount(bg, close) {
    bg.querySelector('[data-apnew]').onclick = async () => {
      close(null);
      const v = await UI.sheet({ title: 'Новый API-партнёр', text: 'владелец должен был запускать grace — ему придёт сообщение со ссылкой на кабинет', fields: [
        { label: 'владелец: @ник или id', ph: '@username' }, { label: 'бот партнёра', ph: '@his_stars_bot' }, { label: 'процент сверху себестоимости', ph: '5', value: String(d.fee), numeric: true }], action: 'создать' });
      if (!v) return;
      try { await api('/admin/apip', { body: { owner: v[0], bot: v[1], fee: v[2] } }); UI.toast('партнёр создан'); } catch (e) { UI.err(e); }
      setTimeout(showApiPartners, 380);
    };
    bg.querySelectorAll('[data-apdel]').forEach(b => b.onclick = async () => {
      const bal = Number(b.dataset.bal) || 0;
      if (!(await UI.confirm('удалить @' + b.dataset.bot + '? ключи сразу перестанут работать, неоплаченные счета отменятся' + (bal > 0 ? ', остаток депозита ' + F.num(bal, 4) + ' TON сгорит (он невозвратный)' : '') + '. история заказов останется в отчётах'))) return;
      try { await api('/admin/apip/' + b.dataset.apdel + '/delete', { body: {} }); UI.toast('партнёр удалён'); } catch (e) { return UI.err(e); }
      reopen(close);
    });
    bg.querySelectorAll('[data-ap]').forEach(b => b.onclick = async () => {
      const id = b.dataset.ap, k = b.dataset.k, body = {};
      if (k === 'status') {
        if (!(await UI.confirm(b.dataset.v === 'blocked' ? 'заблокировать? его ключи перестанут работать, новые заказы — отказ' : 'разблокировать?'))) return;
        body.status = b.dataset.v;
      } else {
        close(null);
        const meta = { fee: ['Процент сверху себестоимости', '5', true], rate: ['Лимит заказов в минуту', '10', true], bot: ['Юзернейм бота', '@bot', false] }[k];
        const v = k === 'adjust'
          ? await UI.sheet({ title: 'Изменить депозит', text: 'в TON: плюс — начислить, минус — списать. пишется в журнал депозита партнёра', fields: [{ label: 'сумма, TON', ph: '+1.5 или -0.2', numeric: true }, { label: 'причина', ph: 'компенсация' }], action: 'применить' })
          : await UI.sheet({ title: meta[0], fields: [{ label: meta[0].toLowerCase(), ph: meta[1], value: b.dataset.v || '', numeric: meta[2] }], action: 'сохранить' });
        if (!v || !v[0]) return setTimeout(showApiPartners, 380);
        if (k === 'adjust') { body.adjust = v[0].replace('+', ''); body.note = v[1]; } else body[k] = v[0];
      }
      try { await api('/admin/apip/' + id, { body }); UI.toast('сохранено'); } catch (e) { UI.err(e); }
      if (k === 'status') reopen(close); else setTimeout(showApiPartners, 380);
    });
  } });
}

/* партнерские боты клиента: оборот, заработок партнера, наш доход, настройки */
/* блокировка с причиной, разблокировка, удаление партнёрского бота (карточка клиента и вкладка «Партнёры») */
async function pbAction(b, owner, kind, done) {
  let reason = '';
  if (kind === 'block' || kind === 'delete') {
    const warn = kind === 'delete' ? 'Бот остановится, токен сотрётся, в списках его не будет, подключить его снова нельзя. История продаж и выплат останется.'
      + (b.avail > 0 ? ' Невыведенный заработок партнёра ' + F.money(b.avail) + ' ₽ сгорит.' : '') : 'Бот перестанет отвечать и продавать, мини-апп с его меткой не откроется. Разблокировать можно в любой момент.';
    const v = await UI.sheet({ title: (kind === 'delete' ? 'Удалить' : 'Заблокировать') + ' @' + b.username, text: warn + ' Причину увидит владелец бота.',
      fields: [{ label: 'Причина', ph: 'например, спам в рассылке' }], action: kind === 'delete' ? 'Удалить бота' : 'Заблокировать' });
    if (!v) return;
    reason = String(v[0] || '').trim();
    if (!reason) { UI.toast('укажите причину'); return; }
  } else if (!(await UI.confirm('Разблокировать @' + b.username + '? Бот снова начнёт работать, владельцу придёт сообщение.'))) return;
  const body = kind === 'delete' ? { bot: b.id, delete: true, reason } : { bot: b.id, on: kind === 'block', reason };
  if (await userAction(owner, 'pb_block', body, kind === 'delete' ? 'бот удалён' : kind === 'block' ? 'бот заблокирован' : 'бот разблокирован')) done();
}
function showUserPartners(u, reload) {
  const list = u.partner_bots || []; if (!list.length) return;
  const row = (a, b, c) => `<div style="display:flex;align-items:baseline;gap:10px;padding:8px 2px;box-shadow:inset 0 -0.5px 0 rgba(255,255,255,0.06);font-size:14px;line-height:1.4"><span style="flex:1;min-width:0;color:#9A949E">${a}</span><b style="text-align:right;color:${c || '#FFFFFF'}">${b}</b></div>`;
  let h = '';
  for (const b of list) {
    h += `<div style="font-size:16px;font-weight:700;margin:14px 0 4px"><a href="https://t.me/${F.esc(b.username)}" style="color:#FFC46B">@${F.esc(b.username)}</a> <span style="font-size:13px;color:${b.status === 'active' ? '#4CE06A' : '#FF8A84'}">${b.status === 'active' ? 'работает' : b.status === 'blocked' ? 'заблокирован' : 'выключен (токен отозван)'}</span></div>`;
    h += row('Название', F.esc(b.name || '—')) + row('Подключён', F.date(b.created)) + row('Наценка партнёра', F.num(b.markup) + '%');
    h += row('Пользователей', F.int(b.users) + ' · новых через бота ' + F.int(b.regs)) + row('Покупателей', F.int(b.buyers));
    h += row('Покупок · оборот', F.int(b.orders) + ' · ' + F.money0(b.turnover) + ' ₽') + row('За 30 дней', F.int(b.orders30) + ' · ' + F.money0(b.turnover30) + ' ₽');
    h += row('Заработал партнёр', F.money(b.partner_earn) + ' ₽', '#FFC46B') + row('Выплачено · в заявках', F.money(b.paid) + ' · ' + F.money(b.pending) + ' ₽') + row('Доступно к выводу', F.money(b.avail) + ' ₽');
    h += row('Наш доход с бота', (b.our_profit >= 0 ? '+' : '') + F.money(b.our_profit) + ' ₽', b.our_profit >= 0 ? '#4CE06A' : '#FF8A84');
    h += row('Рулетка · копилка', (b.roulette ? 'вкл' : 'выкл') + ' · ' + (b.team ? 'вкл' : 'выкл')) + row('Канал', b.channel ? F.esc(b.channel) : 'не задан');
    if (b.status === 'blocked' && b.block_reason) h += row('Причина блокировки', F.esc(b.block_reason), '#FF8A84');
    if (can('danger')) h += `<div style="display:flex;gap:8px;margin-top:10px"><button type="button" data-pbact="${b.status === 'blocked' ? 'unblock' : 'block'}" data-bot="${b.id}" style="flex:1;height:44px;border:0;border-radius:14px;font-family:inherit;font-size:15px;font-weight:700;cursor:pointer;background:${b.status === 'blocked' ? 'rgba(50,215,75,0.14)' : 'rgba(255,140,39,0.16)'};color:${b.status === 'blocked' ? '#4CE06A' : '#FFC46B'}">${b.status === 'blocked' ? 'Разблокировать' : 'Заблокировать'}</button><button type="button" data-pbact="delete" data-bot="${b.id}" style="flex:1;height:44px;border:0;border-radius:14px;font-family:inherit;font-size:15px;font-weight:700;cursor:pointer;background:rgba(255,105,97,0.14);color:#FF8A84">Удалить бота</button></div>`;
  }
  h += '<div style="font-size:12px;color:#6F6A73;margin-top:10px;line-height:1.4">наш доход = оборот − себестоимость звёзд − заработок партнёра (без рефбонусов и комиссии платёжки, как в карточке заказа)</div>';
  UI.sheet({ title: 'Партнёрские боты · ' + u.name, html: h, onMount(bg, close) {
    bg.querySelectorAll('[data-pbact]').forEach(btn => btn.addEventListener('click', () => {
      const b = list.find(x => String(x.id) === btn.dataset.bot); if (!b) return;
      pbAction(b, u.id, btn.dataset.pbact, () => { close(null); if (reload) reload(); });
    }));
  } });
}
function userCardActions(self, u, reload) {
  const rk = u.risk || { level: 'none', score: 0, holds: [], reasons: [] };
  return {
    riskText: (rk.level === 'high' ? 'Риск высокий' : rk.level === 'mid' ? 'Риск средний' : 'Риск и журнал баланса') + (rk.score ? ' · ' + rk.score + ' б.' : '') + (rk.holds.length ? ' · бонусов ждёт ' + rk.holds.length : '') + (rk.frozen ? ' · заморожен' : ''),
    riskBg: rk.level === 'high' ? 'rgba(255,105,97,0.14)' : rk.level === 'mid' || rk.holds.length ? 'rgba(255,140,39,0.16)' : '#141217',
    riskFg: rk.level === 'high' ? '#FF8A84' : rk.level === 'mid' || rk.holds.length ? '#FFC46B' : '#FFFFFF',
    showRisk() { showUserRisk(u, reload); },
    showIns() { showUserInsights(u); },
    hasPb: !!(u.partner_bots && u.partner_bots.length), showPb() { showUserPartners(u, reload); },
    hasRef: !!u.ref_link, refText: 'Реф. ссылка: ' + String(u.ref_link || '').replace('https://', '') + ((u.ref_slugs || []).length > 1 ? ' · прежние: ' + u.ref_slugs.slice(1).join(', ') : ''),
    copyRef() { UI.copy(u.ref_link, 'реф. ссылка скопирована'); },
    pbText: (() => { const l = u.partner_bots || []; if (!l.length) return ''; const e = l.reduce((a, b) => a + b.partner_earn, 0), t = l.reduce((a, b) => a + b.turnover, 0);
      return 'Партнёрские боты (' + l.length + ') · оборот ' + F.money0(t) + ' ₽ · партнёру ' + F.money0(e) + ' ₽'; })(),
    refTermsBtn: 'реферальные условия: ' + (u.ref_pcts || []).join('% / ') + '% · ' + (u.ref_custom ? 'персональные' : 'автоматические'),
    async editRefTerms() {
      const rates = u.ref_pcts || [], custom = u.ref_custom;
      const v = await UI.sheet({ title: 'реферальные условия · ' + u.name,
        text: 'проценты с покупок приглашённых друзей (от 0 до 50). персональные ставки сохраняются независимо от grace plus и общих настроек. очистите оба поля, чтобы вернуть автоматические условия.',
        fields: [{ label: 'с первой покупки, %', numeric: true, value: String(rates[0] ?? '') },
                 { label: 'со следующих покупок, %', numeric: true, value: String(rates[1] ?? '') }], action: 'сохранить' });
      if (!v) return;
      const first = v[0].trim(), next = v[1].trim();
      const reset = first === '' && next === '';
      if (!reset && (first === '' || next === '')) { UI.toast('укажите оба процента'); return; }
      if (reset && !custom) return;
      if (await userAction(u.id, 'ref_terms', reset ? { reset: true } : { first, next }, reset ? 'автоматические условия восстановлены' : 'персональные условия сохранены')) reload();
    },
    plusBtn: 'Grace Plus: ' + (u.plus && u.plus.active ? 'до ' + F.date(u.plus.until) + (u.plus.auto ? ' · автопродление' : '') : 'нет'),
    async grantPlus() {
      const v = await UI.sheet({ title: 'Grace Plus для ' + u.name, text: (u.plus && u.plus.active ? 'Сейчас активен до ' + F.date(u.plus.until) + '. ' : 'Сейчас не активен. ') + 'Сколько дней подарить (добавится к текущему сроку)? 0 — снять подписку.', fields: [{ label: 'Дней', numeric: true, ph: 'например, 30' }], action: 'Применить' });
      if (v && v[0] !== '' && await userAction(u.id, 'plus', { days: v[0] }, 'готово')) reload();
    },
    ...insHead(u),
    canManage: can('clients_manage'), canDanger: can('danger'), canRole: can('roles') && !u.is_admin && G.me && Number(G.me.id) !== Number(u.id),
    roleBtn: 'Роль в сервисе: ' + (u.role_name || 'нет'),
    async openRole() {
      const roles = await api('/admin/team').then(r => r.roles).catch(e => { UI.err(e); return null; });
      if (!roles) return;
      const rows = roles.filter(r => r.key !== 'owner').map(r => `<button type="button" data-role="${r.key}" style="text-align:left;border:0;border-radius:16px;padding:12px 14px;background:${u.role === r.key ? 'rgba(255,140,39,0.18)' : '#1D1A21'};color:#fff;font-family:inherit;cursor:pointer;display:flex;flex-direction:column;gap:3px"><span style="font-size:16px;font-weight:700">${F.esc(r.name)}${u.role === r.key ? ' · сейчас' : ''}</span><span style="font-size:12px;color:#9A949E;line-height:1.35">${F.esc(r.desc)}</span></button>`).join('')
        + (u.role ? '<button type="button" data-role="" style="border:0;border-radius:16px;height:46px;background:rgba(255,105,97,0.14);color:#FF8A84;font-family:inherit;font-size:15px;font-weight:700;cursor:pointer">Снять роль</button>' : '');
      const chosen = await new Promise(resolve => {
        UI.sheet({ title: 'Роль для ' + u.name, text: 'Сотрудник получит сообщение от бота и увидит админку по правам роли.', html: '<div style="display:flex;flex-direction:column;gap:8px">' + rows + '</div>',
          onMount(bg, close) { bg.addEventListener('click', e => { const b = e.target.closest('button[data-role]'); if (b) { resolve(b.dataset.role); close(null); } }); } }).then(() => resolve(undefined));
      });
      if (chosen === undefined) return;
      if (await userAction(u.id, 'role', { role: chosen || null }, chosen ? 'роль выдана' : 'роль снята')) reload();
    },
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
    ...warnVals(u, reload),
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

/* предупреждения: WARN_LIMIT действующих — бан (сервер блокирует сам) */
function warnVals(u, reload) {
  const all = u.warns || [], act = all.filter(w => !w.revoked), lim = u.warn_limit || 2;
  const canW = can('clients_manage') && !u.is_admin && (!u.role || can('roles'));
  return {
    hasWarns: act.length > 0, canWarn: canW, blocked: !!u.blocked, blockReason: u.block_reason || 'без причины',
    warnLine: 'Предупреждения ' + act.length + ' из ' + lim + ': ' + act.map(w => F.dm(w.ts) + ' — ' + w.reason).join('; '),
    warnBtn: 'Предупреждения: ' + act.length + ' из ' + lim + (all.length > act.length ? ' · снято ' + (all.length - act.length) : ''),
    async showWarns() {
      const row = w => `<div style="border-radius:16px;padding:12px 14px;background:#1D1A21;display:flex;flex-direction:column;gap:6px;opacity:${w.revoked ? 0.55 : 1}">
        <div style="font-size:12px;color:#9A949E">${F.esc(F.date(w.ts))} · ${F.esc(w.by_name)}${w.revoked ? ' · снято ' + F.esc(F.dm(w.revoked)) : ''}</div>
        <div data-raw style="font-size:14px;line-height:1.4;color:#fff">${F.esc(w.reason)}</div>
        ${!w.revoked && canW ? `<button type="button" data-unwarn="${w.id}" style="align-self:flex-start;border:0;border-radius:12px;height:34px;padding:0 14px;background:rgba(50,215,75,0.14);color:#4CE06A;font-family:inherit;font-size:13px;font-weight:700;cursor:pointer">Снять</button>` : ''}</div>`;
      const next = act.length + 1 >= lim ? 'Следующее предупреждение сразу заблокирует аккаунт.' : 'После ' + lim + ' предупреждений аккаунт блокируется автоматически.';
      const html = '<div style="display:flex;flex-direction:column;gap:8px">' + (all.length ? all.slice().reverse().map(row).join('') : '<div style="color:#9A949E;font-size:14px">предупреждений не было</div>')
        + (canW && !u.blocked ? '<button type="button" data-warnnew="1" style="margin-top:4px;border:0;border-radius:16px;height:46px;background:rgba(255,105,97,0.14);color:#FF8A84;font-family:inherit;font-size:15px;font-weight:700;cursor:pointer">Выдать предупреждение</button>' : '') + '</div>';
      const pick = await new Promise(resolve => {
        UI.sheet({ title: 'Предупреждения · ' + u.name, text: (u.blocked ? 'Аккаунт заблокирован. Снятие предупреждения блокировку не снимает. ' : '') + next, html,
          onMount(bg, close) { bg.addEventListener('click', e => { const b = e.target.closest('button[data-unwarn],button[data-warnnew]'); if (b) { resolve(b.dataset.unwarn ? { un: b.dataset.unwarn } : { add: 1 }); close(null); } }); } }).then(() => resolve(null));
      });
      if (!pick) return;
      if (pick.un) {
        if (await UI.confirm('Снять это предупреждение? Клиент получит сообщение.') && await userAction(u.id, 'unwarn', { id: pick.un }, 'предупреждение снято')) reload();
        return;
      }
      const v = await UI.sheet({ title: 'Предупреждение', text: 'Причину увидит пользователь. ' + next, fields: [{ label: 'Причина', textarea: true, ph: 'например, накрутка рефералов — нарушение оферты' }], action: act.length + 1 >= lim ? 'Выдать и заблокировать' : 'Выдать', danger: true });
      if (v && v[0].trim() && await userAction(u.id, 'warn', { reason: v[0] }, act.length + 1 >= lim ? 'выдано, аккаунт заблокирован' : 'предупреждение выдано')) reload();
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
    if (st.pcreating) return;
    if (!code || isNaN(pv) || isNaN(uses)) return UI.toast('заполните сумму, активации и код', 'err');
    scr.setState({ pcreating: true });
    try {
      const r = await api('/admin/promo', { body: { type: st.ptype, value: pv, uses, code, deadline: st.pdeadline || '' } });
      UI.toast('промокод создан');
      UI.copy(r.link, 'ссылка на промокод скопирована');
      scr.setState({ sheet: null, pval: '', puses: '', pcode: '', pdeadline: '' });
      scr.d = await api('/admin/marketing'); App.schedule();
      return true;
    } catch (e) { UI.err(e); }
    finally { scr.setState({ pcreating: false }); }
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
  OWNER_AT_COST: { t: 'Владельцы покупают по себестоимости', toggle: true, g: 'markup' },
  PB_OUR_MARKUP: { t: 'Наша наценка в партнёрских ботах (к себестоимости)', step: 0.5, g: 'markup' },
  SURGE_MIN_ORDERS: { t: 'Всплеск: заказов за окно', step: 1, g: 'markup' },
  SURGE_WINDOW: { t: 'Всплеск: размер окна', step: 5, g: 'markup' },
  SURGE_HOLD: { t: 'Всплеск: сколько держится надбавка', step: 10, g: 'markup' },
  SURGE_PCT: { t: 'Всплеск: размер надбавки', step: 0.5, g: 'markup' },
  VOL_SMALL_MAX: { t: 'Мелкий заказ: до скольки звёзд', step: 10, g: 'markup' },
  VOL_SMALL_ADJ: { t: 'Мелкий заказ: поправка к наценке', step: 0.5, g: 'markup' },
  VOL_BIG_MIN: { t: 'Крупный заказ: от скольки звёзд', step: 100, g: 'markup' },
  VOL_BIG_ADJ: { t: 'Крупный заказ: поправка к наценке', step: 0.5, g: 'markup' },
  PREMIUM_MARKUP: { t: 'Наценка на Telegram Premium', step: 0.5, g: 'markup' },
  WEEKEND_ADD: { t: 'Надбавка к наценке в выходные (сб–вс, 0 — выкл)', step: 0.5, g: 'markup' },
  PRICE_BY_COST_RATE: { t: 'Цены клиентам по курсу закупки TON (выкл — по рыночному)', toggle: true, g: 'markup' },
  COST_RATE_FLOAT: { t: 'Курс закупки TON плавает с рынком: рынок + средняя переплата обменнику (выкл — фиксированный средний)', toggle: true, g: 'markup' },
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
  LOW_WALLET_STARS: { t: 'Наценка 30%, если кошелька хватает меньше чем на', step: 50, g: 'limits' },
  USDT_PAY: { t: 'Оплата fragment в USDT: 0 — только TON, 1 — что дешевле по курсу закупки, 2 — сначала USDT', step: 1, g: 'limits' },
  WORDLE_ON: { t: 'Игра «5 букв»', toggle: true, g: 'wordle' },
  WORDLE_GAMES: { t: 'Игр за 24 часа', step: 1, g: 'wordle' },
  WORDLE_BUY_BONUS_MAX: { t: 'Доп. игр за покупки звёзд за 24 ч (+1 за покупку, не больше)', step: 1, g: 'wordle' },
  WORDLE_ATTEMPTS: { t: 'Попыток в игре', step: 1, g: 'wordle' },
  WORDLE_TOP_MAX: { t: 'Лучший приз — если угадал не позже попытки №', step: 1, g: 'wordle' },
  WORDLE_PCT_TOP: { t: 'Лучший приз — скидка', step: 0.5, g: 'wordle' },
  WORDLE_MID_MAX: { t: 'Средний приз — не позже попытки №', step: 1, g: 'wordle' },
  WORDLE_PCT_MID: { t: 'Средний приз — скидка', step: 0.5, g: 'wordle' },
  WORDLE_STARS: { t: 'За последние попытки — бонусных звёзд к покупке', step: 1, g: 'wordle' },
  WORDLE_DISC_HOURS: { t: 'Сколько действует скидка', step: 1, g: 'wordle' },
  WORDLE_BONUS_CAP: { t: 'Не давать звёзды, если бонусных уже столько (0 — без предела)', step: 1, g: 'wordle' },
  GIFT_AUTOTOPUP: { t: 'Автопополнение звёзд для подарков', toggle: true, g: 'limits' },
  GIFT_TOPUP_STARS: { t: 'Автопополнение: звёзд за раз', step: 50, g: 'limits' },
  PLUS_PRICE: { t: 'Цена Grace Plus за 30 дней (для новых)', step: 10, g: 'plus' },
  PLUS_CASHBACK_PCT: { t: 'Grace Plus: кэшбэк с покупок звёзд', step: 0.5, g: 'plus' },
  PLUS_REF_FIRST_PCT: { t: 'Grace Plus: % с первой покупки друга', step: 0.5, g: 'plus' },
  PLUS_REF_NEXT_PCT: { t: 'Grace Plus: % с остальных покупок друга', step: 0.5, g: 'plus' },
  PLUS_CODES_N: { t: 'Grace Plus: промокодов другу в месяц', step: 1, g: 'plus' },
  PLUS_CODES_PCT: { t: 'Grace Plus: скидка по промокоду другу', step: 1, g: 'plus' },
  GOLDEN_PCT: { t: 'Золотой час: скидка', step: 1, g: 'events' },
  GOLDEN_MIN: { t: 'Золотой час: длительность', step: 5, g: 'events' },
  GOLDEN_CHANCE: { t: 'Золотой час: шанс, что будет сегодня (0–1)', step: 0.1, g: 'events' },
  EVENTS_EVERY_DAYS: { t: 'Головоломка и турнир: раз в сколько дней (1 — каждый день)', step: 1, g: 'events' },
  PUZZLE_PCT_SLIDE: { t: 'Головоломка: скидка за пятнашки', step: 1, g: 'events' },
  PUZZLE_PCT_LIGHTS: { t: 'Головоломка: скидка за «погасите звёзды»', step: 1, g: 'events' },
  PUZZLE_PCT_ROTATE: { t: 'Головоломка: скидка за поворот плиток', step: 1, g: 'events' },
  PUZZLE_MIN: { t: 'Головоломка: минут на сборку', step: 1, g: 'events' },
  PUZZLE_CHANCE: { t: 'Головоломка: шанс в свой день (0–1)', step: 0.1, g: 'events' },
  TTT_PCT: { t: 'Крестики-нолики: скидка победителю', step: 1, g: 'events' },
  TTT_MIN: { t: 'Крестики-нолики: длительность турнира', step: 5, g: 'events' },
  TTT_CHANCE: { t: 'Крестики-нолики: шанс в свой день (0–1)', step: 0.1, g: 'events' },
  TEAM_GOAL_STARS: { t: 'Цель недели: звёзд на всех', step: 500, g: 'events' },
  TEAM_GOAL_STEP: { t: 'Цель недели: рост после выполненной недели', step: 500, g: 'events' },
  TEAM_GOAL_PCT: { t: 'Цель недели: скидка участникам', step: 1, g: 'events' },
  NOTIFY_CAP: { t: 'Рекламных уведомлений человеку в сутки', step: 1, g: 'events' },
  EVENT_ACTIVE_DAYS: { t: 'О событиях писать тем, кто заходил за', step: 1, g: 'events' },
};
const CFG_GROUPS = { markup: 'Наценка и всплеск спроса', comp: 'Подстройка под конкурентов', ref: 'Реферальная программа', streak: 'Серия покупок и скидки', limits: 'Лимиты и пороги', plus: 'Grace Plus', events: 'События: золотой час, головоломка, турнир, цель недели', wordle: '5 букв' };
function cfgFmt(n) { const neg = n < 0; n = Math.abs(n); const s = (Math.round(n * 100) / 100).toString().split('.'); return (neg ? '−' : '') + s[0].replace(/\B(?=(\d{3})+(?!\d))/g, ' ') + (s[1] ? ',' + s[1] : ''); }
async function saveSettings(payload) { const r = await api('/admin/settings', { body: payload }); if (r.errors && r.errors.length) throw new Error(r.errors[0]); return r; }

class AdminSettings extends Screen {
  constructor(p) { super(p); this.state = { edit: null, draft: '', toast: 0, toastText: '' }; }
  async load() { const [d, hm] = await Promise.all([api('/admin/settings'), api('/admin/heatmap?days=30').catch(() => null)]); this.d = d; this.hm = hm; this.orig = JSON.parse(JSON.stringify(d.fields)); }
  showToast(text) { const id = Date.now(); this.setState({ toast: id, toastText: text }); this.later(2200, () => { if (this.state.toast === id) this.setState({ toast: 0 }); }); }
  async refresh() { try { const d = await api('/admin/settings'); this.d = d; App.schedule(); } catch (e) { } }
  renderVals() {
    const self = this, st = this.state, d = this.d;
    const open = e => { UI.haptic('select'); self.setState({ edit: e, draft: String(e.cur).replace('.', ',') }); };
    const groups = Object.keys(CFG_GROUPS).map(g => ({
      name: CFG_GROUPS[g], ...wordleGroupExtra(g, d),
      items: Object.keys(CFG_DEF).filter(k => CFG_DEF[k].g === g && d.fields[k]).map(k => {
        const f = CFG_DEF[k], fv = d.fields[k], val = fv.value;
        if (f.toggle) {
          return { title: f.t, isToggle: true, isNum: false, changed: false, swBg: val ? GRAD : '#3A3540', swKnob: val ? '22px' : '2px',
            async edit() { UI.haptic('select'); fv.value = val ? 0 : 1; App.schedule(); try { await saveSettings({ cfg: { [k]: val ? 0 : 1 } }); self.showToast(f.t + (val ? ': выключено' : ': включено')); self.refresh(); } catch (e) { fv.value = val; UI.err(e); App.schedule(); } } };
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
      autoText: d.hours_auto ? 'Авто в 00:00: вкл' : 'Авто в 00:00: выкл', autoColor: d.hours_auto ? '#4CE06A' : '#9A949E',
      async toggleAuto() {
        const on = !d.hours_auto;
        if (on && !(await UI.confirm('Каждую ночь в 00:00 по москве расписание наценки по часам будет пересчитываться по покупкам за 30 дней (если их не меньше 100). Ручные правки расписания перезапишутся. Включить?'))) return;
        try { await saveSettings({ hours_auto: on }); d.hours_auto = on; self.showToast(on ? 'Автонастройка включена' : 'Автонастройка выключена'); self.refresh(); } catch (er) { UI.err(er); }
      },
      async suggestHours() {
        let r; try { r = await api('/admin/hours_suggest'); } catch (er) { return UI.err(er); }
        if (!r.enough) return UI.toast('мало данных: ' + r.total + ' покупок за 30 дней, нужно ' + r.need, 'err');
        if (!r.changed) return UI.toast('расписание уже совпадает со статистикой');
        const lines = r.hours.map((v, h) => ({ v, h, c: r.current[h] })).filter(x => x.v !== x.c).map(x => String(x.h).padStart(2, '0') + ':00 ' + (x.c > 0 ? '+' : '') + x.c + ' → ' + (x.v > 0 ? '+' : '') + x.v).join(', ');
        if (!(await UI.confirm('Подобрать наценку по часам по ' + r.total + ' покупкам за 30 дней? Изменится ' + r.changed + ' ' + F.plural(r.changed, 'час', 'часа', 'часов') + ': ' + lines + '. Применится сразу.'))) return;
        try { await saveSettings({ hours: r.hours }); d.hours = r.hours.slice(); self.showToast('Расписание обновлено'); self.refresh(); } catch (er) { UI.err(er); }
      },
      async resetHours() {
        if (!(await UI.confirm('Сбросить расписание наценки по часам к стандартному?'))) return;
        try { await saveSettings({ hours: d.hours_default }); d.hours = d.hours_default.slice(); self.showToast('Расписание сброшено'); self.refresh(); } catch (er) { UI.err(er); }
      },
      hours, comps, groups,
      heat: (() => {
        const hm = self.hm; if (!hm) return [];
        const DS = ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс'], mx = Math.max(1, ...hm.grid.flat());
        const out = [{ lbl: '', bg: 'transparent' }].concat(Array.from({ length: 24 }, (_, h) => ({ lbl: h % 6 ? '' : String(h).padStart(2, '0'), bg: 'transparent' })));
        hm.grid.forEach((row, di) => { out.push({ lbl: DS[di], bg: 'transparent' }); row.forEach(n => out.push({ lbl: '', bg: n ? 'rgba(255,140,39,' + (0.15 + 0.85 * n / mx).toFixed(2) + ')' : 'rgba(255,255,255,0.04)' })); });
        return out;
      })(), heatTotal: self.hm ? self.hm.total : 0,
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

/* ---------- поддержка: список обращений и диалог (то же, что в десктопе, но под телефон) ---------- */
class AdminSupport extends Screen {
  constructor(p) { super(p); this.state = { f: 'open' }; }
  async load() { this.d = await api('/admin/tickets'); this.every(5000, async () => { try { this.d = await api('/admin/tickets'); App.schedule(); } catch (e) { } }); }
  renderVals() {
    const self = this, st = this.state, d = this.d, openN = d.rows.filter(t => t.status === 'open').length;
    const list = d.rows.filter(t => st.f === 'all' || t.status === 'open');
    return {
      headLine: openN ? openN + ' ' + F.plural(openN, 'открытое', 'открытых', 'открытых') : 'всё закрыто',
      chips: [['open', 'Открытые · ' + openN], ['all', 'Все · ' + d.rows.length]].map(([k, l]) => ({ label: l, bg: k === st.f ? GRAD : '#141217', fg: k === st.f ? '#1A0E00' : '#FFFFFF', pick() { UI.haptic('select'); self.setState({ f: k }); } })),
      rows: list.map(t => {
        const open = t.status === 'open';
        const tag = !open ? ['закрыто', '#6F6A73'] : t.last_side === 'user' ? ['ждёт ответа', '#FFB340'] : ['ждём клиента', '#9A949E'];
        const txt = (t.last_text || 'нет сообщений').replace(/\s+/g, ' ');
        return { href: 'Ticket.dc.html?id=' + t.id, label: t.label, when: F.ago(t.last), preview: txt.length > 90 ? txt.slice(0, 90) + '…' : txt, tag: tag[0], tagFg: tag[1] };
      }),
      empty: !list.length,
    };
  }
}

class AdminTicket extends Screen {
  constructor(p) { super(p); this.state = { busy: false }; this.draft = ''; }
  async load() { this.c = await api('/admin/tickets/' + this.params.id); this.every(4000, () => this.refresh()); }
  async refresh() { try { this.c = await api('/admin/tickets/' + this.params.id); App.schedule(); } catch (e) { } }
  afterRender() {
    const box = document.querySelector('[data-chat]');
    if (!box || !this.c) return;
    const key = this.c.messages.length;
    if (key === this._n) return;
    this._n = key; box.scrollTop = box.scrollHeight;
  }
  async send() {
    const text = (this.draft || '').trim();
    if (!text) return UI.toast('напишите ответ', 'err');
    if (this.state.busy) return;
    this.setState({ busy: true });
    const clear = () => { this.draft = ''; const ta = document.querySelector('[data-reply]'); if (ta) ta.value = ''; };
    try { await api('/admin/tickets/' + this.c.id + '/reply', { body: { text } }); clear(); UI.haptic('success'); }
    catch (e) { UI.err(e); if (/сохранено/.test(e.message)) clear(); }
    await this.refresh();
    if (this.alive) this.setState({ busy: false });
  }
  async closeIt() {
    if (!(await UI.confirm('Закрыть обращение? Топик в группе удалится, клиент получит уведомление.'))) return;
    try { await api('/admin/tickets/' + this.c.id + '/close', { method: 'POST' }); UI.toast('обращение закрыто'); await this.refresh(); } catch (e) { UI.err(e); }
  }
  renderVals() {
    const self = this, c = this.c, open = c.status === 'open';
    return {
      label: c.label, status: open ? 'открыто' : 'закрыто', stFg: open ? '#4CE06A' : '#9A949E', stBg: open ? 'rgba(50,215,75,0.14)' : 'rgba(142,142,147,0.12)',
      sub: 'id ' + c.id + ' · создано ' + F.date(c.created), canClose: open, canReply: open, close() { self.closeIt(); },
      msgs: c.messages.map(m => { const user = m.side === 'user'; return { justify: user ? 'flex-start' : 'flex-end', bg: user ? '#1D1A21' : GRAD, fg: user ? '#E6E1EA' : '#1A0E00', who: user ? 'клиент' : 'поддержка', time: F.time(m.ts), text: m.text }; }),
      noMsgs: !c.messages.length,
      onDraft(e) { self.draft = e.target.value; }, send() { self.send(); }, sendOp: this.state.busy ? '0.5' : '1',
    };
  }
}

/* ---------- конкуренты: цены по ботам, сравнение с нашей, ступенчатый график ---------- */
class AdminCompetitors extends Screen {
  constructor(p) { super(p); this.state = { days: 7 }; }
  async load() { this.d = await api('/admin/competitors?days=' + this.state.days); this.every(60000, async () => { try { const days = this.state.days; const d = await api('/admin/competitors?days=' + days); if (days === this.state.days) { this.d = d; App.schedule(); } } catch (e) { } }); }
  async pick(days) { if (days === this.state.days) return; UI.haptic('select'); this.setState({ days }); try { this.d = await api('/admin/competitors?days=' + days); App.schedule(); } catch (e) { UI.err(e); } }
  renderVals() {
    const self = this, st = this.state, d = this.d;
    const span = Math.max(1, d.now - d.since), X = ts => Math.max(0, Math.min(100, (ts - d.since) / span * 100));
    const ourNowP = d.ours.length ? d.ours[d.ours.length - 1].price : null;
    const bots = d.bots.map(b => {
      const all = b.points.concat(d.ours).map(p => p.price);
      const lo = all.length ? Math.min(...all) : 0, hi = all.length ? Math.max(...all) : 0;
      const Y = p => hi > lo ? 92 - (p - lo) / (hi - lo) * 84 : 50;
      const last = b.last;
      const cmp = last != null && ourNowP != null ? (last < ourNowP ? 'дешевле нас на ' + F.num(ourNowP - last, 2) + ' ₽' : last > ourNowP ? 'дороже нас на ' + F.num(last - ourNowP, 2) + ' ₽' : 'цена как у нас') : 'нет свежей цены';
      let note = d.our_changes ? 'реакций на наши изменения: ' + b.reacted + ' из ' + d.our_changes : 'наших изменений цены за период не было';
      if (d.our_changes && b.avg_lag != null) note += ', обычно через ' + cmpLag(b.avg_lag);
      return { handle: b.handle, last: last != null ? F.num(last, 2) + ' ₽' : '—', cmp, cmpFg: last != null && ourNowP != null && last < ourNowP ? '#FF8A84' : '#4CE06A',
        dBot: cmpStepPath(b.points, X, Y), dOurs: cmpStepPath(d.ours, X, Y), note, changesTxt: 'сам сменил цену ' + b.changes + ' ' + F.plural(b.changes, 'раз', 'раза', 'раз') + ' за период' };
    });
    return {
      rangeTxt: d.since ? 'с ' + F.dm(d.since) + ' по ' + F.dm(d.now) : '',
      periods: CMP_PERIODS.map(v => ({ label: cmpPeriodLabel(v), bg: v === st.days ? GRAD : '#141217', fg: v === st.days ? '#1A0E00' : '#FFFFFF', pick() { self.pick(v); } })),
      ourNow: ourNowP != null ? F.num(ourNowP, 2) + ' ₽' : '—', ourChanges: F.int(d.our_changes), bots, noData: d.bots.every(b => !b.points.length),
    };
  }
}

/* ---------- журнал действий и команда ---------- */
const AUDIT_FG = ok => ok === 'ok' ? '#FFFFFF' : '#FF8A84';
function auditRow(e) {
  const bad = e.result !== 'ok';
  return { who: e.name + (e.role_name ? ' · ' + e.role_name : ''), when: F.time(e.ts), action: (bad ? '[' + e.result + '] ' : '') + e.action + (e.target ? ' · ' + e.target : ''),
    hasDetails: !!e.details, details: e.details, meta: e.src, fg: AUDIT_FG(e.result), result: e.result === 'ok' ? 'ок' : e.result,
    target: e.target, hasTarget: !!e.target, e_action: e.action };
}
/* ---------------- grace plus: статистика и подписчики (общее для мини-аппа и десктопа) ---------------- */
function plusTiles(s) {
  const t = (label, value, sub, fg) => ({ label, value, sub, fg: fg || '#FFFFFF' });
  const pl = (n, a, b, c) => F.int(n) + ' ' + F.plural(n, a, b, c);
  return [
    t('Подписчиков сейчас', F.int(s.active), s.active_auto + ' с автопродлением · ' + s.active_manual + ' без', '#FFC46B'),
    t('Регулярный доход в месяц', F.money0(s.mrr_auto) + ' ₽', 'от автопродлений · если продлят все: ' + F.money0(s.mrr_all) + ' ₽'),
    t('Выручка за 30 дней', F.money0(s.rev_30) + ' ₽', pl(s.pay_30, 'оплата', 'оплаты', 'оплат') + ' · за 7 дней ' + F.money0(s.rev_7) + ' ₽'),
    t('Всего получено', F.money0(s.rev_all) + ' ₽', pl(s.pay_all, 'оплата', 'оплаты', 'оплат') + ' от ' + pl(s.ever, 'подписчика', 'подписчиков', 'подписчиков')),
    t('Новых подписчиков', F.int(s.new_7) + ' за 7 дн.', F.int(s.new_30) + ' за 30 дней', '#4CE06A'),
    t('Ушли за 30 дней', F.int(s.churn_30), 'подписка закончилась и не продлена', s.churn_30 ? '#FF8A84' : '#FFFFFF'),
    t('Продления', s.renew_ok + ' / ' + s.renew_bad, 'удачных / неудачных автосписаний', s.renew_bad ? '#FFC46B' : '#FFFFFF'),
    t('Доля клиентов', F.num(s.share_users) + '%', F.num(s.share_buyers) + '% от тех, кто покупал звёзды'),
    t('Кэшбэк выдан', F.money0(s.cashback_all) + ' ₽', 'за 30 дней ' + F.money0(s.cashback_30) + ' ₽ (' + F.num(s.cashback_pct) + '% с покупок)'),
    t('Покупки подписчиков', F.int(s.buy30_n) + ' · ' + F.money0(s.buy30_sum) + ' ₽', 'за 30 дней у текущих подписчиков'),
    t('Скоро закончится', F.int(s.expiring_3d), 'в ближайшие 3 дня, из них с автопродлением ' + s.due_auto_3d, s.expiring_3d > s.due_auto_3d ? '#FFC46B' : '#FFFFFF'),
    t('Реферальная ставка plus', F.num(s.ref_first) + '% и ' + F.num(s.ref_next) + '%', 'вместо обычных ставок'),
  ];
}
function plusDays(s) {
  const mx = Math.max(1, ...s.days14.map(x => x.sum));
  return s.days14.map(x => ({ label: (x.today ? 'сегодня · ' : '') + x.dm, sum: x.n ? x.n + ' · ' + F.money0(x.sum) + ' ₽' : '—', w: Math.round(x.sum / mx * 100), fw: x.today ? 800 : 600, fg: x.today ? '#FFFFFF' : '#C9C3CC', lfg: x.sum ? '#FFC46B' : '#6F6A73' }));
}
function plusRows(d, open) {
  return d.rows.map(r => ({
    name: r.name, initial: F.initial(r.name), photo: r.av, bg: avatarBg(r.id),
    status: r.active ? 'до ' + F.dm(r.until) + ' · ' + (r.days_left < 1 ? 'меньше дня' : F.int(r.days_left) + ' дн.') : 'закончился ' + F.dm(r.until), fg: r.active ? '#4CE06A' : '#9A949E',
    auto: r.auto ? 'автопродление' + (r.card ? ' · ' + r.card : '') : (r.active ? 'без автопродления' : (r.fails ? 'не удалось списать' : 'не продлён')),
    paid: r.paid_n + ' ' + F.plural(r.paid_n, 'оплата', 'оплаты', 'оплат') + ' · ' + F.money0(r.paid_sum) + ' ₽', sub: r.renewals ? r.renewals + ' ' + F.plural(r.renewals, 'продление', 'продления', 'продлений') : 'без продлений',
    started: F.dm(r.started), open() { open(r); },
  }));
}
function plusChips(self, d, st) {
  const L = [['active', 'Активные'], ['auto', 'С автопродлением'], ['manual', 'Без автопродления'], ['ended', 'Истекшие'], ['all', 'Все']];
  return L.map(([k, l]) => ({ label: l + ' · ' + (d.counts[k] || 0), bg: k === st.f ? GRAD : '#141217', fg: k === st.f ? '#1A0E00' : '#FFFFFF', pick() { UI.haptic('select'); self.go({ f: k, page: 1 }); } }));
}
class AdminPlus extends Screen {
  constructor(p) { super(p); this.state = { f: 'active', q: '', page: 1 }; }
  url(st) { st = st || this.state; return '/admin/plus?f=' + st.f + '&q=' + encodeURIComponent(String(st.q).trim()) + '&page=' + st.page; }
  async load() { this.d = await api(this.url()); this.state.page = this.d.page; }
  async go(patch) {
    const next = Object.assign({}, this.state, patch);
    try { const d = await api(this.url(next)); if (!this.alive) return; this.d = d; this.setState(Object.assign(patch, { page: d.page })); } catch (e) { UI.err(e); }
  }
  search(el) { clearTimeout(this.qt); this.qt = setTimeout(() => { const q = el.value.trim(); if (q !== String(this.state.q).trim()) this.go({ q, page: 1 }); }, 350); }
  renderVals() {
    const self = this, st = this.state, d = this.d, s = d.stats;
    return Object.assign({
      headLine: F.int(s.active) + ' ' + F.plural(s.active, 'подписчик', 'подписчика', 'подписчиков') + ' · ' + F.money0(s.mrr_auto) + ' ₽/мес',
      tiles: plusTiles(s), days: plusDays(s), daysSum: F.money0(s.days14.reduce((a, x) => a + x.sum, 0)) + ' ₽ за 14 дн.',
      chips: plusChips(self, d, st), q: st.q, onQ(e) { self.search(e.target); },
      rows: plusRows(d, r => App.go('admin/User', { id: r.id })), empty: !d.rows.length,
    }, pagerVals(d.page, d.pages, d.found, d.per, n => self.go({ page: n })));
  }
}

/* ---------------- партнёрские боты: итоги, боты, заявки на вывод (общие для мини-аппа и десктопа) ---------------- */
function partnerTiles(s) {
  const t = (label, value, sub, fg) => ({ label, value, sub, fg: fg || '#FFFFFF' });
  return [
    t('Партнёрских ботов', F.int(s.active) + ' из ' + F.int(s.bots), F.int(s.owners) + ' ' + F.plural(s.owners, 'владелец', 'владельца', 'владельцев') + (s.off ? ' · отключено ' + s.off : '') + (s.blocked ? ' · заблокировано ' + s.blocked : ''), '#FFC46B'),
    t('Оборот за 30 дней', F.money0(s.turnover30) + ' ₽', F.int(s.orders30) + ' ' + F.plural(s.orders30, 'покупка', 'покупки', 'покупок') + ' · всего ' + F.money0(s.turnover) + ' ₽'),
    t('Наш доход', F.money0(s.our_profit) + ' ₽', 'оборот − себестоимость − доля партнёров', s.our_profit >= 0 ? '#4CE06A' : '#FF8A84'),
    t('Начислено партнёрам', F.money0(s.partner_earn) + ' ₽', 'выплачено ' + F.money0(s.paid) + ' ₽ · в заявках ' + F.money0(s.pending) + ' ₽'),
    t('К выплате сейчас', F.money0(s.pend_sum) + ' ₽', s.pend_n ? F.int(s.pend_n) + ' ' + F.plural(s.pend_n, 'заявка ждёт', 'заявки ждут', 'заявок ждут') + ' перевода' : 'новых заявок нет', s.pend_n ? '#FFC46B' : '#FFFFFF'),
    t('Доступно партнёрам', F.money0(s.avail) + ' ₽', 'ещё не выведено · вывод от ' + F.int(s.min_payout) + ' ₽'),
    t('Пользователей', F.int(s.users), F.int(s.buyers) + ' ' + F.plural(s.buyers, 'покупатель', 'покупателя', 'покупателей')),
    t('Продают', F.int(s.selling30) + ' ' + F.plural(s.selling30, 'бот', 'бота', 'ботов'), 'с покупками за 30 дней'),
    t('Средняя наценка', F.num(s.avg_markup) + '%', 'наценка партнёра сверху нашей цены, до ' + F.int(s.max_markup) + '%'),
    t('Рассылок', F.int(s.bcasts), 'отправили владельцы ботов'),
  ];
}
function pbAgo(ts) { const m = Math.max(0, (Date.now() / 1000 - ts) / 60); return m < 60 ? Math.round(m) + ' мин назад' : m < 2880 ? Math.round(m / 60) + ' ч назад' : Math.round(m / 1440) + ' дн. назад'; }
const PB_ST = { active: ['работает', 'rgba(50,215,75,0.16)', '#4CE06A'], off: ['отключён', 'rgba(142,142,147,0.16)', '#9A949E'], blocked: ['заблокирован', 'rgba(255,105,97,0.16)', '#FF8A84'] };
function partnerChips(self, d, st) {
  const n = { all: d.bots.length, active: d.bots.filter(b => b.status === 'active').length, selling: d.bots.filter(b => b.orders30).length, off: d.bots.filter(b => b.status !== 'active').length };
  return [['all', 'Все'], ['active', 'Работают'], ['selling', 'Продают'], ['off', 'Отключены']].map(([k, l]) => ({ label: l + ' · ' + n[k], bg: k === st.f ? GRAD : '#141217', fg: k === st.f ? '#1A0E00' : '#FFFFFF', pick() { UI.haptic('select'); self.setState({ f: k }); } }));
}
function partnerBots(d, st, open, reload) {
  const q = String(st.q || '').trim().toLowerCase().replace(/^@/, '');
  return d.bots.filter(b => (st.f === 'all' || (st.f === 'active' && b.status === 'active') || (st.f === 'selling' && b.orders30) || (st.f === 'off' && b.status !== 'active'))
      && (!q || ((b.username || '') + ' ' + (b.name || '') + ' ' + (b.owner_name || '') + ' ' + b.owner).toLowerCase().includes(q)))
    .map(b => {
      const s = PB_ST[b.status] || [b.status, '#221F26', '#C9C3CC'];
      const c = (k, v, sub, fg) => ({ k, v, s: sub, fg: fg || '#FFFFFF' });
      return {
        title: '@' + (b.username || b.id), initial: F.initial(b.name || b.username || '?'), bg: avatarBg(b.id), link: 'https://t.me/' + (b.username || ''),
        status: s[0], stBg: s[1], stFg: s[2], owner: b.owner_name,
        hasReason: b.status === 'blocked' && !!b.block_reason, reason: 'причина блокировки: ' + (b.block_reason || ''),
        canDanger: can('danger'), blockText: b.status === 'blocked' ? 'Разблокировать' : 'Заблокировать', blockFg: b.status === 'blocked' ? '#4CE06A' : '#FFC46B', blockBg: b.status === 'blocked' ? 'rgba(50,215,75,0.14)' : 'rgba(255,140,39,0.16)',
        block() { pbAction(b, b.owner, b.status === 'blocked' ? 'unblock' : 'block', reload); }, del() { pbAction(b, b.owner, 'delete', reload); },
        sub: (b.name ? b.name + ' · ' : '') + 'с ' + F.dm(b.created) + ' · рулетка ' + (b.roulette ? 'вкл' : 'выкл') + (b.channel ? ' · канал ' + b.channel : ''),
        cells: [
          c('Пользователи', F.int(b.users), F.int(b.buyers) + ' ' + F.plural(b.buyers, 'покупатель', 'покупателя', 'покупателей')),
          c('Покупки', F.int(b.orders), 'за 30 дн. ' + F.int(b.orders30)),
          c('Оборот', F.money0(b.turnover) + ' ₽', 'за 30 дн. ' + F.money0(b.turnover30) + ' ₽', '#FFC46B'),
          c('Наценка партнёра', F.num(b.markup) + '%', 'сверху нашей цены'),
          c('Партнёру', F.money0(b.partner_earn) + ' ₽', 'доступно ' + F.money0(b.avail) + (b.pending ? ' · в заявке ' + F.money0(b.pending) : '') + ' ₽'),
          c('Наш доход', F.money0(b.our_profit) + ' ₽', 'без рефбонусов', b.our_profit >= 0 ? '#4CE06A' : '#FF8A84'),
          c('Последняя продажа', b.last_sale ? pbAgo(b.last_sale) : '—', b.last_sale ? F.time(b.last_sale) : 'продаж не было'),
          c('Рассылки', F.int(b.bcasts), b.bcast_last ? 'последняя ' + F.dm(b.bcast_last) + ' · дошло ' + F.int(b.bcast_sent) : 'не делали'),
        ],
        open() { open(b); },
      };
    });
}
async function partnerPayout(p, approve, reload) {
  const sum = F.money(p.amount) + ' ₽';
  const ok = await UI.confirm(approve ? 'Отметить заявку #' + p.id + ' выплаченной? Сначала переведите ' + sum + ' по СБП: ' + p.details + '. Партнёру придёт сообщение «выплата отправлена».'
    : 'Отклонить заявку #' + p.id + '? ' + sum + ' снова станут доступны партнёру к выводу, ему придёт сообщение.');
  if (!ok) return;
  try { await api('/admin/partners/payout', { body: { id: p.id, approve } }); UI.toast(approve ? 'отмечено: выплачено' : 'заявка отклонена'); reload(); } catch (e) { UI.err(e); }
}
function partnerPays(d, reload) {
  return d.payouts.map(p => {
    const pend = p.status === 'pending';
    return { id: p.id, bot: p.bot, amount: F.money(p.amount) + ' ₽', details: p.details, who: 'владелец ' + p.owner_name, when: F.time(p.created),
      bg: pend ? 'rgba(255,140,39,0.08)' : '#1D1A21', border: pend ? 'rgba(255,165,58,0.4)' : 'rgba(255,255,255,0.04)',
      canAct: pend && can('danger'), done: !pend || !can('danger'),
      stText: pend ? 'ждёт решения владельца' : p.status === 'paid' ? 'выплачено ' + F.dm(p.decided) : 'отклонено ' + F.dm(p.decided),
      stFg: pend ? '#FFC46B' : p.status === 'paid' ? '#4CE06A' : '#9A949E',
      ok() { partnerPayout(p, true, reload); }, no() { partnerPayout(p, false, reload); } };
  });
}
function partnerVals(self, open) {
  const d = self.d, st = self.state, s = d.stats;
  const bots = partnerBots(d, st, open, () => self.reload());
  return {
    headLine: F.int(s.bots) + ' ' + F.plural(s.bots, 'бот', 'бота', 'ботов') + ' · оборот ' + F.money0(s.turnover) + ' ₽ · наш доход ' + F.money0(s.our_profit) + ' ₽',
    tiles: partnerTiles(s), days: plusDays(s), daysSum: F.money0(s.days14.reduce((a, x) => a + x.sum, 0)) + ' ₽ за 14 дн.',
    chips: partnerChips(self, d, st), q: st.q, onQ(e) { const v = e.target.value; clearTimeout(self.qt); self.qt = setTimeout(() => self.setState({ q: v }), 250); },
    bots, empty: !bots.length, pays: partnerPays(d, () => self.reload()), noPays: !d.payouts.length,
    payHead: s.pend_n ? 'к выплате ' + F.money0(s.pend_sum) + ' ₽' : 'новых нет', payFg: s.pend_n ? '#FFC46B' : '#9A949E',
  };
}
class AdminPartners extends Screen {
  constructor(p) { super(p); this.state = { f: 'all', q: '' }; }
  async load() { this.d = await api('/admin/partners'); }
  async reload() { try { const d = await api('/admin/partners'); if (!this.alive) return; this.d = d; this.setState({}); } catch (e) { UI.err(e); } }
  renderVals() { return partnerVals(this, b => App.go('admin/User', { id: b.owner })); }
}

class AdminAudit extends Screen {
  constructor(p) { super(p); this.state = { tab: can('audit') ? 'log' : 'team', q: '', page: 1 }; }
  url(st) { st = st || this.state; return '/admin/audit?q=' + encodeURIComponent(String(st.q).trim()) + '&page=' + st.page; }
  async load() {
    const [d, t] = await Promise.all([can('audit') ? api(this.url()) : null, can('roles') ? api('/admin/team') : null]);
    this.d = d || { rows: [], found: 0, page: 1, pages: 1, per: 15 }; this.t = t || { team: [], roles: [] };
  }
  async go(patch) {
    const next = Object.assign({}, this.state, patch);
    try { const d = await api(this.url(next)); if (!this.alive) return; this.d = d; this.setState(Object.assign(patch, { page: d.page })); const sc = document.querySelector('#app .scr [style*="overflow-y"]'); if (sc) sc.scrollTop = 0; } catch (e) { UI.err(e); }
  }
  search(el) { clearTimeout(this.qt); this.qt = setTimeout(() => { const q = el.value.trim(); if (q !== String(this.state.q).trim()) this.go({ q, page: 1 }); }, 350); }
  renderVals() {
    const self = this, st = this.state, d = this.d, t = this.t;
    const tabs = [['log', 'Журнал', can('audit')], ['team', 'Команда', can('roles')]].filter(x => x[2]);
    return Object.assign({
      headLine: st.tab === 'log' ? F.int(d.found) + ' ' + F.plural(d.found, 'запись', 'записи', 'записей') : t.team.length + ' ' + F.plural(t.team.length, 'человек', 'человека', 'человек'),
      tabs: tabs.map(([k, l]) => ({ label: l, bg: k === st.tab ? GRAD : '#141217', fg: k === st.tab ? '#1A0E00' : '#FFFFFF', pick() { UI.haptic('select'); self.setState({ tab: k }); } })),
      isLog: st.tab === 'log', isTeam: st.tab === 'team', q: st.q, onQ(e) { self.search(e.target); },
      rows: d.rows.map(auditRow), empty: !d.rows.length,
      team: t.team.map(m => ({ name: m.name, initial: F.initial(m.name), role: m.role_name, bg: m.role === 'owner' ? GRAD : avatarBg(m.id), note: m.locked ? 'из .env' : (m.since ? 'с ' + F.dm(m.since) : ''), href: m.locked ? '#' : 'User.dc.html?id=' + m.id })),
      roles: t.roles.map(r => ({ name: r.name, desc: r.desc })),
    }, pagerVals(d.page, d.pages, d.found, d.per, n => self.go({ page: n })));
  }
}
