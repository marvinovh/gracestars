/* клиентские экраны: покупка, счет, доставлено, профиль, рефералы, рулетка */
'use strict';

// получатель «@user» — с лимитом длины, как везде
// логотипы платежных систем (platega — синий, cryptobot — свой)
const LOGOS = { platega_crypto: '/assets/platega.svg', platega_card: '/assets/platega.svg', cryptobot: '/assets/cryptobot.png' };
// аватар без фото: яркий градиент (цвет — по id, у каждого свой) с бликом
const AV_GRAD = [['#FF6A3D', '#C2185B'], ['#7B5CFF', '#C05CFF'], ['#18B3A3', '#2F7FD8'], ['#FF4F8B', '#FF9A3C'], ['#3A8DFF', '#6C4BFF'], ['#2EC27E', '#0E8F6E']];
function avatarBg(id) { const g = AV_GRAD[Math.abs(Number(id) || 0) % AV_GRAD.length]; return 'linear-gradient(140deg, ' + g[0] + ', ' + g[1] + ')'; }
function shortRcpt(r) { r = String(r || ''); return r.charAt(0) === '@' ? F.uname(r) : r; }

const SEL = { border: '#FF9F30', bg: 'linear-gradient(165deg, rgba(255,140,39,0.30), rgba(252,184,37,0.06) 70%)', shadow: '0 10px 30px rgba(255,140,39,0.30), inset 0 1px 0 rgba(255,220,160,0.25)' };

function volFactor(pr, n) {
  if (!pr || !pr.vol) return 1;
  const adj = n <= pr.small_max ? pr.small_adj : n >= pr.big_min ? pr.big_adj : 0;
  return (1 + Math.max(1, pr.m + adj) / 100) / (1 + pr.m / 100);
}

class MainScreen extends Screen {
  constructor(p) { super(p); this.state = { sel: null, custom: '', to: 'self', username: '', prem: null, busy: false }; }
  async load() { this.d = await api('/shop' + (App.prefetching ? '' : '?open=1')); if (this.d.premium.some(p => !p.price)) this.reloadSoon(); }
  reloadSoon() { if (this._rl) return; this._rl = this.later(2500, async () => { this._rl = null; try { this.d = await api('/shop'); App.schedule(); } catch (e) { } }); }
  renderVals() {
    const self = this, st = this.state, d = this.d;
    if (st.sel == null) st.sel = d.hit || 500;   // по умолчанию выбран реальный «хит»
    const customN = parseInt(String(st.custom).replace(/\D/g, ''), 10);
    const prem = st.prem;
    const useCustom = !prem && !isNaN(customN) && customN >= d.min;
    const stars = useCustom ? Math.min(customN, d.max) : st.sel;
    const sizes = { 50: [18], 100: [16, 22], 250: [16, 24, 16], 500: [18, 28, 18], 1000: [16, 22, 30, 22], 2500: [16, 24, 32, 24, 16] };
    const priceOf = n => { const pk = d.packs.find(x => x.n === n); return pk ? pk.price : n * d.unit * volFactor(d.pricing, n); };
    const packs = d.packs.map((pk, i) => {
      const n = pk.n, on = !prem && !useCustom && st.sel === n;
      const hasOld = !!pk.old;   // на пакет действует скидка (в т.ч. «от 300 ★»): сверху цена со скидкой, под ней зачёркнутая без скидки
      return {
      label: F.money(n), price: F.money(pk.price), hasOld, noOld: !hasOld, old: hasOld ? F.money(pk.old) : '', stars: sizes[n] || [18], hit: n === (d.hit || 500), delay: (-i * 0.7) + 's',
        border: on ? SEL.border : 'rgba(255,255,255,0.07)', bg: on ? SEL.bg : '#141217', shadow: on ? SEL.shadow : 'none',
        priceColor: on ? '#FFC46B' : '#9A949E', pick() { UI.haptic('select'); self.setState({ sel: n, custom: '', prem: null }); } };
    });
    const PP = {}; d.premium.forEach(p => { PP[p.m] = p.price; });
    const prems = d.premium.map(p => {
      const m = p.m, on = prem === m;
      return { n: m, unit: F.plural(m, 'месяц', 'месяца', 'месяцев'), price: p.price ? F.money(p.price) : '…', best: m === 12,
        border: on ? SEL.border : 'rgba(255,255,255,0.07)', bg: on ? SEL.bg : 'linear-gradient(165deg, rgba(140,110,255,0.10), #141217 60%)',
        shadow: on ? SEL.shadow : 'none', priceColor: on ? '#FFC46B' : '#9A949E',
        pick() { UI.haptic('select'); self.setState({ prem: on ? null : m, custom: '' }); } };
    });
    const isOther = st.to === 'other';
    const u = st.username.replace(/^@/, '');
    const total = prem ? (PP[prem] || 0) : priceOf(stars);
    const wlShow = !!(d.wordle && d.wordle.show);   // баннер «5 букв» важнее баннера ловца
    return {
      showWordle: wlShow, wordleBtn: d.wordle && d.wordle.active ? 'продолжить' : 'играть', wordleSub: (n => '5 букв · ' + n + ' ' + F.plural(n, 'попытка', 'попытки', 'попыток'))((d.wordle && d.wordle.attempts) || 6), openWordle() { UI.haptic('medium'); App.go('Wordle', {}); },
      showCatch: !wlShow && !!(d.catch && d.catch.left > 0), showVideo: !G.pb && !wlShow && !(d.catch && d.catch.left > 0),
      catchLeft: d.catch ? d.catch.left + ' ' + F.plural(d.catch.left, 'попытка', 'попытки', 'попыток') : '',
      openCatch() { UI.haptic('medium'); App.go('Catch', {}); },
      showBrand: !!G.pb && !wlShow && !(d.catch && d.catch.left > 0),
      isPb: !!G.pb, noPb: !G.pb, brandName: G.brand || '', showRoulette: d.roulette !== false,
      g1: '#FF8C27', g2: '#FCB825', isAdmin: G.me && G.me.is_admin,
      rangeText: 'от ' + F.int(d.min) + ' до ' + F.int(d.max),
      packs, custom: st.custom,
      customBorder: useCustom ? SEL.border : 'rgba(255,255,255,0.07)',
      onCustom(e) { self.setState({ custom: e.target.value.replace(/[^\d ]/g, ''), prem: null }); },
      hasRecents: !!(d.recents && d.recents.length), recents: (d.recents || []).map(n => { const on = n.toLowerCase() === u.toLowerCase(); return { name: n, border: on ? 'rgba(255,165,58,0.8)' : 'rgba(255,255,255,0.08)', bg: on ? 'rgba(255,140,39,0.16)' : '#141217', fg: on ? '#FFC46B' : '#C9C3CC', pick() { UI.haptic('select'); self.setState({ username: n }); } }; }),
      hasAgain: !!d.again, againOp: st.busy ? '0.6' : '1',
      againText: d.again ? d.again.item + ' · ' + d.again.who : '', againPrice: d.again ? F.money(d.again.price) : '',
      async again() {
        const a = d.again; if (!a || st.busy) return;
        if (d.paused) return UI.toast('продажи временно на паузе — fragment недоступен', 'err');
        UI.haptic('medium'); self.setState({ busy: true });
        try {
          const q = await api('/checkout', { body: a.kind === 'premium' ? { kind: 'premium', months: a.months, to: a.to } : { kind: 'stars', amount: a.amount, to: a.to } });
          App.go('Checkout', { quote: q });
        } catch (e) { UI.err(e); }
        if (self.alive) self.setState({ busy: false });
      },
      isOther, username: st.username,
      onUser(e) { self.setState({ username: e.target.value.replace(/\s/g, '') }); },
      toSelf() { UI.haptic('select'); self.setState({ to: 'self' }); },
      toOther() { UI.haptic('select'); self.setState({ to: 'other' }); },
      thumbLeft: isOther ? '50%' : '4px', selfFg: isOther ? '#9A949E' : '#FFC46B', otherFg: isOther ? '#FFC46B' : '#9A949E',
      who: (isOther ? (u ? 'в подарок ' + F.uname(u) : 'в подарок') : 'себе') + (d.bonus_stars && !prem ? ' · +' + d.bonus_stars + ' ★ бонусом' : ''),
      hasHigh: !!d.high_price, highTitle: d.high_price ? d.high_price.title : '', highText: d.high_price ? (d.high_price.short || d.high_price.text) : '',
      highBtn: st.highBusy ? '…' : (d.high_price && d.high_price.sub ? '✓ сообщим' : 'сообщить'),
      highBtnBg: d.high_price && d.high_price.sub ? 'rgba(50,215,75,0.14)' : 'rgba(255,106,85,0.18)',
      highBtnBorder: d.high_price && d.high_price.sub ? 'rgba(50,215,75,0.45)' : 'rgba(255,138,112,0.6)',
      highBtnFg: d.high_price && d.high_price.sub ? '#4CE06A' : '#FFB4A3',
      async highBack() {   // «сообщить, когда цена вернётся»: одно сообщение от бота, когда режим 30% выключится; повторное нажатие — отписка
        if (st.highBusy || !d.high_price) return;
        const on = !d.high_price.sub;
        UI.haptic('select'); self.setState({ highBusy: true });
        try {
          const r = await api('/price_back', { body: { on } });
          d.high_price.sub = !!r.sub;
          UI.toast(r.sub ? 'напишем в боте, когда цена вернётся к обычной' : 'не будем писать о цене', 'ok');
        } catch (e) { UI.err(e); }
        if (self.alive) self.setState({ highBusy: false });
      },
      hasBest: !!d.best_time, bestText: d.best_time ? d.best_time.text : '', bestFg: d.best_time && d.best_time.good ? '#4CE06A' : '#FFC46B',
      bestBg: d.best_time && d.best_time.good ? 'rgba(50,215,75,0.08)' : 'rgba(255,140,39,0.08)', bestBorder: d.best_time && d.best_time.good ? 'rgba(50,215,75,0.35)' : 'rgba(255,165,58,0.3)',
      hasDisc: d.discount > 0 || !!d.cond_discount, discPct: d.discount > 0 ? F.num(d.discount) : (d.cond_discount ? F.num(d.cond_discount.pct) : ''),
      discBadge: d.discount > 0 ? '−' + F.num(d.discount) + '%' : (d.cond_discount ? '−' + F.num(d.cond_discount.pct) + '% от ' + d.cond_discount.min + '★' : ''),
      discTitle: d.discount > 0 ? 'скидка' + (d.discount_src ? ' · ' + d.discount_src : '') : (d.cond_discount ? 'на заказ от ' + d.cond_discount.min + ' звёзд' : ''),
      prems, buyText: st.busy ? 'Оформляем…' : 'Купить ' + (prem ? 'Premium ' + prem + ' мес' : F.money(stars) + ' ★'),
      buyOp: st.busy ? '0.7' : '1', total: prem && !PP[prem] ? '…' : F.money(total),
      async buy() {
        if (st.busy) return;
        if (d.paused) return UI.toast('продажи временно на паузе — fragment недоступен', 'err');
        if (!prem && !isNaN(customN) && st.custom && (customN < d.min || customN > d.max)) return UI.toast('количество — от ' + F.int(d.min) + ' до ' + F.int(d.max), 'err');
        if (isOther && !u) return UI.toast('укажите @username получателя', 'err');
        if (prem && !PP[prem]) { self.reloadSoon(); return UI.toast('цена premium еще загружается — попробуйте через пару секунд', 'err'); }
        UI.haptic('medium');
        self.setState({ busy: true });
        try {
          const q = await api('/checkout', { body: prem ? { kind: 'premium', months: prem, to: isOther ? u : 'self' } : { kind: 'stars', amount: stars, to: isOther ? u : 'self' } });
          App.go('Checkout', { quote: q });
        } catch (e) { UI.err(e); }
        if (self.alive) self.setState({ busy: false });
      },
    };
  }
}

class PlusScreen extends Screen {
  constructor(p) { super(p); this.state = { busy: false, auto: true }; }   // «автоматически списывать» по умолчанию включено
  async load() { this.d = await api('/plus'); if (this.d.pending && !this.d.active) this.watch(this.d.until); }
  async refresh() { try { this.d = await api('/plus'); App.schedule(); } catch (e) { } }
  /* после открытия страницы оплаты опрашиваем подписку раз в 3 с (до 10 минут): как только срок вырос — подписка подключена */
  watch(until0) {
    if (this._w) return;
    this._w = true;
    const t0 = Date.now();
    const tick = async () => {
      if (!this.alive) return;
      await this.refresh();
      if (this.d && this.d.until > until0) { this._w = false; UI.haptic('success'); UI.toast('grace plus подключён'); return; }
      if (Date.now() - t0 < 600000) this.later(3000, tick); else this._w = false;
    };
    this.later(3000, tick);
  }
  renderVals() {
    const self = this, d = this.d, st = this.state;
    const price = F.money0(d.price);
    const left = d.until ? Math.max(0, Math.ceil((d.until - Date.now() / 1000) / 86400)) : 0;
    return {
      price, days: d.days, cb: F.num(d.cashback_pct), hasOffer: !!d.offer_url, offerUrl: d.offer_url || '', refFirst: F.num(d.ref_first), refNext: F.num(d.ref_next), hourMax: F.num(d.evening_max), smallAdj: F.num(d.small_adj), catchPlus: d.catch_plus, catchBase: d.catch_base, botName: (G.me && G.me.bot_username) || 'gracesapp',
      active: d.active, untilText: d.until ? F.date(d.until) : '',
      codes: (d.codes || []).map(c => ({ code: c.code, pct: F.num(c.pct), used: c.used, free: !c.used, by: c.by || 'друг',
        copy() { UI.copy(c.link, 'ссылка с промокодом скопирована'); },
        share() { UI.haptic('medium'); UI.open('https://t.me/share/url?url=' + encodeURIComponent(c.link) + '&text=' + encodeURIComponent('держи скидку ' + F.num(c.pct) + '% на первую покупку звёзд в grace ⭐')); } })),
      hasCodes: !!(d.codes && d.codes.length), codesMonth: new Date(Date.now() + 3 * 3600e3).toLocaleString('ru-RU', { month: 'long', timeZone: 'UTC' }), codesPct: F.num(d.codes_pct), codesN: d.codes_n,
      codesLeft: (d.codes || []).filter(c => !c.used).length,
      themes: (d.themes || []).map(t => ({ name: t.name, on: t.id === d.theme, sw: ({ classic: 'linear-gradient(135deg, #FF8C27, #FCB825)', gold: 'linear-gradient(135deg, #E0A526, #FFE38F)', neon: 'linear-gradient(135deg, #FF2E9A, #9B5CFF)', ice: 'linear-gradient(135deg, #1E90FF, #4FE3E8)' })[t.id],
        bd: t.id === d.theme ? '1.5px solid #FFFFFF' : '0.5px solid rgba(255,255,255,0.12)', fw: t.id === d.theme ? '800' : '600',
        async pick() {
          if (t.id === d.theme) return;
          UI.haptic('medium');
          try { await api('/plus/theme', { body: { theme: t.id } }); setTheme(t.id); } catch (e) { UI.err(e); }
        } })),
      autoText: d.auto ? 'включено' + (d.card ? ' · ' + d.card : '') : 'выключено', autoColor: d.auto ? '#4CE06A' : '#9A949E',
      leftText: left + ' ' + F.plural(left, 'день', 'дня', 'дней'), cashbackText: F.money(d.cashback_total) + ' ₽',
      showCta: !d.active || !d.auto, ctaOp: st.busy ? '0.6' : '1',
      autoChecked: st.auto ? 'true' : 'false', boxBg: st.auto ? '#FFA53A' : 'transparent', boxBorder: st.auto ? '#FFA53A' : '#5A5560', checkOp: st.auto ? '1' : '0',
      autoSub: st.auto ? price + ' ₽ раз в ' + d.days + ' дн. с привязанного способа оплаты, отключить можно в любой момент' : 'разовая оплата на ' + d.days + ' дн., ничего не привязывается',
      offerAuto: st.auto ? ', соглашаетесь на привязку способа оплаты и автоматические списания' : '',
      finePrint: st.auto
        ? 'Оплата через ЮKassa: на странице оплаты выберите карту, СБП или SberPay. Выбранный способ привязывается, и каждые ' + d.days + ' дней с него автоматически списывается ' + price + ' ₽. Автопродление можно отключить в любой момент здесь — доступ сохранится до конца оплаченного периода. Привязанный способ оплаты можно отвязать, написав в поддержку.'
        : 'Оплата через ЮKassa: на странице оплаты выберите карту, СБП или SberPay. Одна оплата на ' + d.days + ' дней: ничего не привязывается, и после окончания периода ничего не спишется. Продлить можно здесь в любой момент.',
      flipAuto() { UI.haptic('select'); self.setState({ auto: !st.auto }); },
      ctaText: st.busy ? 'Открываем оплату…' : d.active ? 'Продлить на ' + d.days + ' дн. · ' + price + ' ₽' : 'Подключить за ' + price + ' ₽',
      showToggle: d.active && d.has_pm, toggleText: d.auto ? 'Отключить автопродление' : 'Включить автопродление', toggleColor: d.auto ? '#FF8A84' : '#4CE06A',
      hasFail: d.active && d.fails > 0 && d.auto,
      async subscribe() {
        if (st.busy) return;
        UI.haptic('medium'); self.setState({ busy: true });
        try {
          const r = await api('/plus/subscribe', { body: { auto: st.auto } });
          self.watch(d.until || 0);
          UI.open(r.pay_url);
        } catch (e) { UI.err(e); }
        if (self.alive) self.setState({ busy: false });
      },
      async toggle() {
        const on = !d.auto;
        if (!on && !(await UI.confirm('Отключить автопродление? Доступ сохранится до ' + F.date(d.until) + ', дальше подписка не продлится.'))) return;
        try { await api('/plus/auto', { body: { on } }); UI.toast(on ? 'автопродление включено' : 'автопродление отключено'); await self.refresh(); } catch (e) { UI.err(e); }
      },
    };
  }
}

class CheckoutScreen extends Screen {
  constructor(p) {
    super(p);
    this.q = p.quote;
    this.state = { method: this.q && this.q.methods[0] ? this.q.methods[0].id : 'sbp', phase: 'select', order: null, url: null, crypto: null, useBal: !!(this.q && this.q.mix), promo: '', promoBusy: false };
  }
  // промокод: активируем (как ссылка promo_ в боте) и заново считаем заказ — скидка или баланс сразу видны в цене
  async applyPromo() {
    const st = this.state, q = this.q;
    if (st.promoBusy || st.phase !== 'select') return;
    const code = st.promo.trim();
    if (!code) { UI.toast('введите промокод', 'err'); return; }
    this.setState({ promoBusy: true });
    try {
      const r = await api('/promo', { body: { code } });
      UI.haptic('success'); UI.toast(r.msg);
      this.state.applied = { code: r.code, effect: r.effect };
      const nq = await api('/checkout', { body: { kind: q.kind, amount: q.amount, months: q.months, to: q.recipient } });
      if (!this.alive) return;
      this.q = nq;
      this.setState({ promo: '', promoBusy: false, useBal: !!nq.mix, method: nq.methods.find(m => m.id === st.method) ? st.method : nq.methods[0].id });
    } catch (e) { UI.err(e); this.setState({ promoBusy: false }); }
  }
  async load() { if (!this.q) throw new Error('заказ не найден'); }
  async poll() {
    if (!this.alive || !this.state.order) return;
    try {
      const s = await api('/order/' + this.state.order);
      if (!this.alive) return;
      if (s.status === 'done') { UI.haptic('success'); App.go('Done', { r: s }, { replace: true }); return; }
      if (s.status === 'failed') {
        this.setState({ phase: 'select', order: null });
        UI.confirm((s.error ? s.error + '. ' : '') + 'деньги не потеряются — написать в поддержку?').then(ok => { if (ok && this.alive) App.go('Support', {}); });
        return;
      }
      if (s.status === 'expired') { UI.toast('счёт истёк — создайте новый', 'err'); this.setState({ phase: 'select', order: null, url: null }); return; }
      if (s.status === 'delivering' && this.state.phase !== 'delivering') this.setState({ phase: 'delivering' });
      if (s.paused && !this.pauseShown) { this.pauseShown = true; UI.toast('оплата получена, fragment временно недоступен — заказ выдастся автоматически'); }
    } catch (e) { }
    this.later(2000, () => this.poll());
  }
  renderVals() {
    const self = this, st = this.state, q = this.q;
    const mixOn = !!(q.mix && st.useBal);   // баланс + доплата: счет — на остаток
    const price = F.money(mixOn ? q.mix.rest : q.price);
    const PAY = { internal: 'Списать ' + price + ' ₽ с баланса', sbp: 'Оплатить через СБП · ' + price + ' ₽', bank_card: 'Оплатить картой · ' + price + ' ₽',
      platega_crypto: 'Оплатить криптой · ' + price + ' ₽', platega_card: 'Оплатить картой · ' + price + ' ₽', cryptobot: 'Оплатить в CryptoBot · ' + price + ' ₽' };
    const cur = q.methods.find(m => m.id === st.method) || q.methods[0];
    const locked = st.phase !== 'select';
    const methods = q.methods.map(m => {
      const on = m.id === st.method;
      return { title: m.title, sub: m.sub, badge: m.last, badgeText: 'В ПРОШЛЫЙ РАЗ',
        isSbp: m.kind === 'sbp', isCard: m.kind === 'card' && !LOGOS[m.id], isCrypto: m.kind === 'crypto' && !LOGOS[m.id], isBalance: m.kind === 'balance', logo: LOGOS[m.id] || '',
        pressed: on ? 'true' : 'false', border: on ? '#FF9F30' : 'rgba(255,255,255,0.07)',
        bg: on ? 'linear-gradient(165deg, rgba(255,140,39,0.24), rgba(252,184,37,0.05) 70%)' : '#141217',
        shadow: on ? '0 10px 30px rgba(255,140,39,0.25)' : 'none',
        iconBg: LOGOS[m.id] ? 'transparent' : m.kind === 'sbp' ? '#FFFFFF' : on ? 'linear-gradient(135deg, #FF8C27, #FCB825)' : '#221F26', iconFg: on ? '#1A0E00' : '#C9C3CC',
        radio: on ? '#FFA53A' : '#4A4550', dot: on ? '#FFA53A' : 'transparent',
        pick() { if (locked) return; UI.haptic('select'); self.setState({ method: m.id }); } };
    });
    const prem = q.kind === 'premium';
    const mix = q.mix ? {
      hasMix: true, mixUsed: mixOn, mixPart: F.money(q.mix.part), mixPressed: mixOn ? 'true' : 'false',
      mixTitle: 'баланс ' + F.money(q.mix.part) + ' ₽', mixSub: mixOn ? 'доплата ' + F.money(q.mix.rest) + ' ₽' : 'не списывается',
      mixBorder: mixOn ? '#4CE06A' : 'rgba(255,255,255,0.07)', mixBg: mixOn ? 'linear-gradient(165deg, rgba(50,215,75,0.16), rgba(50,215,75,0.03) 70%)' : '#141217',
      mixIconBg: mixOn ? '#32D74B' : '#221F26', mixIconFg: mixOn ? '#06210C' : '#C9C3CC', mixTrack: mixOn ? '#32D74B' : '#3A3540', mixKnob: mixOn ? '21px' : '3px',
      mixToggle() { if (locked) return; UI.haptic('select'); self.setState({ useBal: !st.useBal }); },
    } : { hasMix: false, mixUsed: false };
    let payLabel = PAY[cur.id];
    if (st.phase === 'paying') payLabel = 'Создаём счёт…';
    if (st.phase === 'waiting') payLabel = 'Открыть оплату снова';
    if (st.phase === 'delivering') payLabel = prem ? 'Подключаем Premium…' : 'Отправляем звёзды…';
    return Object.assign(mix, {
      // промокод уже применен (скидка по нему действует в этой цене или только что ввели) — показываем это на месте поля
      ...(() => { const ap = st.applied || (q.promo ? { code: q.promo.code, effect: '−' + F.num(q.promo.pct) + '%' } : null);
        return { promoApplied: !!ap, promoCode: ap ? ap.code : '', promoEffect: ap ? ap.effect : '', showPromo: !ap && st.phase === 'select' }; })(),
      promo: st.promo, promoBtn: st.promoBusy ? '…' : 'применить', promoOp: st.promo.trim() && !st.promoBusy ? '1' : '0.55',
      promoBorder: st.promo.trim() ? 'rgba(255,165,58,0.5)' : 'rgba(255,255,255,0.08)',
      onPromo(e) { self.state.promo = e.target.value.replace(/\s/g, '').slice(0, 40); App.schedule(); },
      promoKey(e) { if (e.key === 'Enter') { e.preventDefault(); self.applyPromo(); } },
      applyPromo() { self.applyPromo(); },
      big: prem ? q.months + ' ' + F.plural(q.months, 'месяц', 'месяца', 'месяцев') : F.money(q.amount), bigSub: prem ? 'Telegram Premium для' : F.plural(q.amount, 'звезда', 'звезды', 'звёзд') + ' для', recipient: shortRcpt(q.recipient),
      r1l: prem ? 'Срок' : 'Количество', r1v: prem ? q.months + ' ' + F.plural(q.months, 'месяц', 'месяца', 'месяцев') : F.money(q.amount) + ' ★',
      r2l: prem ? 'Подписка' : 'Цена за звезду', r2v: prem ? 'Telegram Premium' : F.num(q.unit, 2) + ' ₽' + (q.discount ? ' · −' + F.num(q.discount) + '%' : ''),
      methodName: cur.name, total: price, methods, payLabel, provider: st.crypto ? cur.provider + ' · ' + st.crypto : cur.provider,
      payOp: st.phase === 'paying' || st.phase === 'delivering' ? '0.7' : '1',
      orderNo: st.order && st.order[0] === 'o' ? 'Заказ #' + st.order.slice(1) : 'Новый заказ',
      waiting: st.phase === 'waiting' || st.phase === 'delivering',
      waitText: st.phase === 'delivering' ? (prem ? 'оплата получена — подключаем premium' : 'оплата получена — отправляем звёзды') : 'ждём оплату — звёзды придут автоматически',
      canCheck: st.phase === 'waiting',
      async payNow() {
        if (st.phase === 'paying' || st.phase === 'delivering') return;
        if (st.phase === 'waiting' && st.url) { UI.open(st.url); return; }
        UI.haptic('medium');
        self.setState({ phase: 'paying' });
        try {
          const r = await api('/pay', { body: { kind: q.kind, amount: q.amount, months: q.months, to: q.recipient, method: cur.id, use_balance: mixOn && cur.id !== 'internal' } });
          if (r.need_sub) {
            self.setState({ phase: 'select' });
            const go = await UI.sheet({ title: 'Подпишитесь на канал', text: 'Для покупки нужна подписка на наш новостной канал. Подпишитесь и нажмите «оплатить» ещё раз.', action: 'Подписаться на канал' });
            if (go) UI.open(r.channel_url);
            return;
          }
          self.setState({ order: r.order, url: r.pay_url || null, crypto: r.crypto || null, phase: r.method === 'internal' ? 'delivering' : 'waiting' });
          if (r.pay_url) UI.open(r.pay_url);
          self.poll();
        } catch (e) { UI.err(e); self.setState({ phase: 'select' }); }
      },
      async checkPaid() {
        try {
          const r = await api('/order/' + st.order + '/check', { method: 'POST' });
          UI.toast(r.paid ? 'оплата найдена — выдаём' : 'оплата ещё не поступила', r.paid ? '' : 'err');
        } catch (e) { UI.err(e); }
      },
    });
  }
}

class DoneScreen extends Screen {
  state = { rv: null };
  async load() {
    // покупка из мини-аппа — оценку просим здесь же; если экран не открылся за 3 мин, бот спросит в чате
    try { const o = await api('/review/offer'); if (o.tx) this.state.rv = { tx: o.tx, phase: 'ask', rating: 0, hover: 0, text: '', busy: false }; } catch (e) { }
  }
  async rate(n) {
    const rv = this.state.rv; if (!rv || rv.busy) return;
    UI.haptic('medium'); rv.busy = true; rv.hover = n; App.schedule();
    try { await api('/review', { body: { tx: rv.tx, rating: n } }); rv.rating = n; rv.phase = 'text'; UI.haptic('success'); }
    catch (e) { UI.err(e); rv.hover = 0; }
    rv.busy = false; App.schedule();
    if (rv.phase === 'text') setTimeout(() => {   // на маленьком экране кнопки «отправить» не видно — докручиваем к блоку
      const ta = [...document.querySelectorAll('.scr textarea')].pop();
      if (ta) ta.parentElement.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }, 80);
  }
  async sendText() {
    const rv = this.state.rv; if (!rv || rv.busy) return;
    if (!rv.text.trim()) { rv.phase = 'done'; rv.skipped = true; UI.haptic('success'); App.schedule(); return; }   // текст необязателен (оценка уже сохранена): пустое поле — просто «готово», а не требование «напишите пару слов»
    rv.busy = true; App.schedule();
    try { await api('/review/text', { body: { tx: rv.tx, text: rv.text } }); rv.phase = 'done'; UI.haptic('success'); }
    catch (e) { UI.err(e); }
    rv.busy = false; App.schedule();
  }
  renderVals() {
    const r = this.params.r || {};
    const prem = r.kind === 'premium';
    const meta = r.tx ? r.tx : (r.sec != null ? '' : '');
    const self = this, rv = this.state.rv, bad = rv && rv.rating && rv.rating <= 3;
    const shown = rv ? (rv.hover || rv.rating) : 0;
    return {
      rvAsk: !!rv && rv.phase === 'ask', rvText: !!rv && rv.phase === 'text', rvThanks: !!rv && rv.phase === 'done',
      rvStars: [1, 2, 3, 4, 5].map(n => ({ n, fill: n <= shown ? 'url(#gsg)' : 'none', stroke: n <= shown ? '#FFB547' : '#6F6A73', sc: n <= shown ? 1.12 : 1,
        glow: n <= shown ? 'drop-shadow(0 4px 10px rgba(255,140,39,0.6))' : 'none', pick() { self.rate(n); } })),
      rvTitle: bad ? 'что пошло не так? мы разберемся и ответим' : 'спасибо за оценку! хотите добавить пару слов?',
      rvPh: bad ? 'опишите, что не получилось' : 'необязательно', rvVal: rv ? rv.text : '', rvBad: !!bad,
      onRvText(e) { rv.text = e.target.value; },
      rvSkip() { rv.phase = 'done'; rv.skipped = true; App.schedule(); }, rvSend() { self.sendText(); },
      toSupport() { UI.haptic('select'); App.go('Support', {}); },
      rvBtn: rv && rv.busy ? 'отправляем…' : (rv && rv.text.trim() ? 'отправить' : 'готово'), rvOp: rv && rv.busy ? '0.6' : '1',
      rvThanksText: rv && rv.skipped ? 'спасибо за оценку ' + '★'.repeat(rv.rating) + '!' : 'спасибо! отзыв сохранен',
      hasSaved: !!(r.saved && r.saved.saved >= 1), savedRub: r.saved ? F.money0(r.saved.saved) : '', marketRub: r.saved ? F.money0(r.saved.market) : '',
      headWord: prem ? 'Premium уже' : 'Звёзды уже', recipient: shortRcpt(r.recipient),
      plus: prem ? r.amount + ' мес' : '+' + F.money(r.amount), plusWord: prem ? 'подключён' : 'зачислено',
      hasMeta: !!r.tx || r.sec != null, metaTitle: r.tx ? 'Транзакция TON' : 'Время выдачи',
      txUrl: r.tx ? 'https://tonviewer.com/transaction/' + r.tx : '',
      txText: r.tx ? r.tx + (r.sec != null ? '\nвыдано за ' + F.sec(r.sec) : '') : 'выдано за ' + F.sec(r.sec),
    };
  }
}

const ACH_ICON = {"bag": "<path d=\"M6 8h12l1 12H5z\"/><path d=\"M9 8V6a3 3 0 0 1 6 0v2\"/>", "star": "<path d=\"M12 2.5l2.9 6.1 6.6.8-4.9 4.6 1.3 6.6L12 17.3l-5.9 3.3 1.3-6.6-4.9-4.6 6.6-.8z\"/>", "people": "<circle cx=\"9\" cy=\"8.5\" r=\"3.5\"/><path d=\"M2.5 20c1-3.2 3.5-5 6.5-5s5.5 1.8 6.5 5\"/><circle cx=\"17\" cy=\"9\" r=\"2.6\"/><path d=\"M17 14.5c2.3 0 4 1.4 4.6 4\"/>", "dice": "<rect x=\"4\" y=\"4\" width=\"16\" height=\"16\" rx=\"4\"/><circle cx=\"9\" cy=\"9\" r=\"1.1\" fill=\"currentColor\"/><circle cx=\"15\" cy=\"15\" r=\"1.1\" fill=\"currentColor\"/><circle cx=\"12\" cy=\"12\" r=\"1.1\" fill=\"currentColor\"/><circle cx=\"15\" cy=\"9\" r=\"1.1\" fill=\"currentColor\"/><circle cx=\"9\" cy=\"15\" r=\"1.1\" fill=\"currentColor\"/>", "shield": "<path d=\"M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z\"/><path d=\"M9 12l2 2 4-4\"/>", "crown": "<path d=\"M3 8l4.5 4L12 5l4.5 7L21 8l-2 11H5z\"/>", "gift": "<rect x=\"3\" y=\"8\" width=\"18\" height=\"5\" rx=\"1.5\"/><path d=\"M12 8v13M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6\"/><path d=\"M7.5 8a2.5 2.5 0 0 1 0-5C10 3 12 8 12 8s2-5 4.5-5a2.5 2.5 0 0 1 0 5\"/>", "chat": "<path d=\"M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-5A8 8 0 1 1 21 12z\"/><path d=\"M8.5 11.5h7M8.5 14.5h4\"/>", "moon": "<path d=\"M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z\"/>", "coin": "<circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M14.5 8.5h-3.2a1.8 1.8 0 0 0 0 3.6h1.4a1.8 1.8 0 0 1 0 3.6H9.5M12 7v1.5M12 15.7V17\"/>"};
const GRAD_BG = 'linear-gradient(135deg, #FF8C27, #FCB825)';
class ProfileScreen extends Screen {
  constructor(p) { super(p); this.state = { allOrders: false }; }
  async load() {
    this.d = await api('/profile');
    if (G.me && G.me.apip && !G.pb) { try { this.ap = await api('/apip/brief'); } catch (e) { this.ap = null; } }
  }
  /* API-партнёр: пополнить депозит в TON через cryptobot (счёт открывается в @CryptoBot) */
  async apDeposit() {
    const a = this.ap; if (!a) return;
    /* валюта: TON или USDT (USDT зачисляется в TON по курсу на момент оплаты, без комиссии) */
    const cur = await UI.sheet({ title: 'Пополнить депозит API', text: 'через @CryptoBot. депозит невозвратный — идёт только на выдачи вашего бота.',
      html: ['TON', 'USDT'].map(c => '<button type="button" data-cur="' + c + '" style="height:54px;border-radius:18px;border:0.5px solid rgba(255,165,58,0.35);background:#1D1A21;color:#FFFFFF;font-family:inherit;font-size:17px;font-weight:800;cursor:pointer;display:flex;align-items:center;justify-content:space-between;padding:0 18px"><span>' + c + '</span><span style="font-size:13px;font-weight:600;color:#9A949E">' + (c === 'TON' ? 'от ' + F.num(a.min_deposit) + ' TON' : 'от ' + F.num(a.min_usdt, 2) + ' USDT · по курсу') + '</span></button>').join(''),
      onMount(bg, close) { bg.querySelectorAll('[data-cur]').forEach(b => b.onclick = () => close(b.dataset.cur)); } });
    if (!cur) return;
    const usdt = cur === 'USDT';
    await new Promise(res => setTimeout(res, 380));
    const v = await UI.sheet({ title: 'Сумма в ' + cur, text: usdt
        ? '1 TON ≈ ' + F.num(a.ton_usd, 3) + ' USDT ≈ ' + F.int(a.stars_per_ton) + ' ⭐. зачислим в TON по курсу на момент оплаты, без комиссии. от ' + F.num(a.min_usdt, 2) + ' USDT.'
        : '1 TON ≈ ' + F.int(a.stars_per_ton) + ' ⭐ при заказах по 500 ⭐. от ' + F.num(a.min_deposit) + ' TON.',
      fields: [{ label: 'сумма, ' + cur, ph: usdt ? '50' : '10', numeric: true }], action: 'Создать счёт' });
    if (!v || !v[0]) return;
    try {
      const r = await api('/apip/deposit', { body: { amount: String(v[0]).replace(',', '.'), asset: cur } });
      UI.open(r.pay_url); UI.toast('после оплаты депозит пополнится сам');
      const b0 = a.balance_ton, t0 = Date.now();
      clearInterval(this._apT);
      this._apT = setInterval(async () => {
        if (!this.alive || Date.now() - t0 > 600000) return clearInterval(this._apT);
        try { const x = await api('/apip/brief'); if (x.balance_ton > b0) { clearInterval(this._apT); this.ap = x; UI.haptic('success'); UI.toast('депозит пополнен'); App.schedule(); } } catch (e) { }
      }, 5000);
    } catch (e) { UI.err(e); }
  }
  /* подробности достижения: прогресс, приз, кнопка «забрать» когда выполнено */
  async showAch(a) {
    const pct = Math.min(100, a.cur / a.goal * 100), st = a.claimed ? 'claimed' : a.done ? 'ready' : 'locked';
    const icon = '<div style="align-self:center;width:72px;height:72px;border-radius:24px;display:flex;align-items:center;justify-content:center;background:' + (st === 'locked' ? '#221F26' : st === 'claimed' ? 'rgba(50,215,75,0.14)' : 'linear-gradient(135deg,#FF8C27,#FCB825)') + ';color:' + (st === 'locked' ? '#6F6A73' : st === 'claimed' ? '#4CE06A' : '#1A0E00') + '"><svg width="38" height="38" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">' + ACH_ICON[a.icon] + '</svg></div>';
    const bar = '<div style="display:flex;flex-direction:column;gap:6px"><div style="display:flex;justify-content:space-between;font-size:14px"><span style="color:#9A949E">прогресс</span><b>' + a.cur + ' / ' + F.int(a.goal) + ' ' + F.esc(a.unit) + '</b></div><div style="height:8px;border-radius:4px;background:#221F26;overflow:hidden"><div style="height:100%;width:' + pct + '%;border-radius:4px;background:linear-gradient(90deg,#FF8C27,#FCB825)"></div></div></div>';
    const prize = '<div style="border-radius:16px;background:#1D1A21;border:0.5px solid rgba(255,165,58,0.3);padding:12px 14px;display:flex;flex-direction:column;gap:3px"><span style="font-size:12px;color:#9A949E">награда</span><span style="font-size:16px;font-weight:700;color:#FFC46B">' + F.esc(a.prize) + '</span></div>';
    const res = await UI.sheet({ title: a.title, text: a.desc, html: icon + bar + prize,
      action: st === 'ready' ? 'забрать награду' : null });
    if (!res || st !== 'ready') return;
    try {
      const r = await api('/achievements/claim', { body: { key: a.key } });
      this.d.achievements = r.achievements; UI.haptic('success');
      UI.toast('награда получена: ' + r.prize); if (r.note) setTimeout(() => UI.toast(r.note), 2300);
      App.schedule();
    } catch (e) { UI.err(e); }
  }
  async toggleFast() {
    UI.haptic('select');
    const was = this.d.fast_buy; this.d.fast_buy = !was; App.schedule();   // сразу показываем, откатываем при ошибке
    try { const r = await api('/profile/fast_buy', { body: {} }); this.d.fast_buy = r.fast_buy; UI.toast(r.fast_buy ? 'быстрая покупка включена' : 'быстрая покупка выключена'); }
    catch (e) { this.d.fast_buy = was; UI.err(e); }
    App.schedule();
  }
  async openAlert() {
    const d = this.d, cur = d.alert;
    const v = await UI.sheet({ title: 'Оповещение о цене', text: 'Напишу в бот, когда цена за 1 ⭐ упадёт до этого значения. Сейчас ' + F.num(d.price_now, 2) + ' ₽.' + (cur ? ' Установлено: ' + F.num(cur, 2) + ' ₽. Очистите поле и нажмите «сохранить», чтобы выключить.' : ''),
      fields: [{ label: 'Цена за 1 ⭐, ₽', numeric: true, value: cur ? String(cur).replace('.', ',') : F.num(d.price_now * 0.97, 2), ph: 'например ' + F.num(d.price_now * 0.97, 2) }], action: 'Сохранить' });
    if (!v) return;
    try {
      const r = await api('/profile/alert', { body: { price: String(v[0] || '').trim() } });
      d.alert = r.alert; UI.haptic('success'); UI.toast(r.alert ? 'оповещу при цене ≤ ' + F.num(r.alert, 2) + ' ₽' : 'оповещение выключено');
    } catch (e) { UI.err(e); }
    App.schedule();
  }
  async openTopup() {
    const d = this.d;
    const v = await UI.sheet({ title: 'Пополнить баланс', text: 'Оплата картой РФ. Баланс пополнится автоматически сразу после оплаты, им можно платить за звёзды и premium.',
      fields: [{ label: 'Сумма, ₽', numeric: true, value: '200', ph: 'от ' + d.min_topup + ' до ' + F.int(d.max_topup) }], action: 'Перейти к оплате' });
    if (!v) return;
    try {
      const r = await api('/topup', { body: { amount: v[0] } });
      if (r.need_sub) {
        const go = await UI.sheet({ title: 'Подпишитесь на канал', text: 'Для пополнения нужна подписка на наш новостной канал. Подпишитесь и нажмите «пополнить» ещё раз.', action: 'Подписаться на канал' });
        if (go) UI.open(r.channel_url);
        return;
      }
      UI.open(r.pay_url);
      UI.toast('после оплаты баланс пополнится сам');
      const before = d.balance;
      for (let i = 0; i < 40 && this.alive; i++) {   // ждем зачисления: карточка на экране сама обновится
        await new Promise(res => setTimeout(res, 3000));
        try { const p = await api('/profile'); if (p.balance > before + 0.001) { Object.assign(d, p); UI.haptic('success'); UI.toast('баланс пополнен на ' + F.money(p.balance - before) + ' ₽'); App.schedule(); break; } } catch (e) { }
      }
    } catch (e) { UI.err(e); }
  }
  renderVals() {
    const self = this, d = this.d, ap = this.ap;
    const name = d.first_name || (d.username ? '@' + d.username : 'вы');
    const apv = ap ? { hasAp: true, apBot: '@' + ap.bot, apTon: F.num(ap.balance_ton, 4), apRub: F.money0(ap.balance_rub), apStars: F.int(ap.stars_est),
      apOff: ap.status !== 'active', apDep() { self.apDeposit(); }, apSite() { UI.open(ap.site); } } : { hasAp: false };
    const streak = d.streak || 0;
    const bars = []; for (let i = 0; i < d.disc_days; i++) bars.push({ bg: i < streak ? 'linear-gradient(90deg, #FF8C27, #FCB825)' : '#221F26' });
    const rw = (days, text) => {
      const done = streak >= days;
      return done ? { bg: 'rgba(50,215,75,0.1)', border: 'rgba(50,215,75,0.3)', color: '#4CE06A', label: days + ' ' + F.plural(days, 'день', 'дня', 'дней') + ' ✓', text }
        : { bg: '#1D1A21', border: 'rgba(255,255,255,0.06)', color: '#FFC46B', label: days + ' ' + F.plural(days, 'день', 'дня', 'дней') + ' · ещё ' + (days - streak), text };
    };
    const ST = {
      done: ['Доставлен', 'rgba(50,215,75,0.14)', '#4CE06A'], going: ['В пути', 'rgba(255,159,10,0.16)', '#FFB340'], wait: ['Ждёт оплаты', 'rgba(255,159,10,0.16)', '#FFB340'],
      unpaid: ['Не оплачен', 'rgba(142,142,147,0.14)', '#9A949E'], delay: ['Задержка', 'rgba(255,105,97,0.16)', '#FF8A84'],
    };
    const ORD_SHORT = 5, allOrders = !!(this.state && this.state.allOrders);
    const orders = (allOrders ? d.orders : d.orders.slice(0, ORD_SHORT)).map(o => {
      const s = ST[o.st] || ST.done, red = o.st === 'delay';
      return { title: o.title, sub: o.id + ' · ' + F.money(o.sum) + ' ₽ · ' + o.when, badge: o.kind === 'topup' ? 'Пополнение' : s[0], badgeBg: o.kind === 'topup' ? 'rgba(50,215,75,0.14)' : s[1], badgeFg: o.kind === 'topup' ? '#4CE06A' : s[2],
        border: red ? 'rgba(255,105,97,0.25)' : 'rgba(255,255,255,0.06)', iconBg: red ? 'rgba(255,105,97,0.14)' : 'linear-gradient(140deg, rgba(255,140,39,0.3), rgba(252,184,37,0.1))',
        iconFill: red ? '#FF6961' : 'url(#gsg)', delay: red };
    });
    return {
      ...apv,
      moreOrders: d.orders.length > ORD_SHORT, moreText: allOrders ? 'Свернуть' : 'Показать все (' + d.orders.length + ')', toggleOrders() { UI.haptic('select'); self.setState({ allOrders: !allOrders }); },
      fastOn: d.fast_buy ? 'true' : 'false', fastBg: d.fast_buy ? GRAD_BG : '#3A3540', fastKnob: d.fast_buy ? '22px' : '2px', toggleFast() { self.toggleFast(); },
      alertSub: d.alert ? 'Напишу, когда цена за 1 ⭐ станет ≤ ' + F.num(d.alert, 2) + ' ₽ (сейчас ' + F.num(d.price_now, 2) + ' ₽)' : 'Выключено — нажмите, чтобы указать цену', alertFg: d.alert ? '#4CE06A' : '#9A949E', openAlert() { self.openAlert(); },
      topupSub: 'Картой РФ · от ' + d.min_topup + ' до ' + F.int(d.max_topup) + ' ₽', openTopup() { self.openTopup(); },
      isAdmin: G.me && G.me.is_admin, initial: F.initial(name), avBg: avatarBg(G.me && G.me.id), photo: (TG && TG.initDataUnsafe && TG.initDataUnsafe.user && TG.initDataUnsafe.user.photo_url) || '', name, handle: d.username ? F.uname(d.username) : 'без @username',
      achs: (d.achievements || []).map((a, ai, arr) => {
        const st = a.claimed ? 'claimed' : a.done ? 'ready' : 'locked';
        const ic = { ['i_' + a.icon]: true };
        return Object.assign({ title: a.title, ready: st === 'ready', col: (arr.length % 3 === 1 && ai === arr.length - 1) ? '2' : 'auto',
          showBar: st === 'locked', showText: st !== 'locked', pct: Math.max(a.cur > 0 ? 6 : 0, Math.min(100, a.cur / a.goal * 100)) + '%',
          prog: st === 'claimed' ? '✓ получено' : 'забрать',
          progColor: st === 'claimed' ? '#4CE06A' : st === 'ready' ? '#FFC46B' : '#9A949E',
          border: st === 'ready' ? '#FF9F30' : st === 'claimed' ? 'rgba(50,215,75,0.3)' : 'rgba(255,255,255,0.06)',
          bg: st === 'ready' ? 'linear-gradient(165deg, rgba(255,140,39,0.22), #141217 70%)' : '#141217',
          shadow: st === 'ready' ? '0 10px 28px rgba(255,140,39,0.25)' : 'none',
          iconBg: st === 'locked' ? '#221F26' : st === 'claimed' ? 'rgba(50,215,75,0.14)' : 'linear-gradient(135deg, #FF8C27, #FCB825)',
          iconFg: st === 'locked' ? '#6F6A73' : st === 'claimed' ? '#4CE06A' : '#1A0E00',
          open() { UI.haptic('select'); self.showAch(a); } }, ic);
      }),
      achDone: (d.achievements || []).filter(a => a.claimed).length + ' / ' + (d.achievements || []).length,
      stars: F.int(d.stars), spent: F.money0(d.spent), balance: F.money(d.balance),
      noPb: !G.pb,
      isPlus: !!(d.plus && d.plus.active), plusUntil: d.plus && d.plus.active ? 'до ' + F.date(d.plus.until) : '',
      hasSaved: !!(d.saved && d.saved.total >= 1), savedTotal: d.saved ? F.money0(d.saved.total) : '', savedDisc: d.saved && d.saved.disc >= 1 ? F.money0(d.saved.disc) : '', savedMarket: d.saved && d.saved.market >= 1 ? F.money0(d.saved.market) : '',
      streakText: streak + ' ' + F.plural(streak, 'день', 'дня', 'дней') + ' подряд', bars,
      // цель недели (календарная неделя пн–вс по мск): каждая покупка звезд идет в общую копилку; набрали цель — всем, кто покупал, скидка
      ...(() => { const t = d.team; if (!t) return { hasTeam: false };
        const w = Math.min(100, t.progress / t.target * 100), days = Math.max(0, Math.ceil((t.ends - Date.now() / 1000) / 86400));
        const prize = 'скидка ' + F.num(t.pct) + '% ' + (t.ttl_days === 1 ? 'на сутки' : 'на ' + t.ttl_days + ' дн.');
        const note = t.reached ? (t.joined ? 'цель выполнена! ваша награда — ' + prize + ' — уже начислена' : 'цель выполнена! купите звёзды до воскресенья — тоже получите ' + prize.replace('скидка', 'скидку'))
          : (t.joined ? 'ваш вклад: ' + F.money(t.mine) + ' ★ ✓ — когда копилка наполнится, получите ' + prize.replace('скидка', 'скидку') : 'покупайте звёзды как обычно — каждая покупка идёт в копилку. наберём цель — всем, кто покупал на этой неделе, ' + prize);
        return { hasTeam: true, teamProg: F.money(t.progress), teamTarget: F.money(t.target), teamW: w.toFixed(1) + '%', teamNote: note,
          teamWeek: 'общая копилка недели · ' + F.dm(t.week_from) + '–' + F.dm(t.week_to),
          teamNoteColor: t.joined || t.reached ? '#4CE06A' : '#C9C3CC', teamLeft: t.reached ? 'выполнено' : (days <= 1 ? 'последний день' : 'ещё ' + days + ' ' + F.plural(days, 'день', 'дня', 'дней')) }; })(),
      rewards: [rw(d.spin_days, 'бонусный спин рулетки'), rw(d.disc_days, 'скидка ' + d.disc_pct + '%')],
      orders, noOrders: !orders.length, ordersCount: d.orders.length + ' ' + F.plural(d.orders.length, 'заказ', 'заказа', 'заказов'),
      offerUrl: d.offer_url || '#', policyUrl: d.policy_url || '#',
      openSupport() { UI.haptic('select'); App.go('Support', {}); },
    };
  }
}

class ReferralsScreen extends Screen {
  constructor(p) { super(p); this.state = { copied: false, busy: false, edit: false }; }
  async load() { this.d = await api('/referrals'); }
  async saveSlug() {
    const el = document.querySelector('[data-slug-input]');
    const v = ((el && el.value) || '').trim().toLowerCase().replace(/^@/, '');
    if (!v) return UI.toast('введите имя для ссылки', 'err');
    if (this.state.busy) return;
    this.setState({ busy: true });
    try { this.d = await api('/referrals/slug', { body: { slug: v } }); if (el) el.value = ''; this.state.edit = false; UI.haptic('success'); UI.toast('ссылка сохранена — скопируйте её выше'); }
    catch (e) { UI.err(e); }
    this.setState({ busy: false });
  }
  async withdraw() {
    const d = this.d, el = document.querySelector('[data-wd-input]');
    const n = parseInt((el && el.value) || this.wdMax(), 10);
    if (!n || n < d.wd_min) return UI.toast('минимум ' + d.wd_min + ' звёзд', 'err');
    if (this.state.busy) return;
    if (!(await UI.confirm('вывести ' + n + ' ⭐ на @' + (d.username || 'ваш аккаунт') + '? спишется ≈ ' + F.num(Math.ceil(n * d.wd_unit * 100) / 100) + ' ₽ бонуса.'))) return;
    this.setState({ busy: true });
    try { this.d = await api('/referrals/withdraw', { body: { stars: n } }); if (el) el.value = ''; UI.haptic('success'); UI.toast('отправляем звёзды — бот пришлёт сообщение'); }
    catch (e) { UI.err(e); }
    this.setState({ busy: false });
  }
  wdMax() { const d = this.d; return d.wd_unit ? Math.floor(d.wd_avail / d.wd_unit) : 0; }
  renderVals() {
    const self = this, d = this.d, c = this.state.copied;
    const refs = d.refs.map((r, i) => {
      const first = !r.bought;
      return { name: r.name, initial: F.initial(r.name), stars: F.int(r.stars), rate: (first ? d.first_pct : d.next_pct) + '%', photo: r.av, bg: avatarBg(r.name.length * 7919 + i),
        tint: first ? 'rgba(255,140,39,0.16)' : '#221F26', color: first ? '#FFC46B' : '#C9C3CC' };
    });
    return {
      showPartner: !d.pb, toPartner() { UI.haptic('medium'); UI.open('https://t.me/' + ((G.me && G.me.bot_username) || 'gracesapp') + '?start=partner'); },
      customTerms: !!d.ref_custom, plusBoost: !!d.plus_boost, plusTeaser: !d.ref_custom && !d.plus && (d.plus_first > d.base_first || d.plus_next > d.base_next), baseFirst: F.num(d.base_first), baseNext: F.num(d.base_next), plusFirst: F.num(d.plus_first), plusNext: F.num(d.plus_next),
      plus: !!d.plus, noPlus: !d.plus && !d.pb, slugOpen: !!this.state.edit, slugClosed: !this.state.edit,
      slugOpenText: d.slug ? 'Изменить имя в ссылке' : 'Своё имя в ссылке',
      openSlug() { self.setState({ edit: true }); self.later(60, () => { const el = document.querySelector('[data-slug-input]'); if (el) { el.value = d.slug || ''; el.focus(); } }); },
      closeSlug() { self.setState({ edit: false }); }, slugPrefix: d.slug_prefix, slugPh: d.slug || 'ваше_имя', slugExample: d.slug_prefix + 'vasya',
      slugBtn: this.state.busy ? 'сохраняем…' : 'Сохранить', slugOp: this.state.busy ? '0.6' : '1',
      saveSlug() { self.saveSlug(); }, toPlus() { App.go('Plus', {}, { tab: true }); },
      wdAvail: 'доступно ' + F.num(d.wd_avail) + ' ₽', wdUnit: d.wd_unit ? F.num(d.wd_unit) + ' ₽ за звезду' : 'цена обновляется',
      wdTo: d.username ? '@' + d.username : '@username',
      wdMin: d.wd_min, wdMax: this.wdMax(), wdCan: d.has_username && !d.wd_busy && this.wdMax() >= d.wd_min,
      wdNote: !d.has_username || d.wd_busy || this.wdMax() < d.wd_min,
      wdNoteText: !d.has_username ? 'нужен @username в настройках Telegram — звёзды придут на него' : d.wd_busy ? 'вывод уже идёт — бот пришлёт сообщение'
        : 'бонус с покупок ваших друзей можно забрать звёздами без нашей наценки — вывод откроется, когда накопится на ' + d.wd_min + ' ⭐.',
      wdBtn: this.state.busy ? '…' : 'вывести', wdOp: this.state.busy ? '0.6' : '1', withdraw() { self.withdraw(); },
      isAdmin: G.me && G.me.is_admin, first: F.num(d.first_pct), next: F.num(d.next_pct), linkShort: d.link.replace('https://', ''),
      refs, noRefs: !refs.length, refsCount: d.total > 30 ? 'последние 30 из ' + d.total : (d.total ? d.total + ' ' + F.plural(d.total, 'друг', 'друга', 'друзей') : ''),
      footNote: 'Пока друг не купил — ставка ' + F.num(d.first_pct) + '% с его первой покупки, дальше ' + F.num(d.next_pct) + '%.',
      copied: c, notCopied: !c, copyText: c ? 'Готово' : 'Копировать',
      copyBg: c ? 'rgba(50,215,75,0.18)' : '#221F26', copyFg: c ? '#4CE06A' : '#FFFFFF',
      copy() {
        const done = () => { UI.haptic('success'); self.setState({ copied: true }); self.later(1800, () => self.setState({ copied: false })); };
        UI.copy(d.link, 'ссылка скопирована').then(ok => { if (ok) done(); });
      },
      share() {
        UI.haptic('medium');
        UI.open('https://t.me/share/url?url=' + encodeURIComponent(d.link) + '&text=' + encodeURIComponent('Telegram Stars дешевле, чем в приложении — покупаю тут ⭐'));
      },
    };
  }
}

/* ---------------- поддержка: чат, один открытый обращение на клиента ---------------- */
class SupportScreen extends Screen {
  constructor(p) { super(p); this.d = { status: null, messages: [] }; this.state = { sending: false, draft: '' }; }
  async load() { this.d = await api('/support'); this.every(5000, () => this.refresh()); }
  async refresh() {
    if (!this.alive) return;
    try { this.d = await api('/support'); App.schedule(); } catch (e) { }
  }
  async send() {
    if (this.state.sending) return;
    const ta = document.querySelector('[data-support-input]');
    const text = ((ta ? ta.value : this.state.draft) || '').trim();
    if (!text) return UI.toast('напишите вопрос', 'err');
    this.setState({ sending: true });
    try {
      await api('/support/message', { body: { text } });
      if (ta) ta.value = '';
      this.state.draft = '';
      UI.haptic('success');
      await this.refresh();
    } catch (e) { UI.err(e); }
    this.setState({ sending: false });
  }
  renderVals() {
    const self = this, d = this.d || {}, closed = d.status === 'closed';
    const msgs = (d.messages || []).slice().reverse().map(m => {
      const mine = m.side === 'user';
      return { text: m.text, time: F.time(m.ts), who: mine ? 'вы' : 'поддержка', align: mine ? 'flex-end' : 'flex-start',
        radius: mine ? '18px 18px 6px 18px' : '18px 18px 18px 6px', bg: mine ? 'linear-gradient(135deg, #FF8C27, #FCB825)' : '#141217',
        fg: mine ? '#1A0E00' : '#FFFFFF', border: mine ? 'none' : '0.5px solid rgba(255,255,255,0.08)' };
    });
    return {
      msgs, noMsgs: !msgs.length, closed,
      statusText: closed ? 'обращение закрыто' : d.status === 'open' ? 'ответим в этом чате' : 'напишите, что случилось — ответим здесь',
      inputPh: closed ? 'новое сообщение' : 'ваш вопрос',
      sendOp: this.state.sending ? '0.5' : '1',
      back() { App.back(); }, onDraft(e) { self.state.draft = e.target.value; }, send() { self.send(); },
      onKey(e) {
        const ev = e.nativeEvent;
        if (e.key !== 'Enter' || ev.shiftKey || ev.isComposing) return;
        e.preventDefault();
        self.send();
      },
    };
  }
}

/* ---------------- срочная головоломка: пятнашки 4×4, поворот плиток 4×4, «погасите звёзды» 5×5; ходы проверяет сервер ---------------- */
const pzNear = (i, n) => { const r = Math.floor(i / n), c = i % n; return [[r - 1, c], [r + 1, c], [r, c - 1], [r, c + 1]].filter(([a, b]) => a >= 0 && a < n && b >= 0 && b < n).map(([a, b]) => a * n + b); };
const pzSolved = (k, b) => k === 'slide' ? b.every((v, i) => v === (i === b.length - 1 ? 0 : i + 1)) : b.every(v => v === 0);
const PZ_HINT = {
  slide: 'соберите такую картинку: нажимайте на плитку рядом с пустой клеткой — она переедет. цифры подсказывают порядок.',
  rotate: 'каждая плитка повернута. нажмите на плитку — она повернется на 90°. соберите картинку как на образце.',
  lights: 'погасите все звёзды. нажатие переключает звезду и её соседей сверху, снизу, слева и справа.',
};
const PZ_TACTIC = {
  slide: 'тактика: собирайте по порядку — сначала верхний ряд (1–4), потом второй. собранное больше не трогайте. два нижних ряда собирайте по столбцам слева направо: сначала 9 и 13, потом 10 и 14 и так далее.',
  lights: 'тактика: идите по рядам сверху вниз — если звезда горит, нажмите клетку прямо под ней. ряд за рядом всё погаснет, кроме нижнего ряда. если там что-то осталось — нажмите 1–2 клетки в верхнем ряду и пройдите сверху вниз ещё раз.',
};

class PuzzleScreen extends Screen {
  constructor(p) { super(p); this.d = null; this.state = { board: null, spins: null, moves: [], won: false, winText: '', sending: false, nums: true, hint: null, hintBusy: false }; }
  async load() {
    this.d = await api('/puzzle');
    if (this.d.active) {
      this.state.board = this.d.board.slice();
      this.state.spins = this.d.board.slice();   // поворот: копим обороты, чтобы плитка не прокручивалась назад на 270°
      if (this.d.solved) { this.state.won = true; this.state.winText = 'вы уже решили эту головоломку — скидка получена'; }
    }
    this.every(1000, () => App.schedule());
  }
  tap(i) {
    const st = this.state, d = this.d, k = d && d.kind, n = d && d.n;
    if (st.won || st.sending || !d || !d.active || d.ends <= Date.now() / 1000) return;
    const b = st.board;
    if (k === 'slide') {
      const hole = b.indexOf(0);
      if (!pzNear(hole, n).includes(i)) { UI.haptic('light'); return; }
      b[hole] = b[i]; b[i] = 0;
    } else if (k === 'rotate') {
      if ((d.fixed || []).includes(i)) { UI.haptic('light'); return; }   // однотонные плитки стоят ровно и не крутятся
      b[i] = (b[i] + 1) % 4; st.spins[i] += 1;
    } else {
      [i].concat(pzNear(i, n)).forEach(x => { b[x] ^= 1; });
    }
    st.moves.push(i);
    if (st.hint === i) st.hint = null;   // подсказанную клетку нажали — подсветка гаснет
    UI.haptic('select');
    App.schedule();
    if (pzSolved(k, b)) this.later(300, () => this.submit());
  }
  async useHint() {
    const st = this.state;
    if (st.hintBusy || st.won || (this.d && this.d.hint_used)) return;
    st.hintBusy = true; App.schedule();
    try {
      const r = await api('/puzzle/hint', { body: { moves: st.moves } });
      st.hint = r.cell; this.d.hint_used = true; UI.haptic('success');
    } catch (e) { UI.err(e); }
    st.hintBusy = false; App.schedule();
  }
  async submit() {
    const st = this.state;
    st.sending = true;
    try {
      const r = await api('/puzzle/solve', { body: { moves: st.moves } });
      st.won = true; st.winText = r.msg; UI.haptic('success');
    } catch (e) { UI.err(e); }
    st.sending = false; App.schedule();
  }
  renderVals() {
    const self = this, d = this.d || {}, st = this.state, k = d.kind || 'slide', n = d.n || 3;
    if (st.won && st.frozen == null) st.frozen = Math.max(0, Math.floor((d.ends || 0) - Date.now() / 1000));   // решил — таймер останавливается
    const left = st.won ? st.frozen : d.active ? Math.max(0, Math.floor(d.ends - Date.now() / 1000)) : 0;
    const active = !!d.active && (left > 0 || st.won);
    const size = Math.min(340, Math.max(240, (window.innerWidth || 360) - 44)), gap = n >= 5 ? 5 : 6, w = (size - gap * (n - 1)) / n;
    const img = 'url(/assets/' + (d.img || 'puzzle.jpg') + ')';
    const tiles = [];
    if (active && st.board) {
      if (k === 'slide') for (let v = 1; v < n * n; v++) {
        const pos = st.board.indexOf(v), home = v - 1;
        tiles.push({ i: v, n: v, x: 6 + (pos % n) * (w + gap), y: 6 + Math.floor(pos / n) * (w + gap), w, rad: 10, bgc: '#141217', bgi: img, bgs: size, bgx: -(home % n) * (w + gap), bgy: -Math.floor(home / n) * (w + gap),
          rot: 0, sh: 'inset 0 0 0 1px rgba(255,255,255,0.14), 0 6px 16px rgba(0,0,0,0.45)', op: st.won ? '0' : '1', nd: st.nums ? 'flex' : 'none', isStar: false, tap() { self.tap(pos); } });
      }
      else for (let i = 0; i < n * n; i++) {
        const x0 = (i % n) * (w + gap), y0 = Math.floor(i / n) * (w + gap), x = 6 + x0, y = 6 + y0;   // 6 — внутренний отступ рамки
        if (k === 'rotate') tiles.push({ i: i + 1, n: '', x, y, w, rad: 8, bgc: '#141217', bgi: img, bgs: size, bgx: -x0, bgy: -y0, rot: st.spins[i] * 90,
          sh: st.hint === i ? '0 0 0 3px #4CE06A, 0 0 24px rgba(76,224,106,0.6)' : 'inset 0 0 0 1px rgba(255,255,255,0.14), 0 6px 16px rgba(0,0,0,0.45)', op: st.won ? '0' : '1', nd: 'none', isStar: false, tap() { self.tap(i); } });
        else { const on = st.board[i] === 1;
          tiles.push({ i: i + 1, n: '', x, y, w, rad: 14, bgc: on ? '#2A1A0C' : '#141217', bgi: 'none', bgs: 0, bgx: 0, bgy: 0, rot: 0,
            sh: st.hint === i ? '0 0 0 3px #4CE06A, 0 0 24px rgba(76,224,106,0.6)' : on ? 'inset 0 0 0 1.5px rgba(255,165,58,0.6), 0 0 18px rgba(255,140,39,0.35)' : 'inset 0 0 0 1px rgba(255,255,255,0.06)', op: '1', nd: 'none',
            isStar: true, sw: Math.round(w * 0.56), sf: on ? 'url(#gsg)' : '#2A262E', sfl: on ? 'drop-shadow(0 4px 10px rgba(255,140,39,0.7))' : 'none', tap() { self.tap(i); } }); }
      }
    }
    const mm = Math.floor(left / 60), ss = String(left % 60).padStart(2, '0'), hot = left < 60;
    const colors = ['#FF8C27', '#FCB825', '#FFC46B', '#FFFFFF', '#32D74B'];
    const title = { slide: 'пятнашки', rotate: 'поворот плиток', lights: 'погасите звёзды' }[k];
    return {
      active, idle: !active, won: active && st.won, playing: active && !st.won, size, tiles, imgUrl: img,
      wonImg: active && st.won && k !== 'lights', hasPreview: k !== 'lights', canNums: k === 'slide', hint: PZ_HINT[k], tactic: PZ_TACTIC[k] || '', hasTactic: !!PZ_TACTIC[k],
      sub: active ? (st.won ? 'готово!' : title + ' · решите, пока идёт таймер') : 'сейчас головоломки нет',
      idleTitle: d.active ? 'время вышло' : 'ждите следующую головоломку',
      left: mm + ':' + ss, moves: st.moves.length, pct: F.num(d.pct || 0),
      timerFg: hot ? '#FF8A84' : '#FFC46B', timerBg: hot ? 'rgba(255,105,97,0.12)' : 'rgba(255,140,39,0.12)', timerBorder: hot ? 'rgba(255,105,97,0.4)' : 'rgba(255,165,58,0.35)',
      boardBorder: st.won ? '#4CE06A' : 'rgba(255,165,58,0.35)', boardCls: st.won ? 'pzwin' : '',
      winText: st.winText, numsBtn: st.nums ? 'скрыть цифры' : 'показать цифры',
      conf: st.won ? Array.from({ length: 36 }, (_, i) => ({ l: ((i * 37) % 100) + '%', c: colors[i % 5], d: ((i % 9) * 0.09) + 's' })) : [],
      canHint: active && !st.won && !!d.hint_ok && !d.hint_used, hintBtn: st.hintBusy ? 'считаем…' : 'подсказка · 1 раз', hintOp: st.hintBusy ? '0.6' : '1',
      hintGone: active && !st.won && !!d.hint_ok && !!d.hint_used, hintGoneText: st.hint != null ? 'нажмите на подсвеченную клетку' : 'подсказка использована',
      useHint() { self.useHint(); },
      toggleNums() { st.nums = !st.nums; App.schedule(); },
      toBuy() { App.go('Main', {}, { tab: true }); },
      back() { App.back(); },
    };
  }
}

/* ---------------- турнир «крестики-нолики»: подбор соперника, ходы и итог — на сервере ---------------- */
const TTT_LINES = [[0, 1, 2], [3, 4, 5], [6, 7, 8], [0, 3, 6], [1, 4, 7], [2, 5, 8], [0, 4, 8], [2, 4, 6]];

class TttScreen extends Screen {
  constructor(p) { super(p); this.d = null; this.state = { busy: false, tick: 0 }; this.lastDraws = 0; }
  async load() {
    this.d = await api('/ttt');
    this.every(1000, () => this.poll());
  }
  async poll() {
    if (!this.alive) return;
    const d = this.d || {}, g = d.game, live = d.queue || (g && g.status === 'play');
    this.state.tick++;
    if (!live && this.state.tick % 3) { App.schedule(); return; }   // вне партии — раз в 3 с
    try {
      const nd = await api('/ttt');
      const was = g && g.status, now = nd.game && nd.game.status;
      if (nd.game && (!g || nd.game.id !== g.id) && d.queue) UI.haptic('success');   // соперник найден
      if (was === 'play' && now && now !== 'play') UI.haptic(nd.game.result === 'win' ? 'success' : 'warning');
      if (nd.game && nd.game.draws > this.lastDraws) { this.lastDraws = nd.game.draws; UI.toast('ничья — переигровка, знаки поменялись'); }
      this.d = nd;
    } catch (e) { }
    App.schedule();
  }
  async join() {
    if (this.state.busy) return;
    this.state.busy = true; App.schedule();
    try { this.d = await api('/ttt/join', { body: {} }); this.lastDraws = 0; UI.haptic('medium'); }
    catch (e) { UI.err(e); }
    this.state.busy = false; App.schedule();
  }
  async leave() { try { await api('/ttt/leave', { body: {} }); this.d = await api('/ttt'); } catch (e) { } App.schedule(); }
  async move(i) {
    const g = this.d && this.d.game;
    if (!g || g.status !== 'play' || g.turn !== g.me || g.board[i] !== '.' || this.state.busy) return;
    g.board = g.board.slice(0, i) + g.me + g.board.slice(i + 1); g.turn = g.me === 'x' ? 'o' : 'x';   // сразу рисуем, сервер подтвердит
    UI.haptic('select'); App.schedule();
    this.state.busy = true;
    try { this.d = await api('/ttt/move', { body: { cell: i } }); }
    catch (e) { UI.err(e); try { this.d = await api('/ttt'); } catch (_) { } }
    this.state.busy = false; App.schedule();
  }
  renderVals() {
    const self = this, d = this.d || {}, g = d.game, st = this.state;
    const left = d.active ? Math.max(0, Math.floor(d.ends - Date.now() / 1000)) : 0;
    const hhmm = d.ends ? F.time(d.ends).replace(/^.*?(\d\d:\d\d).*$/, '$1') : '';
    const inGame = !!g && (g.status === 'play' || !d.queue);
    const showGame = !!g && (g.status === 'play' || (g.result && !d.queue));
    const lobby = !!d.active && !d.over && d.verified && !d.queue && !showGame && !d.won;
    let msgTitle = '', msgText = '';
    if (!d.active) { msgTitle = 'турнир сейчас не идёт'; msgText = 'турниры начинаются в случайное время, обычно вечером — бот пришлёт уведомление. победителю — скидка на звёзды.'; }
    else if (!d.verified) { msgTitle = 'турнир только для покупателей'; msgText = 'сделайте первую покупку — и в следующий турнир вас позовут.'; }
    else if (d.won && !showGame) { msgTitle = 'вы уже выиграли!'; msgText = 'скидка получена — она применится к следующей покупке автоматически.'; }
    const showMsg = !!msgTitle;
    const size = Math.min(330, Math.max(240, (window.innerWidth || 360) - 48));
    let winLine = [];
    if (g) for (const L of TTT_LINES) if (g.board[L[0]] !== '.' && g.board[L[0]] === g.board[L[1]] && g.board[L[1]] === g.board[L[2]]) winLine = L;
    const myTurn = g && g.status === 'play' && g.turn === g.me;
    const cells = g ? g.board.split('').map((ch, i) => {
      const hot = winLine.includes(i), free = ch === '.' && myTurn;
      return { n: i + 1, x: ch === 'x', o: ch === 'o', mp: Math.round((size - 16) / 3 * 0.55), cur: free ? 'pointer' : 'default',
        bg: hot ? (g.result === 'win' ? 'rgba(50,215,75,0.18)' : 'rgba(255,105,97,0.16)') : free ? '#1A171E' : '#141217',
        sh: hot ? 'inset 0 0 0 1.5px ' + (g.result === 'win' ? 'rgba(76,224,106,0.6)' : 'rgba(255,138,132,0.55)') : free ? 'inset 0 0 0 1px rgba(255,165,58,0.35)' : 'inset 0 0 0 1px rgba(255,255,255,0.06)',
        tap() { self.move(i); } };
    }) : [];
    const mark = m => m === 'x' ? '✕' : '○';
    const moveLeft = g ? Math.max(0, g.left - (st.tick % 1)) : 0;
    const res = g && g.result;
    const colors = ['#FF8C27', '#FCB825', '#FFC46B', '#FFFFFF', '#32D74B'];
    return {
      active: !!d.active, pct: F.num(d.pct || 0), moveSec: d.move_sec || 20, showMsg, msgTitle, msgText,
      miniCells: ['x', 'o', '', '', 'x', 'o', 'o', '', 'x'].map(t => ({ t: t ? mark(t) : '', c: t === 'x' ? '#FFA53A' : '#9A949E' })),
      sub: d.over ? (g && g.status === 'play' ? 'турнир закончился · доигрываем партию' : 'турнир закончился') : d.active ? (d.admins ? 'тест для админов · до ' + hhmm : d.test ? 'тест · только для вас · до ' + hhmm : 'турнир до ' + hhmm + ' мск · осталось ' + Math.ceil(left / 60) + ' мин') : 'сейчас турнира нет',
      lobby, lobbyNote: d.admins ? 'тест для админов: соперник — другой админ, скидка не начисляется' : d.test ? 'тест: соперник — бот, скидка не начисляется' : 'соперник — случайный игрок grace',
      joinText: st.busy ? 'подключаем…' : 'найти соперника', joinOp: st.busy ? '0.6' : '1',
      queue: !!d.active && d.queue && !(g && g.status === 'play'),
      game: showGame, playing: !!g && g.status === 'play', size, markPx: Math.round((size - 16) / 3 * 0.55), cells, opp: g ? g.opp : '', draws: g ? g.draws : 0, drawNote: !!g && g.status === 'play' && g.draws > 0,
      meMark: g ? mark(g.me) : '', opMark: g ? mark(g.me === 'x' ? 'o' : 'x') : '',
      meBg: 'linear-gradient(135deg, #FF8C27, #FCB825)', meFg: '#1A0E00', opBg: '#221F26', opFg: '#E7E2E9',
      turnText: myTurn ? 'ваш ход' : 'ход соперника…', turnColor: myTurn ? '#4CE06A' : '#9A949E',
      moveLeft, moveW: g ? Math.max(0, Math.min(100, moveLeft / (d.move_sec || 20) * 100)) + '%' : '0%',
      timeColor: moveLeft <= 5 ? '#FF8A84' : '#C9C3CC', barBg: myTurn ? (moveLeft <= 5 ? '#FF6961' : 'linear-gradient(90deg, #32D74B, #23A93A)') : '#4A4550',
      result: !!res, isWin: res === 'win',
      resTitle: res === 'win' ? 'победа!' : res === 'lose' ? 'поражение' : 'ничья',
      resText: res === 'win' ? (d.test ? 'тест: в настоящем турнире здесь была бы скидка ' + F.num(d.pct) + '% на сутки' : 'скидка ' + F.num(d.pct) + '% на сутки — применится к следующей покупке автоматически')
        : res === 'lose' ? (d.over ? 'турнир закончился — следующий завтра вечером' : 'не расстраивайтесь — пока идёт турнир, можно сыграть ещё') : 'три ничьи подряд — сыграйте с другим соперником',
      resColor: res === 'win' ? '#4CE06A' : res === 'lose' ? '#FF8A84' : '#FFC46B',
      resBg: res === 'win' ? 'linear-gradient(165deg, rgba(50,215,75,0.16), rgba(50,215,75,0.03) 70%)' : 'rgba(20,18,23,0.85)',
      resBorder: res === 'win' ? 'rgba(50,215,75,0.45)' : 'rgba(255,255,255,0.1)',
      canAgain: !!res && res !== 'win' && !!d.active && !d.over && left > 0,
      conf: res === 'win' ? Array.from({ length: 36 }, (_, i) => ({ l: ((i * 37) % 100) + '%', c: colors[i % 5], d: ((i % 9) * 0.09) + 's' })) : [],
      join() { self.join(); }, leave() { self.leave(); },
      toBuy() { App.go('Main', {}, { tab: true }); }, back() { if (self.d && self.d.queue) self.leave(); App.back(); },
    };
  }
}

/* ---------------- мини-игра «ловец звёзд» (24.10.2026) ----------------
   физика CatchSim — копия catch_simulate в bot.py: сервер переигрывает раунд по зерну и положениям корзины. менять — только в обоих местах */
function catchRng(seed) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
const CATCH_BASE = { star: 0.42, gold: 0.62, gem: 0.45, clock: 0.40, bomb: 0.48, meteor: 0.95 };
const CATCH_PTS = { star: 1, gold: 5, gem: 3, clock: 3 };
class CatchSim {
  constructor(seed) { this.rng = catchRng(seed); this.end = 600; this.i = 0; this.bx = 0.5; this.score = 0; this.combo = 0; this.magnet = 0; this.stun = 0; this.extra = 0; this.objs = []; }
  step(want) {
    const ev = [], rng = this.rng, i = this.i;
    want = Math.min(0.94, Math.max(0.06, want));
    if (this.stun > 0) this.stun -= 1; else this.bx += Math.min(0.12, Math.max(-0.12, want - this.bx));
    const k = Math.min(1, i / 600);
    if (rng() < 0.10 + 0.10 * k) {
      const r = rng();
      const pg = 0.07, pm = 0.035, pc = this.extra < 5 ? 0.03 : 0.0, pb = 0.10 + 0.08 * k, pt = i >= 400 ? 0.06 : 0.0;
      let t;
      if (r < pg) t = 'gold'; else if (r < pg + pm) t = 'gem'; else if (r < pg + pm + pc) t = 'clock'; else if (r < pg + pm + pc + pb) t = 'bomb'; else if (r < pg + pm + pc + pb + pt) t = 'meteor'; else t = 'star';
      const x = 0.08 + rng() * 0.84;
      this.objs.push({ t, x, y: -0.04, v: CATCH_BASE[t] * (1 + i / 600), rot: (i * 37) % 360 });
    }
    const keep = [];
    for (const o of this.objs) {
      const py = o.y; o.y = py + o.v * 0.05;
      if (py < 0.86 && 0.86 <= o.y) {
        const t = o.t, hit = Math.abs(o.x - this.bx) <= 0.12 || (this.magnet > 0 && (t === 'star' || t === 'gold' || t === 'gem'));
        if (hit) {
          if (t === 'bomb' || t === 'meteor') {
            this.score = Math.max(0, this.score - (t === 'bomb' ? 5 : 3)); this.combo = 0;
            if (t === 'bomb') this.stun = 20;
            ev.push({ t, x: o.x, pts: t === 'bomb' ? -5 : -3 });
          } else {
            this.combo += 1;
            let mult = this.combo >= 25 ? 3 : this.combo >= 10 ? 2 : 1;
            if (i >= this.end - 100) mult *= 2;
            this.score += CATCH_PTS[t] * mult;
            if (t === 'gem') this.magnet = 100;
            if (t === 'clock') { this.extra += 1; this.end = Math.min(900, this.end + 60); }
            ev.push({ t, x: o.x, pts: CATCH_PTS[t] * mult, combo: this.combo });
          }
          continue;
        }
        if (o.t === 'star' || o.t === 'gold') { if (this.combo >= 5) ev.push({ t: 'miss', x: o.x }); this.combo = 0; }
      }
      if (o.y <= 1.05) keep.push(o);
    }
    this.objs = keep;
    if (this.magnet > 0) this.magnet -= 1;
    this.i += 1;
    return ev;
  }
}

function drawStar(g, x, y, r, rot, fill, glow) {
  g.save(); g.translate(x, y); g.rotate(rot); g.beginPath();
  for (let k = 0; k < 10; k++) { const a = -Math.PI / 2 + k * Math.PI / 5, rr = k % 2 ? r * 0.46 : r; g.lineTo(Math.cos(a) * rr, Math.sin(a) * rr); }
  g.closePath(); g.shadowColor = glow; g.shadowBlur = r * 1.1; g.fillStyle = fill; g.fill(); g.restore();
}

class CatchScreen extends Screen {
  constructor(p) { super(p); this.state = { phase: 'idle', count: 3, busy: false, res: null }; this.d = null; }
  async load() { this.d = await api('/catch'); }
  async play() {
    if (this.state.busy || !this.d || this.d.left <= 0) return;
    Sfx.init();
    this.setState({ busy: true });
    let r;
    try { r = await api('/catch/start', { body: {} }); } catch (e) { UI.err(e); this.setState({ busy: false }); return; }
    this.round = r; this.d.left = Math.max(0, this.d.left - 1);
    this.setState({ busy: false, phase: 'count', count: 3, res: null });
    for (let n = 3; n >= 1; n--) { this.setState({ count: n }); UI.haptic('select'); Sfx.bell && Sfx.ctx && Sfx.bell(Sfx.SCALE[1], Sfx.ctx.currentTime, 0.05, 0.3, 0.3); await new Promise(res => setTimeout(res, 700)); if (!this.alive) return; }
    this.setState({ phase: 'play' });
    this.run(r.seed);
  }
  run(seed) {
    const all = document.querySelectorAll('canvas[data-catch]'), cv = all[all.length - 1]; if (!cv) return;
    const sim = new CatchSim(seed), path = [], fx = [], self = this;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const fit = () => { const b = cv.getBoundingClientRect(); cv.width = Math.round(b.width * dpr); cv.height = Math.round(b.height * dpr); };
    fit();
    let want = 0.5, shown = 0.5, last = performance.now(), acc = 0, stopped = false;
    const setX = e => { const b = cv.getBoundingClientRect(); want = Math.min(1, Math.max(0, ((e.clientX != null ? e.clientX : e.touches[0].clientX) - b.left) / b.width)); };
    const onMove = e => { setX(e); e.preventDefault && e.preventDefault(); };
    const onKey = e => { if (e.key === 'ArrowLeft') want = Math.max(0, want - 0.08); if (e.key === 'ArrowRight') want = Math.min(1, want + 0.08); };
    cv.addEventListener('pointerdown', onMove); cv.addEventListener('pointermove', onMove); window.addEventListener('keydown', onKey);
    const g = cv.getContext('2d');
    const bg = Array.from({ length: 40 }, (_, k) => ({ x: (k * 97) % 100 / 100, y: (k * 53) % 100 / 100, r: 0.6 + (k % 3) * 0.5, p: k }));
    const frame = now => {
      if (stopped) return;
      if (!this.alive) { cleanup(); return; }
      acc += Math.min(250, now - last); last = now;
      while (acc >= 50 && sim.i < sim.end) {
        const w = Math.round(want * 1000) / 1000;
        path.push(w);
        for (const e of sim.step(w)) {
          if (e.t === 'bomb' || e.t === 'meteor') { UI.haptic('warning'); if (Sfx.ctx) Sfx.lose(); }
          else if (e.t === 'miss') { }
          else { UI.haptic(e.t === 'gold' ? 'medium' : 'select'); if (Sfx.ctx) Sfx.bell(Sfx.SCALE[Math.min(7, (e.combo || 0) % 8)] * (e.t === 'gold' ? 1.5 : 1), Sfx.ctx.currentTime, 0.05, 0.25, 0.3); }
          fx.push({ x: e.x, y: 0.82, t0: now, text: e.t === 'miss' ? 'комбо сброшено' : (e.pts > 0 ? '+' : '') + e.pts, c: e.pts < 0 || e.t === 'miss' ? '#FF8A84' : e.t === 'gold' ? '#FFE38F' : '#FFC46B' });
        }
        acc -= 50;
      }
      // отрисовка
      { const b = cv.getBoundingClientRect(); if (Math.abs(Math.round(b.width * dpr) - cv.width) > 1 || Math.abs(Math.round(b.height * dpr) - cv.height) > 1) fit(); }
      const W = cv.width, H = cv.height, frac = Math.min(1, acc / 50);
      g.clearRect(0, 0, W, H);
      for (const s of bg) { g.globalAlpha = 0.25 + 0.25 * Math.sin(now / 700 + s.p); g.fillStyle = '#FFE7C2'; g.beginPath(); g.arc(s.x * W, s.y * H, s.r * dpr, 0, 7); g.fill(); }
      g.globalAlpha = 1;
      const R = Math.min(W, H) * 0.045;
      for (const o of sim.objs) {
        const x = o.x * W, y = (o.y + o.v * 0.05 * frac) * H, rot = (o.rot + now / 8) * Math.PI / 180;
        if (o.t === 'star') drawStar(g, x, y, R, rot, '#FFA53A', 'rgba(255,140,39,0.8)');
        else if (o.t === 'gold') drawStar(g, x, y, R * 1.3, rot, '#FFE38F', 'rgba(255,220,120,1)');
        else if (o.t === 'gem') { g.save(); g.translate(x, y); g.rotate(Math.PI / 4); g.shadowColor = '#7FE3FF'; g.shadowBlur = R; g.fillStyle = '#6FD8FF'; g.fillRect(-R * 0.7, -R * 0.7, R * 1.4, R * 1.4); g.restore(); }
        else if (o.t === 'clock') { g.save(); g.shadowColor = '#FFFFFF'; g.shadowBlur = R; g.fillStyle = '#F5F0FF'; g.beginPath(); g.arc(x, y, R * 0.85, 0, 7); g.fill(); g.strokeStyle = '#1A0E00'; g.lineWidth = 2 * dpr; g.beginPath(); g.moveTo(x, y); g.lineTo(x, y - R * 0.55); g.moveTo(x, y); g.lineTo(x + R * 0.4, y); g.stroke(); g.restore(); }
        else if (o.t === 'bomb') { g.save(); g.fillStyle = '#2A2530'; g.shadowColor = 'rgba(255,60,60,0.8)'; g.shadowBlur = R * 0.8; g.beginPath(); g.arc(x, y, R * 0.9, 0, 7); g.fill(); g.fillStyle = (now / 120 | 0) % 2 ? '#FF5A4E' : '#FFC46B'; g.beginPath(); g.arc(x + R * 0.55, y - R * 0.75, R * 0.25, 0, 7); g.fill(); g.restore(); }
        else if (o.t === 'meteor') { g.save(); const gr = g.createLinearGradient(x, y - R * 4, x, y); gr.addColorStop(0, 'rgba(255,90,60,0)'); gr.addColorStop(1, 'rgba(255,90,60,0.9)'); g.fillStyle = gr; g.fillRect(x - R * 0.35, y - R * 4, R * 0.7, R * 4); g.fillStyle = '#FF6A4A'; g.shadowColor = '#FF6A4A'; g.shadowBlur = R; g.beginPath(); g.arc(x, y, R * 0.7, 0, 7); g.fill(); g.restore(); }
      }
      // корзина
      shown += (sim.bx - shown) * 0.5;
      const bx = shown * W, by = 0.86 * H, bw = 0.24 * W, bh = Math.max(14 * dpr, H * 0.05);
      if (sim.magnet > 0) { g.save(); g.strokeStyle = 'rgba(111,216,255,' + (0.35 + 0.25 * Math.sin(now / 90)) + ')'; g.lineWidth = 3 * dpr; g.beginPath(); g.arc(bx, by, bw * 0.75, Math.PI, 0); g.stroke(); g.restore(); }
      g.save(); g.shadowColor = 'rgba(255,140,39,0.7)'; g.shadowBlur = 18 * dpr;
      const bh2 = bh * 1.45;
      const gr = g.createLinearGradient(bx, by, bx, by + bh2); gr.addColorStop(0, sim.stun ? '#6F6A73' : '#FFB443'); gr.addColorStop(1, sim.stun ? '#4A4550' : '#E8620F');   // корзина как на баннере: плетёный корпус + светлый обод
      g.fillStyle = gr; g.beginPath(); g.moveTo(bx - bw * 0.46, by); g.lineTo(bx + bw * 0.46, by); g.lineTo(bx + bw * 0.36, by + bh2); g.lineTo(bx - bw * 0.36, by + bh2); g.closePath(); g.fill(); g.restore();
      g.save(); g.strokeStyle = sim.stun ? 'rgba(40,36,44,0.6)' : 'rgba(185,80,12,0.55)'; g.lineWidth = 1.5 * dpr; g.beginPath();
      for (const k of [0.33, 0.66]) { const yy = by + bh2 * k, sh = 0.46 - 0.1 * k; g.moveTo(bx - bw * sh + 2 * dpr, yy); g.lineTo(bx + bw * sh - 2 * dpr, yy); }
      for (const k of [-0.2, 0, 0.2]) { g.moveTo(bx + bw * k, by); g.lineTo(bx + bw * k * 0.8, by + bh2); }
      g.stroke();
      const rh = Math.max(6 * dpr, bh * 0.45); g.fillStyle = sim.stun ? '#8A848F' : '#FFE0A0'; g.beginPath(); g.roundRect ? g.roundRect(bx - bw / 2, by - rh / 2, bw, rh, rh / 2) : g.rect(bx - bw / 2, by - rh / 2, bw, rh); g.fill();
      g.fillStyle = 'rgba(255,255,255,0.7)'; g.fillRect(bx - bw * 0.4, by - rh * 0.25, bw * 0.4, Math.max(1, rh * 0.2)); g.restore();
      // всплывающие очки
      for (let k = fx.length - 1; k >= 0; k--) { const f = fx[k], a = (now - f.t0) / 700; if (a >= 1) { fx.splice(k, 1); continue; }
        g.globalAlpha = 1 - a; g.fillStyle = f.c; g.font = '800 ' + Math.round(18 * dpr) + 'px Evolventa, sans-serif'; g.textAlign = 'center'; g.fillText(f.text, f.x * W, (f.y - a * 0.12) * H); }
      g.globalAlpha = 1;
      // счёт, время, комбо
      const left = Math.max(0, (sim.end - sim.i) * 0.05), fin = sim.i >= sim.end - 100;
      g.fillStyle = '#FFFFFF'; g.textAlign = 'left'; g.font = '800 ' + Math.round(30 * dpr) + 'px Evolventa, sans-serif'; g.fillText(String(sim.score), 16 * dpr, 40 * dpr);
      g.textAlign = 'right'; g.font = '700 ' + Math.round(16 * dpr) + 'px Evolventa, sans-serif'; g.fillStyle = fin ? '#FFE38F' : '#C9C3CC';
      g.fillText((fin ? 'звездопад ×2 · ' : '') + left.toFixed(1) + ' с', W - 16 * dpr, 34 * dpr);
      g.fillStyle = 'rgba(255,255,255,0.1)'; g.fillRect(16 * dpr, 52 * dpr, W - 32 * dpr, 4 * dpr);
      g.fillStyle = fin ? '#FFE38F' : '#FF8C27'; g.fillRect(16 * dpr, 52 * dpr, (W - 32 * dpr) * Math.min(1, left / 30), 4 * dpr);
      if (sim.combo >= 10) { g.textAlign = 'left'; g.fillStyle = '#4CE06A'; g.font = '800 ' + Math.round(16 * dpr) + 'px Evolventa, sans-serif'; g.fillText('комбо ×' + (sim.combo >= 25 ? 3 : 2) + ' · ' + sim.combo, 16 * dpr, 78 * dpr); }
      if (sim.i >= sim.end) { cleanup(); self.finish(path, sim); return; }
      requestAnimationFrame(frame);
    };
    const cleanup = () => { stopped = true; cv.removeEventListener('pointerdown', onMove); cv.removeEventListener('pointermove', onMove); window.removeEventListener('keydown', onKey); };
    requestAnimationFrame(t => { last = t; frame(t); });
  }
  async finish(path, sim) {
    let r;
    try { r = await api('/catch/finish', { body: { id: this.round.id, path } }); }
    catch (e) { UI.err(e); this.setState({ phase: 'idle' }); try { this.d = await api('/catch'); App.schedule(); } catch (_) { } return; }
    this.d = r.state;
    if (r.prize) { UI.haptic('success'); if (Sfx.ctx) Sfx.win(true); } else if (Sfx.ctx) Sfx.win(false);
    this.setState({ phase: 'result', res: r });
  }
  renderVals() {
    const self = this, d = this.d || { left: 0, prizes: [] }, st = this.state, res = st.res;
    const prizeText = p => p.kind === 'disc' ? 'скидка ' + F.num(p.val) + '% на сутки' : '+' + p.val + ' ★ к покупке';
    const next = d.next_at ? 'новая попытка через ' + F.left(Math.max(0, d.next_at - Date.now() / 1000)) : '';
    const s = res && res.stats;
    const colors = ['#FF8C27', '#FCB825', '#FFC46B', '#FFFFFF', '#32D74B'];
    return {
      left: d.left, sub: (d.plus ? 'grace plus: ' : '') + d.total + ' ' + F.plural(d.total, 'попытка', 'попытки', 'попыток') + ' в сутки' + (d.bonus ? ' (+' + d.bonus + ' за покупки)' : ''),
      showIdle: st.phase === 'idle', showCount: st.phase === 'count', showResult: st.phase === 'result', count: st.count,
      prizes: (d.prizes || []).map(p => ({ score: p.score + ' очк.', text: prizeText(p), mark: p.got ? '✓ получен' : '', bg: p.got ? 'rgba(50,215,75,0.08)' : '#141217', border: p.got ? 'rgba(50,215,75,0.35)' : 'rgba(255,255,255,0.08)' })),
      bestText: 'лучший за 24 ч: ' + (d.best24 || 0) + ' · рекорд: ' + (d.record || 0) + ' · приз — один раз за 24 ч за лучший порог',
      canPlay: d.left > 0, noTries: d.left <= 0, noTriesText: 'попытки кончились' + (next ? ' — ' + next : '') + '. каждая покупка звёзд даёт +1 попытку',
      playText: st.busy ? 'загружаем…' : 'играть', playOp: st.busy ? '0.6' : '1',
      resScore: res ? res.score : 0, resPrize: res ? res.prize : '',
      resStats: s ? '★ ' + s.star + ' · 🌟 ' + s.gold + ' · 💎 ' + s.gem + ' · ⏱ ' + s.clock + ' · 💣 ' + s.bomb + ' · комбо ' + s.best_combo : '',
      resNote: res && !res.prize ? ((d.prizes || []).some(p => !p.got) ? 'до приза: ' + ((d.prizes.find(p => !p.got) || {}).score || 0) + ' очков' : 'все призы за 24 часа уже получены') : '',
      conf: res && res.prize ? Array.from({ length: 36 }, (_, i) => ({ l: ((i * 37) % 100) + '%', c: colors[i % 5], d: ((i % 9) * 0.09) + 's' })) : [],
      play() { self.play(); }, back() { App.back(); }, toBuy() { App.go('Main', {}, { tab: true }); },
    };
  }
}

/* ---------------- «5 букв» (02.11.2026): угадай слово, как в Тинькофф. слово знает только сервер ---------------- */
const WL_KEYS = [['й', 'ц', 'у', 'к', 'е', 'н', 'г', 'ш', 'щ', 'з', 'х', 'ъ'], ['ф', 'ы', 'в', 'а', 'п', 'р', 'о', 'л', 'д', 'ж', 'э'], ['ввод', 'я', 'ч', 'с', 'м', 'и', 'т', 'ь', 'б', 'ю', '⌫']];
const WL_CODE = 'KeyQ:й KeyW:ц KeyE:у KeyR:к KeyT:е KeyY:н KeyU:г KeyI:ш KeyO:щ KeyP:з BracketLeft:х BracketRight:ъ KeyA:ф KeyS:ы KeyD:в KeyF:а KeyG:п KeyH:р KeyJ:о KeyK:л KeyL:д Semicolon:ж Quote:э KeyZ:я KeyX:ч KeyC:с KeyV:м KeyB:и KeyN:т KeyM:ь Comma:б Period:ю'
  .split(' ').reduce((o, x) => { const [k, v] = x.split(':'); o[k] = v; return o; }, {});
const WL_BG = { g: '#2E9E48', y: '#E08A1E', b: '#34303A' };

class WordleScreen extends Screen {
  constructor(p) { super(p); this.state = { cur: '', busy: false, msg: '', shake: false, flipRow: -1, pop: -1, showRes: false, intro: false }; this.d = null; }
  async load() {
    this.d = await api('/wordle');
    const g = this.d.game;
    this.state.showRes = !!(g && g.done);
    this.state.intro = !g;
    if (!this._kb) {   // физическая клавиатура (компьютер): русская раскладка или те же клавиши на английской
      this._kb = e => { if (!this.alive) return window.removeEventListener('keydown', this._kb); if (e.ctrlKey || e.metaKey || e.altKey) return;
        if (e.key === 'Enter') { e.preventDefault(); return this.submit(); }
        if (e.key === 'Backspace') { e.preventDefault(); return this.del(); }
        const k = String(e.key || '').toLowerCase().replace('ё', 'е');
        const ch = /^[а-я]$/.test(k) ? k : WL_CODE[e.code];
        if (ch) { e.preventDefault(); this.type(ch); } };
      window.addEventListener('keydown', this._kb);
    }
  }
  unmount() { super.unmount(); if (this._kb) window.removeEventListener('keydown', this._kb); }
  playing() { const g = this.d && this.d.game; return !!(g && !g.done) && !this.state.busy; }
  say(msg, shake) {
    const id = Date.now(); this._msg = id;
    this.setState({ msg, shake: !!shake });
    if (shake) UI.haptic('error');
    this.later(1700, () => { if (this._msg === id) this.setState({ msg: '', shake: false }); });
  }
  type(ch) {
    if (!this.playing() || this.state.flipRow >= 0) return;
    if (this.state.cur.length >= 5) return;
    UI.haptic('select');
    this.setState({ cur: this.state.cur + ch, pop: this.state.cur.length });
  }
  del() { if (!this.playing() || !this.state.cur) return; UI.haptic('select'); this.setState({ cur: this.state.cur.slice(0, -1), pop: -1 }); }
  async start() {
    if (this.state.busy) return;
    UI.haptic('medium'); this.setState({ busy: true });
    try { this.d = await api('/wordle/start', { body: {} }); this.setState({ busy: false, intro: false, showRes: false, cur: '', flipRow: -1 }); }
    catch (e) { UI.err(e); this.setState({ busy: false }); }
  }
  async submit() {
    if (!this.playing() || this.state.flipRow >= 0) return;
    const w = this.state.cur;
    if (w.length < 5) return this.say('нужно 5 букв', true);
    this.setState({ busy: true });
    let r;
    try { r = await api('/wordle/guess', { body: { id: this.d.game.id, word: w } }); }
    catch (e) { this.setState({ busy: false }); return this.say(e && e.message ? e.message : 'ошибка', true); }
    this.d = r;
    const g = r.game, row = g ? g.n - 1 : -1;
    this.setState({ busy: false, cur: '', pop: -1, flipRow: row });
    if (Sfx.ctx) Sfx.bell && Sfx.bell(Sfx.SCALE[2], Sfx.ctx.currentTime, 0.04, 0.2, 0.2);
    this.later(5 * 220 + 520, () => {
      this.setState({ flipRow: -1 });
      if (g && g.done) {
        if (g.solved) { UI.haptic('success'); this.setState({ jump: row }); if (Sfx.ctx) Sfx.win(true); }
        else { UI.haptic('warning'); if (Sfx.ctx) Sfx.win(false); }
        this.later(g.solved ? 650 : 200, () => this.setState({ showRes: true, jump: -1 }));
      }
    });
  }
  renderVals() {
    const self = this, st = this.state, d = this.d || { left: 0, total: 0, attempts: 6, prizes: [] }, g = d.game;
    const N = d.attempts || 6;
    const app = document.getElementById('app'), W = (app && app.clientWidth) || window.innerWidth, H = (app && app.clientHeight) || window.innerHeight;
    // на телефоне клавиатура выше: снизу полоска жестов и пальцу неудобно у самого края (владелец, 02.11.2026)
    const mobile = !(IN_TG && TG && ['tdesktop', 'macos', 'unigram', 'weba', 'webk', 'web'].indexOf(TG.platform) >= 0) && W < 700;
    const kbBottom = mobile ? 40 : 16;
    // клавиши: кнопка занимает всю ячейку (зазоры между нарисованными клавишами тоже нажимаются), высота — по экрану
    const keyH = H >= 760 ? 54 : H >= 640 ? 50 : 44, keyCell = keyH + 6;
    const keysH = st.showRes ? 230 : 3 * keyCell + 2 + kbBottom;
    const gap = W < 360 ? 5 : 6;
    const tile = Math.max(30, Math.floor(Math.min(62, (W - 32 - gap * 4) / 5, (H - 76 - keysH - 24 - gap * (N - 1)) / N)));
    const playing = !!(g && !g.done);
    const rows = [];
    const keyMark = {};
    const rank = { g: 3, y: 2, b: 1 };
    (g ? g.rows : []).forEach((r, i) => { if (i === st.flipRow) return; for (let j = 0; j < 5; j++) { const ch = r.w[j], m = r.m[j]; if (!keyMark[ch] || rank[m] > rank[keyMark[ch]]) keyMark[ch] = m; } });
    for (let i = 0; i < N; i++) {
      const r = g && g.rows[i];
      const cells = [];
      for (let j = 0; j < 5; j++) {
        if (r) {
          const flip = i === st.flipRow;
          cells.push({ ch: r.w[j], bg: WL_BG[r.m[j]], border: WL_BG[r.m[j]], cls: flip ? 'wflip' : '', delay: flip ? (j * 0.22) + 's' : '0s' });
        } else if (playing && g && i === g.rows.length) {
          const ch = st.cur[j] || '';
          cells.push({ ch, bg: '#141217', border: ch ? '#6F6A73' : '#2A2630', cls: j === st.pop && ch ? 'wpop' : '', delay: '0s' });
        } else cells.push({ ch: '', bg: '#0F0D11', border: '#221F26', cls: '', delay: '0s' });
      }
      const cls = (playing && g && i === g.rows.length && st.shake) ? 'wshake' : (st.jump === i ? 'wjump' : '');
      rows.push({ cells, cls });
    }
    const keys = WL_KEYS.map(row => row.map(t => {
      const wide = t === 'ввод' || t === '⌫', m = keyMark[t];
      return { t, isBack: t === '⌫', isText: t !== '⌫', aria: t === '⌫' ? 'стереть' : t, flex: wide ? 1.55 : 1, fs: t === 'ввод' ? 13 : W < 360 ? 15 : 17,
        bg: m ? WL_BG[m] : t === 'ввод' ? (st.cur.length === 5 ? 'linear-gradient(135deg, #FF8C27, #FCB825)' : '#3A3540') : '#2A2630',
        fg: t === 'ввод' && st.cur.length === 5 ? '#1A0E00' : m === 'b' ? '#8A848F' : '#FFFFFF',
        press(e) { if (e && e.preventDefault) e.preventDefault(); if (e && e.button > 0) return; if (t === 'ввод') self.submit(); else if (t === '⌫') self.del(); else self.type(t); } };   // по касанию (pointerdown), а не по click: при быстром наборе click терялся
    }));
    const next = d.next_at ? 'новая игра через ' + F.left(Math.max(0, d.next_at - Date.now() / 1000)) : '';
    const n = g ? g.n : 0;
    const prizeWhen = p => p.from === p.to ? 'с ' + p.from + '-й' : 'с ' + p.from + '–' + p.to + '-й';
    const colors = ['#FF8C27', '#FCB825', '#FFC46B', '#FFFFFF', '#32D74B'];
    const isTest = !!(g && g.test);
    return {
      sub: 'у каждого своё слово',
      isTest, showLeft: !isTest, left: d.left, msg: st.msg, gap, tile, font: Math.round(tile * 0.5), keyCell, rows, keys,
      kbPad: 'calc(' + kbBottom + 'px + env(safe-area-inset-bottom, 0px))',
      showKeys: !st.showRes && !st.intro, showIntro: !!st.intro, showRes: !!st.showRes && !!g, attempts: N,
      prizes: (d.prizes || []).map(p => ({ when: prizeWhen(p) + ' попытки', text: p.text })),
      canStart: d.on && d.left > 0 && !playing, noGames: !playing && (!d.on || d.left <= 0),
      noGamesText: !d.on ? 'игра сейчас выключена' : 'игры кончились' + (next ? ' — ' + next : '') + '. каждая покупка звёзд даёт +1 игру',
      startText: st.busy ? 'загружаем…' : 'играть', startOp: st.busy ? '0.6' : '1',
      rulesNote: (d.games || 1) + ' ' + F.plural(d.games || 1, 'игра', 'игры', 'игр') + ' в сутки' + (d.bonus_max ? ' + 1 за каждую покупку звёзд (до ' + d.bonus_max + ')' : '') + '. попытка — только существительное из словаря, слово не из словаря попыткой не считается. буква может встречаться дважды',
      resTitle: g && g.solved ? 'угадали с ' + n + '-й попытки!' : 'не угадали', resColor: g && g.solved ? '#4CE06A' : '#FF8A84',
      resWord: g && g.done && !g.solved ? g.word : '', resPrize: g && g.prize ? g.prize : '',
      buyText: d.left > 0 ? 'купить звёзды' : 'купить звёзды — +1 игра',
      hasConf: !!(st.showRes && g && g.solved), conf: st.showRes && g && g.solved ? Array.from({ length: 36 }, (_, i) => ({ l: ((i * 37) % 100) + '%', c: colors[i % 5], d: ((i % 9) * 0.09) + 's' })) : [],
      start() { self.start(); }, back() { App.back(); }, toBuy() { App.go('Main', {}, { tab: true }); },
    };
  }
}

/* ---------------- рулетка ---------------- */
const R_LABELS = ['3%', '5%', '7%', '10%', '15%', '50★', 'спин', 'VPN', 'VPN LTE', 'пусто'];

class RouletteScreen extends Screen {
  constructor(p) { super(p); this.state = { seq: this.makeSeq(null), pos: 5, anim: false, phase: 'ready', res: null }; }
  async load() { this.d = await api('/roulette'); this.syncLabels(); this.setState({ seq: this.makeSeq(null) }); this.every(30000, () => this.refresh()); this.tickLeft(); }
  // подписи ячеек барабана — из настоящего списка призов (он меняется в настройках), плюс «спин» и «пусто»
  syncLabels() { const l = [...new Set((this.d.odds || []).map(o => o.label).concat(['спин', 'пусто']))]; if (l.length > 3) R_LABELS.splice(0, R_LABELS.length, ...l); }
  // вернулся из канала — проверяем подписку сразу и еще пару раз
  waitSub() { [1500, 4000, 8000].forEach(ms => this.later(ms, () => this.refresh())); }
  async refresh() { if (this.state.phase === 'spinning') return; try { this.d = await api('/roulette'); this.syncLabels(); App.schedule(); } catch (e) { } }
  tickLeft() { this.every(1000, () => { if (this.d && this.d.free_in > 0) { this.d.free_in--; if (this.d.free_in === 0) this.d.free = true; App.schedule(); } }); }
  makeSeq(target) {
    const L = R_LABELS, seq = [];
    for (let i = 0; i < 44; i++) {
      const ch = L.filter(l => !seq.length || l !== seq[seq.length - 1]);
      seq.push(ch[Math.floor(Math.random() * ch.length)]);
    }
    if (target) {
      seq[38] = target;
      [37, 39].forEach(j => { if (seq[j] === target) seq[j] = L.filter(l => l !== target)[Math.floor(Math.random() * 3)]; });
    }
    return seq;
  }
  /* щелчки и вибро синхронно с ячейками, проходящими под рамкой */
  followStrip(onEnd) {
    const strip = document.querySelector('[data-strip]');
    if (!strip) return onEnd();
    let last = null, lastT = performance.now(), done = false;
    const finish = () => { if (done) return; done = true; onEnd(); };
    const loop = now => {
      if (done || !this.alive) return;
      const m = new DOMMatrixReadOnly(getComputedStyle(strip).transform);
      const idx = Math.floor((175 - m.m41) / 70);
      if (last !== null && idx !== last) {
        const dt = now - lastT; lastT = now;
        Sfx.tick(Math.min(1, 60 / Math.max(dt, 16)), idx);
        if (dt > 45) UI.haptic('select');
      }
      last = idx;
      requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
    strip.addEventListener('transitionend', finish, { once: true });
    setTimeout(finish, 3900);
  }
  renderVals() {
    const self = this, st = this.state, d = this.d;
    const cellStyle = (l, center) => {
      const empty = l === 'пусто', good = /%|★/.test(l);
      return { label: l, fs: l.length > 5 ? '12px' : '18px',
        bg: center && st.phase === 'done' ? 'linear-gradient(140deg, #FF8C27, #FCB825)' : empty ? '#1A181D' : '#221F26',
        fg: center && st.phase === 'done' ? '#1A0E00' : empty ? '#6F6A73' : good ? '#FFC46B' : '#E7E2E9' };
    };
    const cells = st.seq.map((l, i) => cellStyle(l, i === st.pos));
    const blockedBy = !d.has_username ? 'Нужен @username в Telegram' : !d.sub ? 'Подпишитесь на канал' : d.lock ? 'Сначала используйте скидку' : null;
    const canSpin = st.phase !== 'spinning' && !blockedBy && (d.free || d.bonus > 0);
    const res = st.res;
    const empty = res && res.label === 'пусто';
    const SUBS = { 'VPN': 'стандартный тариф', 'VPN LTE': 'обход глушилок' };
    const prizes = d.odds.map(o => {
      const lbl = o.label === 'VPN LTE' ? 'LTE' : o.label;
      const T2 = { discount_fast: 'Скидка ' + F.num(o.val) + '% на 2 часа', discount_min: 'Скидка ' + F.num(o.val) + '% на заказ от 300 звёзд', bonus_stars: '+' + F.num(o.val) + ' звёзд к следующей покупке',
        friend: 'Скидка ' + F.num(o.val) + '% для друга', gift_bear: 'Подарок Telegram: мишка', gift_heart: 'Подарок Telegram: сердечко', trust: 'Скидка ' + F.num(o.val) + '% в Trust Market' };
      const S2 = { discount_fast: 'сгорает через 2 часа', discount_min: 'действует 3 дня', bonus_stars: 'придут вместе с покупкой', friend: 'промокод на первую покупку друга', gift_bear: 'после первой покупки', gift_heart: 'после первой покупки', trust: 'одноразовый промокод — наш магазин аккаунтов' };
      const title = T2[o.type] ? T2[o.type] : o.type === 'discount' ? 'Скидка ' + o.label : o.type === 'stars' ? o.val + ' звёзд на аккаунт' : o.type.indexOf('vpn') === 0 ? 'Подписка richvpn на месяц' : o.type === 'spin' ? 'Бонусный спин' : o.label;
      const sub = S2[o.type] ? S2[o.type] : o.type === 'stars' ? 'после первой покупки; новичкам — бонусный спин или скидка 7%' : (SUBS[o.label] || '');
      return { label: lbl, title, sub, hasSub: !!sub, pct: F.num(o.chance) + '%', bg: 'rgba(255,140,39,0.16)', fg: '#FFC46B' };
    });
    prizes.push({ label: '—', title: 'Пустой сектор', sub: '', hasSub: false, pct: F.num(d.empty) + '%', bg: '#1A181D', fg: '#6F6A73' });
    let btnText = st.phase === 'spinning' ? 'Крутим…' : canSpin ? (d.free ? 'Крутить рулетку' : 'Крутить бонусный спин') : (blockedBy || 'через ' + F.left(d.free_in));
    const btnTwo = st.phase !== 'spinning' && !canSpin && !blockedBy;   // ждём следующий спин: «следующий спин» / «через N ч N мин»
    return {
      ruleNote: d.plus
        ? 'У вас grace plus: два бесплатных спина, каждый восстанавливается через 24 часа после траты' + (d.plus_left != null ? ', сейчас доступно ' + d.plus_left : '') + ', а действующая скидка не мешает. Скидка действует ' + d.ttl_days + ' ' + F.plural(d.ttl_days, 'день', 'дня', 'дней') + ', потом сгорает. Звёзды приходят моментально.'
        : 'Крутить можно раз в 24 часа. Скидка действует ' + d.ttl_days + ' ' + F.plural(d.ttl_days, 'день', 'дня', 'дней') + ', потом сгорает; пока она действует, крутить нельзя — сначала используйте её. Звёзды приходят моментально. С grace plus — два спина в день, и скидка не мешает.',
      subOk: d.sub, subNo: !d.sub, channelUrl: d.channel_url, ttl: d.ttl_days + ' ' + F.plural(d.ttl_days, 'день', 'дня', 'дней'),
      isAdmin: G.me && G.me.is_admin, cells,
      tx: -(st.pos - 2) * 70, tr: st.anim ? 'transform 3.6s cubic-bezier(.12,.75,.15,1)' : 'none',
      frameClass: st.phase === 'done' ? 'glow' : '',
      note: st.phase === 'spinning' ? 'крутим…' : st.phase === 'done' ? 'выпало!' : 'испытайте удачу',
      hasResult: st.phase === 'done' && !!res,
      resLabel: res ? (res.label === 'VPN LTE' ? 'LTE' : res.label) : '', resTitle: res ? res.title : '', resText: res ? res.text : '',
      resLink: !!(res && res.link), resLinkText: (res && res.link_text) || 'Активировать купон', resOpen() { UI.haptic('light'); UI.open(res.link); },
      resBg: empty ? '#1A181D' : 'linear-gradient(140deg, #FF8C27, #FCB825)', resFg: empty ? '#C9C3CC' : '#1A0E00',
      canSpin, disabled: !canSpin && d.sub, btnText, btnTwo, btnOne: !btnTwo,
      btnBg: canSpin || !d.sub ? 'linear-gradient(135deg, #FF8C27, #FCB825)' : '#221F26', btnFg: canSpin || !d.sub ? '#1A0E00' : '#9A949E',
      btnShadow: canSpin || !d.sub ? '0 14px 36px rgba(255,140,39,0.45), inset 0 1px 0 rgba(255,255,255,0.45)' : 'none',
      // точное время — на кнопке; в карточке коротко, чтобы влезало в полширины
      freeTxt: d.free ? 'доступен' : 'через ' + (d.free_in >= 3600 ? Math.round(d.free_in / 3600) + ' ч' : Math.max(1, Math.ceil(d.free_in / 60)) + ' мин'), bonus: d.bonus, prizes,
      async spin() {
        if (!canSpin) { if (!d.sub) { UI.haptic('light'); UI.open(d.channel_url); self.waitSub(); } return; }
        Sfx.init();
        UI.haptic('heavy');
        self.setState({ phase: 'spinning', res: null, anim: false, pos: 5, seq: self.makeSeq(null) });
        let r;
        try { r = await api('/roulette/spin', { method: 'POST' }); }
        catch (e) { UI.err(e); self.setState({ phase: 'ready' }); return; }
        if (r.need_sub) { self.setState({ phase: 'ready' }); d.sub = false; UI.open(r.channel_url); return; }
        self.setState({ seq: self.makeSeq(r.label), pos: 5, anim: false });
        requestAnimationFrame(() => requestAnimationFrame(() => {
          Sfx.whoosh();
          self.setState({ pos: 38, anim: true });
          requestAnimationFrame(() => self.followStrip(() => {
            Object.assign(d, { free: r.free, free_in: r.free_in, bonus: r.bonus, lock: r.lock });
            const lose = r.label === 'пусто';
            if (lose) { Sfx.lose(); UI.haptic('warning'); } else { Sfx.win(r.type === 'stars' || r.type === 'vpn_bypass' || (r.type === 'discount' && r.val >= 10)); UI.haptic('success'); }
            self.setState({ phase: 'done', res: r });
          }));
        }));
      },
    };
  }
}
