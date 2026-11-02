// сайт grace stars: витрина без входа, вход через бота, оплата (QR СБП на странице), живой статус заказа.
// все цены и заказы — тот же api, что у мини-аппа (webapp_api.py); вход дает токен X-Site.

const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const money = x => (Math.round(Number(x) * 100) / 100).toLocaleString('ru-RU', { maximumFractionDigits: 2 });
const int = x => Math.round(Number(x)).toLocaleString('ru-RU');
const plural = (n, a, b, c) => { n = Math.abs(n) % 100; const d = n % 10; return n > 10 && n < 20 ? c : d > 1 && d < 5 ? b : d === 1 ? a : c; };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const UN_RE = /^[A-Za-z][A-Za-z0-9_]{4,31}$/;
const store = {
  get(k) { try { return localStorage.getItem(k); } catch (_) { return null; } },
  set(k, v) { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch (_) {} },
};
const secTxt = s => s == null ? '' : s < 60 ? `${Math.max(1, Math.round(s))} сек` : `${Math.round(s / 60)} мин`;

const S = {
  token: store.get('grace_site'),
  guest: null,          // /api/site/shop — витрина до входа
  pshop: null,          // /api/shop — цены и скидки вошедшего
  me: null,
  sel: { kind: 'stars', n: 500 },
  custom: '',
  customPrice: {},
  to: 'other',
  toName: '',
  rcp: null,            // {state, name, photo, for}
  star: null,
};

async function api(path, opt = {}) {
  const h = { 'Content-Type': 'application/json' };
  if (S.token) h['X-Site'] = S.token;
  let r;
  try {
    r = await fetch(path, { method: opt.method || 'GET', headers: h, body: opt.body ? JSON.stringify(opt.body) : undefined });
  } catch (_) {
    throw new Error('нет связи с сервером — проверьте интернет');
  }
  let d = {};
  try { d = await r.json(); } catch (_) {}
  if (r.status === 401 && S.token && !opt.noAuthReset) { logoutLocal(); throw new Error('сессия истекла — войдите еще раз'); }
  if (!r.ok) { const e = new Error(d.error || `ошибка ${r.status}`); e.status = r.status; throw e; }
  return d;
}

function toast(msg, ms = 3200) {
  const t = document.createElement('div');
  t.className = 'toast';
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), ms);
}

// ------------------------------------------------------------ цены

function packInfo(n) {
  const p = S.pshop && S.pshop.packs.find(x => x.n === n);
  if (p) return { price: p.price, old: p.old, disc: p.disc };
  if (S.pshop && S.customPrice['u' + n]) return { price: S.customPrice['u' + n] };
  const g = S.guest && S.guest.packs.find(x => x.n === n);
  return g ? { price: g.price } : null;
}
function premPrice(m) {
  const src = (S.pshop && S.pshop.premium) || (S.guest && S.guest.premium) || [];
  const x = src.find(p => p.m === m);
  return x ? x.price : null;
}
function selPrice() {
  if (S.sel.kind === 'premium') return premPrice(S.sel.m);
  if (S.sel.custom) return S.customPrice[(S.token ? 'u' : 'g') + S.sel.n] ?? null;
  const p = packInfo(S.sel.n);
  return p ? p.price : null;
}
async function loadCustomPrice(n) {
  const key = (S.token ? 'u' : 'g') + n;
  if (S.customPrice[key] != null) return;
  try {
    const d = await api(S.token ? `/api/price?n=${n}` : `/api/site/price?n=${n}`);
    S.customPrice[key] = d.price;
  } catch (e) { S.customErr = e.message; }
  renderTicket(); renderPacks(true);   // перерисовать и цены плиток (пакет 5000 берет цену отдельным запросом); фокус в поле сохраняется
}

// ------------------------------------------------------------ отрисовка

function renderChips() {
  const g = S.guest; if (!g) return;
  const c = [];
  if (g.rating) c.push(`<span class="tchip"><span style="color:var(--acc2);font-weight:700">★ ${String(g.rating).replace('.', ',')}</span>${g.reviews_n} ${plural(g.reviews_n, 'отзыв', 'отзыва', 'отзывов')}</span>`);
  c.push(g.paused ? `<span class="tchip"><span class="dot bad"></span>продажи на паузе</span>` : `<span class="tchip"><span class="dot"></span>продажи идут</span>`);
  if (g.delivery) c.push(`<span class="tchip">выдача ≈ ${secTxt(g.delivery)}</span>`);
  const unit = S.pshop ? S.pshop.unit : g.unit;
  c.push(`<span class="tchip">1 ⭐ = ${money(unit)} ₽</span>`);
  $('chips').innerHTML = c.join('');
  if (g.delivery) $('how3').textContent = `в среднем через ${secTxt(g.delivery)} после оплаты. страница сама покажет, когда дошло`;
}

const STAR_SIZES = [[22], [20, 24], [20, 26, 20], [22, 30, 22], [24, 32, 24], [24, 34, 24], [26, 36, 26]];
function renderPacks(full = true) {
  const g = S.guest; if (!g) return;
  const grid = $('pack-grid');
  const tiles = g.packs.map((gp, i) => {
    const n = gp.n, info = packInfo(n) || gp;
    const on = S.sel.kind === 'stars' && !S.sel.custom && S.sel.n === n;
    const stars = STAR_SIZES[Math.min(i, STAR_SIZES.length - 1)].map(s => `<svg width="${s}" height="${s}" fill="url(#gsg)"><use href="#st"/></svg>`).join('');
    const per = n >= 500 ? `<span class="per">${money(info.price / n)} ₽ за ⭐</span>` : '';
    const price = info.old ? `<span class="pr disc">${money(info.price)} ₽</span><span class="old">${money(info.old)} ₽</span>` : `<span class="pr">${money(info.price)} ₽</span>`;
    return `<button type="button" class="pk${on ? ' on' : ''}" data-n="${n}" aria-pressed="${on}">${n === g.hit ? '<span class="hit">хит</span>' : ''}<span class="stars fl" style="animation-delay:${-i * 0.7}s">${stars}</span><b>${int(n)}</b>${price}${per}</button>`;
  });
  const con = !!(S.sel.kind === 'stars' && S.sel.custom);   // строго true/false: classList.toggle(x, undefined) просто переключает класс туда-обратно
  const cp = con && S.custom ? S.customPrice[(S.token ? 'u' : 'g') + S.sel.n] : null;
  tiles.push(`<div class="pk custom${con ? ' on' : ''}" id="custom-tile">
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#FFA53A" stroke-width="2" stroke-linecap="round"><path d="M4 20l4-1 11-11-3-3L5 16z"/></svg>
    <input id="custom" type="text" inputmode="numeric" maxlength="5" placeholder="своё число" aria-label="своё количество звёзд" value="${esc(S.custom)}">
    <span class="per" id="custom-note">${cp != null ? money(cp) + ' ₽' : `от ${int(g.min)} до ${int(g.max)}`}</span></div>`);
  if (full || !$('custom')) {
    const focused = document.activeElement && document.activeElement.id === 'custom';
    grid.innerHTML = tiles.join('');
    if (focused) { const i = $('custom'); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }
  } else {
    // не трогаем поле ввода, пока человек печатает — только плитки и подпись
    grid.querySelectorAll('.pk[data-n]').forEach(b => b.classList.toggle('on', S.sel.kind === 'stars' && !S.sel.custom && +b.dataset.n === S.sel.n));
    $('custom-tile').classList.toggle('on', con);
    $('custom-note').textContent = cp != null ? money(cp) + ' ₽' : `от ${int(g.min)} до ${int(g.max)}`;
  }
}

function renderPrems() {
  const src = (S.pshop && S.pshop.premium) || (S.guest && S.guest.premium) || [];
  const word = m => m === 3 ? 'месяца' : 'месяцев';
  $('prem-grid').innerHTML = src.map(p => {
    const on = S.sel.kind === 'premium' && S.sel.m === p.m;
    return `<button type="button" class="pm${on ? ' on' : ''}" data-m="${p.m}" aria-pressed="${on}"><b>${p.m}</b><span>${word(p.m)}</span><i>${p.price ? money(p.price) + ' ₽' : '—'}</i></button>`;
  }).join('');
}

function recipientName() {
  if (S.me && S.to === 'self') return S.me.username || null;
  return S.toName && UN_RE.test(S.toName) ? S.toName : null;
}

function renderRcp() {
  const box = $('rcp');
  const name = recipientName();
  const r = S.rcp;
  if (S.to === 'self' && S.me && !S.me.username) {
    box.innerHTML = `<div class="rcp bad"><div class="t"><b>у вас нет @username</b><span>задайте его в настройках telegram или отправьте в подарок</span></div></div>`;
    return;
  }
  if (!name) {
    const raw = S.toName;
    box.innerHTML = raw.length >= 3 && !UN_RE.test(raw)
      ? `<div class="rcp bad"><div class="t"><b>проверьте ник</b><span>латиница, цифры и _, от 5 символов</span></div></div>` : '';
    return;
  }
  if (!r || r.for !== name.toLowerCase() || r.state === 'wait') {
    box.innerHTML = `<div class="rcp wait"><span class="spinner"></span><div class="t"><b>ищем @${esc(name)}…</b><span>покажем, на чей аккаунт уйдут звёзды</span></div></div>`;
    return;
  }
  if (r.state === 'ok') {
    const ava = r.photo ? `<span class="ava" style="width:40px;height:40px;border-radius:20px"><img src="${esc(r.photo)}" alt="" referrerpolicy="no-referrer"></span>`
      : `<span class="ava" style="width:40px;height:40px;border-radius:20px;font-size:16px">${esc((r.name || name)[0].toUpperCase())}</span>`;
    box.innerHTML = `<div class="rcp ok">${ava}<div class="t"><b>${esc(r.name || '@' + name)}</b><span>${S.sel.kind === 'premium' ? 'premium' : 'звёзды'} придут на этот аккаунт</span></div>
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#4CE06A" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg></div>`;
  } else if (r.state === 'not_found') {
    box.innerHTML = `<div class="rcp bad"><div class="t"><b>аккаунт @${esc(name)} не найден</b><span>проверьте ник — без него звёзды не отправить</span></div></div>`;
  } else if (r.state === 'not_user') {
    box.innerHTML = `<div class="rcp bad"><div class="t"><b>@${esc(name)} — канал или бот</b><span>звёзды можно отправить только пользователю</span></div></div>`;
  } else if (S.to === 'self' && S.me) {   // себе: аккаунт и так ваш, даже если fragment сейчас не ответил
    box.innerHTML = `<div class="rcp ok"><span class="ava" style="width:40px;height:40px;border-radius:20px;font-size:16px">${esc(name[0].toUpperCase())}</span><div class="t"><b>@${esc(name)}</b><span>это вы — ${S.sel.kind === 'premium' ? 'premium' : 'звёзды'} придут на ваш аккаунт</span></div></div>`;
  } else {
    box.innerHTML = '';   // проверить сейчас нельзя — проверим при оплате
  }
}

function renderTicket() {
  const price = selPrice();
  const prem = S.sel.kind === 'premium';
  $('t-icon').innerHTML = prem ? '<use href="#crown"/>' : '<use href="#st"/>';
  $('t-big').textContent = prem ? `${S.sel.m} мес` : int(S.sel.n || 0);
  $('t-sub').textContent = prem ? 'Telegram Premium' : `${plural(S.sel.n || 0, 'звезда', 'звезды', 'звёзд')} telegram`;
  const logged = !!S.me;
  $('seg').classList.toggle('hidden', !logged);
  $('to-self').classList.toggle('on', logged && S.to === 'self');
  $('to-other').classList.toggle('on', !logged || S.to === 'other');
  $('to-box').classList.toggle('hidden', logged && S.to === 'self');
  $('login-hint').classList.toggle('hidden', logged);
  renderRcp();
  const L = [];
  if (price != null) {
    if (prem) L.push(['Telegram Premium · ' + S.sel.m + ' мес', money(price) + ' ₽']);
    else L.push([`${int(S.sel.n)} ⭐ × ${money(price / S.sel.n)} ₽`, money(price) + ' ₽']);
    const info = !prem && !S.sel.custom ? packInfo(S.sel.n) : null;
    if (info && info.disc) L.push([`ваша скидка ${info.disc}%`, `<span style="color:var(--ok)">−${money(info.old - info.price)} ₽</span>`]);
    else if (!prem && S.pshop && S.pshop.discount && S.sel.custom) L.push([`ваша скидка ${S.pshop.discount}%`, '<span style="color:var(--ok)">учтена</span>']);
    if (logged && S.pshop && S.pshop.balance > 0) L.push(['на балансе', money(S.pshop.balance) + ' ₽']);
    const dl = S.guest && S.guest.delivery;
    if (dl) L.push(['выдача', `<span style="color:var(--ok)">≈ ${secTxt(dl)}</span>`]);
  }
  $('lines').innerHTML = L.map(([a, b]) => `<div class="ln"><span>${a}</span><span>${b}</span></div>`).join('')
    + ((S.pshop || S.guest || {}).high_price ? highPlate((S.pshop || S.guest).high_price) : '')
    + (S.pshop && S.pshop.best_time ? `<div class="best ${S.pshop.best_time.good ? 'good' : ''}"><b>grace plus · </b>${esc(S.pshop.best_time.text)}</div>` : '');
  $('pay-p').textContent = price != null ? money(price) + ' ₽' : '—';
  $('pay-t').textContent = logged ? 'оплатить' : 'войти и оплатить';
  const r = S.rcp, name = recipientName();
  const blocked = (S.guest && S.guest.paused) || price == null || !name || (r && r.for === name.toLowerCase() && (r.state === 'not_found' || r.state === 'not_user'));
  $('pay').disabled = !!blocked;
  const e = $('t-err');
  if (S.guest && S.guest.paused) { e.textContent = 'продажи временно на паузе — fragment недоступен. загляните через пару минут'; e.classList.remove('hidden'); }
  else if (S.tErr) { e.textContent = S.tErr; e.classList.remove('hidden'); }
  else e.classList.add('hidden');
}

// «сообщить, когда цена вернётся» (02.11.2026): кнопка в плашке «цена сейчас завышена» — бот напишет один раз, когда режим 30% выключится
function highPlate(hp) {
  const sub = !!(S.pshop && S.pshop.high_price && S.pshop.high_price.sub);
  return `<div class="best high"><b>${esc(hp.title)} · </b>${esc(hp.text)}`
    + `<button type="button" class="hpb${sub ? ' on' : ''}" data-pb-back${S.hpBusy ? ' disabled' : ''}>${sub ? '✓ сообщим в боте' : 'сообщить, когда цена вернётся'}</button></div>`;
}

async function priceBack() {
  if (!S.token) return openLogin(() => priceBack());
  const hp = S.pshop && S.pshop.high_price;
  if (!hp || S.hpBusy) return;
  S.hpBusy = true; renderTicket();
  try {
    const r = await api('/api/price_back', { method: 'POST', body: { on: !hp.sub } });
    hp.sub = !!r.sub;
    toast(r.sub ? 'напишем в Telegram-боте, когда цена вернётся к обычной' : 'не будем писать о цене');
  } catch (e) { toast(e.message); }
  S.hpBusy = false; renderTicket();
}

function renderMe() {
  const logged = !!S.me;
  $('login-btn').classList.toggle('hidden', logged);
  $('me').classList.toggle('hidden', !logged);
  if (logged) {
    const nm = S.me.username ? '@' + S.me.username : (S.me.first_name || 'вы');
    $('me-name').textContent = nm.length > 18 ? nm.slice(0, 16) + '…' : nm;
    $('me-ava').textContent = (S.me.username || S.me.first_name || 'g')[0].toUpperCase();
    $('me-bal').textContent = S.pshop ? `· ${money(S.pshop.balance)} ₽` : '';
    $('me-row').textContent = `баланс: ${money(S.pshop ? S.pshop.balance : S.me.balance || 0)} ₽`;
  }
  const ap = !!(logged && S.me.apip);
  $('nav-api').classList.toggle('hidden', !ap);
  $('me-api').classList.toggle('hidden', !ap);
}

function renderReviews() {
  const g = S.guest; if (!g || !g.reviews || !g.reviews.length) return;
  $('reviews').classList.remove('hidden');
  $('rv-sum').innerHTML = g.rating ? `★ ${String(g.rating).replace('.', ',')} <span class="mut" style="font-weight:400">· ${g.reviews_n} ${plural(g.reviews_n, 'отзыв', 'отзыва', 'отзывов')}</span>` : '';
  $('rv-grid').innerHTML = g.reviews.slice(0, 6).map(r => `<div class="cardx"><span class="rv-stars">${'★'.repeat(r.rating)}</span><span>«${esc(r.text)}»</span>
    <span class="mut2" style="font-size:13px">${esc(r.who)}${r.item ? ' · ' + esc(r.item) : ''}</span></div>`).join('');
}

function renderAll() { renderChips(); renderPacks(); renderPrems(); renderTicket(); renderMe(); }

// ------------------------------------------------------------ выбор

function select(sel) {
  S.sel = sel;
  S.tErr = null;
  if (S.star) S.star.bump(sel.kind === 'premium' ? 1.2 : Math.min(1.6, 0.6 + Math.log10(Math.max(50, sel.n || 50)) / 3));
  renderPacks(false); renderPrems(); renderTicket();
}

let rcpTimer = 0;
function lookupRecipient() {
  clearTimeout(rcpTimer);
  const name = recipientName();
  renderTicket();
  if (!name) return;
  const key = name.toLowerCase();
  if (S.rcp && S.rcp.for === key && S.rcp.state !== 'wait') return;
  S.rcp = { state: 'wait', for: key };
  renderRcp();
  rcpTimer = setTimeout(async () => {
    try {
      const d = await api(`/api/site/recipient?u=${encodeURIComponent(name)}`);
      if (recipientName() && recipientName().toLowerCase() === key) { S.rcp = { ...d, for: key }; renderTicket(); }
    } catch (_) {
      if (recipientName() && recipientName().toLowerCase() === key) { S.rcp = { state: 'unknown', for: key }; renderTicket(); }
    }
  }, 550);
}

function cleanName(v) {
  v = String(v || '').trim();
  const m = v.match(/(?:t\.me\/|telegram\.me\/)([A-Za-z0-9_]+)/i);
  if (m) v = m[1];
  return v.replace(/^@+/, '').replace(/\s+/g, '');
}

// ------------------------------------------------------------ окна

let modalClose = null;
function openModal(html, { wide = false, onClose = null } = {}) {
  closeModal();
  const root = $('modal-root');
  root.innerHTML = `<div class="modal" id="modal"><div class="box${wide ? ' wide' : ''}" role="dialog" aria-modal="true"><button class="x" type="button" id="m-x" aria-label="закрыть">✕</button><div id="m-body">${html}</div></div></div>`;
  modalClose = onClose;
  $('m-x').onclick = closeModal;
  $('modal').addEventListener('mousedown', e => { if (e.target.id === 'modal') closeModal(); });
  document.body.style.overflow = 'hidden';
  return $('m-body');
}
function closeModal() {
  const fn = modalClose; modalClose = null;
  $('modal-root').innerHTML = '';
  document.body.style.overflow = '';
  if (fn) fn();
}
document.addEventListener('keydown', e => { if (e.key === 'Escape' && $('modal')) closeModal(); });

function qrSvg(text) {
  if (typeof window.qrcode !== 'function') return '';
  const q = window.qrcode(0, 'M');
  q.addData(text);
  q.make();
  return q.createSvgTag({ cellSize: 6, margin: 0, scalable: true });
}

// ------------------------------------------------------------ вход

async function openLogin(then) {
  let alive = true;
  const body = openModal(`<div class="split">
      <div class="qr" id="l-qr"><span class="spinner"></span></div>
      <div>
        <h3>войдите через Telegram</h3>
        <p class="mut" style="margin:0 0 16px;line-height:1.5">наведите камеру телефона на QR-код — откроется наш бот. нажмите в нем <b style="color:#fff">«да, это я»</b>, и сайт откроется сам.</p>
        <div class="btns"><a class="btn2 acc" id="l-tg" href="#"><svg width="16" height="16"><use href="#tgi"/></svg>Telegram на этом компьютере</a></div>
        <p class="mut2" style="font-size:13px;margin:14px 0 0;line-height:1.45">без паролей и номера телефона. вход действует 90 дней.<br><a href="#" id="l-web" target="_blank" rel="noopener">открыть ссылку в браузере</a></p>
        <p class="err hidden" id="l-err" style="text-align:left;margin-top:10px"></p>
      </div></div>`, { wide: true, onClose: () => { alive = false; } });
  async function start() {
    let d;
    try { d = await api('/api/site/login', { method: 'POST', body: {} }); }
    catch (e) { const er = $('l-err'); if (er) { er.textContent = e.message; er.classList.remove('hidden'); } return; }
    if (!alive) return;
    $('l-qr').innerHTML = qrSvg(d.link) + `<span class="logo-c"><img src="/s/assets/logo.png" width="42" height="42" alt="" style="border-radius:10px"></span>`;
    $('l-tg').href = d.tg;
    $('l-web').href = d.link;
    while (alive) {
      await sleep(1500);
      if (!alive) return;
      let r;
      try { r = await api(`/api/site/login/${d.nonce}`, { noAuthReset: true }); }
      catch (e) { if (e.status === 410) return start(); continue; }
      if (r.status === 'ok') {
        S.token = r.token; store.set('grace_site', r.token);
        alive = false;
        closeModal();
        await loadMe();
        toast(S.me && S.me.username ? `вы вошли как @${S.me.username}` : 'вы вошли');
        route();
        if (then) then();
        return;
      }
      if (r.status === 'denied') {
        const er = $('l-err'); if (er) { er.textContent = 'вход отклонен в боте. нажмите «войти» еще раз, если это были вы.'; er.classList.remove('hidden'); }
        return;
      }
    }
  }
  start();
  return body;
}

function logoutLocal() {
  S.token = null; S.me = null; S.pshop = null; S.customPrice = {};
  store.set('grace_site', null);
  if (S.to === 'self') S.to = 'other';
  renderAll();
  route();
}

async function loadMe() {
  if (!S.token) return;
  try {
    const [me, shop] = await Promise.all([api('/api/me'), api('/api/shop?open=1')]);
    S.me = me; S.pshop = shop; S.customPrice = {};
    if (!shop.packs.find(p => p.n === 5000)) loadCustomPrice(5000);   // в мини-аппе нет пакета 5000 — берем цену отдельно
    if (S.sel.custom && S.sel.n) loadCustomPrice(S.sel.n);
    if (me.username && !S.toName) { S.to = 'self'; }
  } catch (e) { if (e.status !== 401) toast(e.message); }
  renderAll();
  lookupRecipient();
}

// ------------------------------------------------------------ оформление и оплата

function orderBody() {
  const to = S.to === 'self' && S.me ? 'self' : recipientName();
  return S.sel.kind === 'premium' ? { kind: 'premium', months: S.sel.m, to } : { kind: 'stars', amount: S.sel.n, to };
}

const METHOD_ICON = {
  balance: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#4CE06A" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z"/><path d="M4 7l11-3v3"/></svg>',
  sbp: '<img src="/s/assets/sbp.svg" alt="" style="width:24px;height:24px;object-fit:contain">',
  card: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#FFA53A" stroke-width="2" stroke-linecap="round"><rect x="3" y="5.5" width="18" height="13" rx="2.5"/><path d="M3 10h18M7 15h3"/></svg>',
  crypto: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#FFA53A" stroke-width="2" stroke-linejoin="round"><path d="M4.5 5h15L12 20z"/><path d="M12 5v15"/></svg>',
};

async function startCheckout() {
  S.tErr = null;
  if (!$('modal')) S.promoApplied = null;
  const btn = $('pay');
  btn.disabled = true;
  let d;
  try { d = await api('/api/checkout', { method: 'POST', body: orderBody() }); }
  catch (e) { S.tErr = e.message; renderTicket(); return; }
  finally { btn.disabled = false; }
  renderTicket();
  const st = { method: (d.methods[0] || {}).id, mix: !!d.mix };
  const what = d.kind === 'premium' ? `Telegram Premium · ${d.months} мес` : `${int(d.amount)} ⭐`;
  const body = openModal(`<h3>оплата</h3>
    <p class="mut" style="margin:0">${esc(what)} для <b style="color:#fff">${esc(d.recipient)}</b></p>
    ${d.discount ? `<p style="margin:8px 0 0"><span class="disc-badge">скидка ${d.discount}%</span></p>` : ''}
    ${(S.promoApplied || d.promo) ? `<div class="promo-ok"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#4CE06A" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg><span>промокод <b>${esc((S.promoApplied || d.promo).code)}</b> применён</span><b class="eff">${esc(S.promoApplied ? S.promoApplied.effect : '−' + d.promo.pct + '%')}</b></div>` : `<div class="rowx" style="margin-top:16px"><label class="inp2 promo-in"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#FFA53A" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20.6 13.4l-7.2 7.2a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z"/><circle cx="7.5" cy="7.5" r="1.5"/></svg><input id="pc" type="text" placeholder="промокод" maxlength="40" autocomplete="off" spellcheck="false" aria-label="промокод"></label><button class="btn2 acc" type="button" id="pc-go">применить</button></div>`}
    <div class="mlist" id="ml"></div>
    <button class="pay" id="go" type="button"><span class="sh"></span><span class="t" id="go-t">оплатить</span><span class="p" id="go-p"></span></button>
    <p class="err hidden" id="go-err" style="margin-top:10px"></p>`);
  function draw() {
    const rows = [];
    if (d.mix) rows.push(`<button type="button" class="m${st.mix ? ' on' : ''}" id="mixb"><span class="ic">${METHOD_ICON.balance}</span><span class="tt">списать с баланса ${money(d.mix.part)} ₽<small>доплатить ${money(d.mix.rest)} ₽ выбранным способом</small></span><span class="tog${st.mix ? ' on' : ''}"></span></button>`);
    d.methods.forEach(m => {
      if (m.id === 'internal' && st.mix) return;
      rows.push(`<button type="button" class="m${st.method === m.id ? ' on' : ''}" data-m="${esc(m.id)}"><span class="ic">${METHOD_ICON[m.kind] || METHOD_ICON.card}</span>
        <span class="tt"><span class="row1">${esc(m.title.toLowerCase().replace('сбп', 'СБП').replace('карта рф', 'карта РФ'))}${m.last ? '<span class="badge">как в прошлый раз</span>' : ''}</span><small>${esc(m.id === 'sbp' ? 'QR-код — оплатите с телефона' : m.sub.toLowerCase())}</small></span><span class="rad"></span></button>`);
    });
    $('ml').innerHTML = rows.join('');
    $('ml').querySelectorAll('[data-m]').forEach(b => b.onclick = () => { st.method = b.dataset.m; draw(); });
    if ($('mixb')) $('mixb').onclick = () => { st.mix = !st.mix; if (st.mix && st.method === 'internal') st.method = (d.methods.find(m => m.id !== 'internal') || {}).id; draw(); };
    const toPay = st.method === 'internal' ? d.price : st.mix && d.mix ? d.mix.rest : d.price;
    $('go-p').textContent = money(toPay) + ' ₽';
    $('go-t').textContent = st.method === 'internal' ? 'оплатить с баланса' : st.method === 'sbp' ? 'показать QR для оплаты' : 'перейти к оплате';
  }
  draw();
  $('go').onclick = () => doPay(d, st);
  // промокод: активируем как ссылку promo_ в боте и заново считаем заказ — окно откроется с новой ценой
  const applyPc = async () => {
    const code = $('pc').value.replace(/\s/g, '');
    if (!code) { toast('введите промокод'); return; }
    $('pc-go').disabled = true;
    try { const r = await api('/api/promo', { method: 'POST', body: { code } }); toast(r.msg); S.promoApplied = { code: r.code, effect: r.effect }; await loadMe(); startCheckout(); }
    catch (e) { toast(e.message); $('pc-go').disabled = false; }
  };
  if ($('pc-go')) {
    $('pc-go').onclick = applyPc;
    $('pc').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); applyPc(); } };
  }
}

async function doPay(d, st) {
  const go = $('go');
  if (go) go.disabled = true;
  const external = st.method !== 'internal' && st.method !== 'sbp';
  const win = external ? window.open('', '_blank') : null;   // открываем окно сразу по клику — иначе браузер заблокирует всплывающее окно
  if (win) { try { win.document.title = 'grace — оплата'; win.document.body.style.cssText = 'background:#08070A;color:#9A949E;font-family:system-ui;display:flex;align-items:center;justify-content:center;height:100vh;margin:0'; win.document.body.textContent = 'открываем оплату…'; } catch (_) {} }
  let r;
  try {
    r = await api('/api/pay', { method: 'POST', body: { ...orderBody(), method: st.method, use_balance: !!(st.mix && d.mix), qr: st.method === 'sbp' } });
  } catch (e) {
    if (win) win.close();
    const er = $('go-err'); if (er) { er.textContent = e.message; er.classList.remove('hidden'); }
    if (go) go.disabled = false;
    return;
  }
  if (r.need_sub) {
    if (win) win.close();
    const body = openModal(`<div class="center"><h3>подпишитесь на наш канал</h3>
      <p class="mut" style="line-height:1.5">покупка доступна подписчикам @grace_stars — там акции, скидки и новости. подпишитесь и нажмите «я подписался».</p>
      <div class="btns" style="justify-content:center;margin-top:16px"><a class="btn2 acc" href="${esc(r.channel_url)}" target="_blank" rel="noopener"><svg width="16" height="16"><use href="#tgi"/></svg>открыть канал</a><button class="btn2" id="sub-ok" type="button">я подписался</button></div>
      <p class="err hidden" id="sub-err" style="margin-top:12px"></p></div>`);
    $('sub-ok').onclick = async () => {
      $('sub-ok').disabled = true;
      try {
        const rr = await api('/api/pay', { method: 'POST', body: { ...orderBody(), method: st.method, use_balance: !!(st.mix && d.mix), qr: st.method === 'sbp' } });
        if (rr.need_sub) { const e = $('sub-err'); e.textContent = 'подписка пока не видна — telegram обновляет ее несколько секунд, попробуйте еще раз'; e.classList.remove('hidden'); $('sub-ok').disabled = false; return; }
        afterPay(d, rr, null);
      } catch (e) { const er = $('sub-err'); er.textContent = e.message; er.classList.remove('hidden'); $('sub-ok').disabled = false; }
    };
    return;
  }
  afterPay(d, r, win);
}

function afterPay(d, r, win) {
  if (r.pay_url && win) { try { win.location.href = r.pay_url; } catch (_) {} }
  store.set('grace_order', JSON.stringify({ ref: r.order, ts: Date.now() }));
  openOrder(r.order, { qr: r.qr, payUrl: r.pay_url, what: d.kind === 'premium' ? `Telegram Premium · ${d.months} мес` : `${int(d.amount)} ⭐`, to: d.recipient, toPay: r.to_pay ?? d.price, internal: r.method === 'internal' });
}

// ------------------------------------------------------------ статус заказа

function openOrder(ref, o = {}) {
  let alive = true, lastSt = null;
  const isInv = ref.startsWith('o');
  const left = o.qr ? `<div class="qr">${qrSvg(o.qr)}<span class="logo-c"><img src="/s/assets/sbp.svg" width="40" height="40" alt=""></span></div>` : '';
  const body = openModal(`<div class="${o.qr ? 'split' : ''}" id="o-wrap">${left}
    <div>
      <h3 id="o-h">${o.qr ? 'отсканируйте камерой телефона' : o.internal ? 'отправляем' : 'ждём оплату'}</h3>
      <p class="mut" style="margin:0" id="o-sub">${o.what ? esc(o.what) + ' для <b style="color:#fff">' + esc(o.to) + '</b>' : ''}${o.qr && o.toPay ? ` · откроется банк, сумма <b style="color:#fff">${money(o.toPay)} ₽</b> уже вписана` : ''}</p>
      <div class="bar3"><span class="on"></span><span id="b2"></span><span id="b3"></span></div>
      <div class="steps" id="o-steps"></div>
      <div class="btns" id="o-btns" style="margin-top:18px"></div>
      <p class="err hidden" id="o-err" style="text-align:left;margin-top:12px"></p>
    </div></div>`, { wide: !!o.qr, onClose: () => { alive = false; } });
  function steps(st) {
    const order = ['created', 'waiting', 'delivering', 'done'];
    const idx = { waiting: 1, delivering: 2, done: 3, failed: 2, expired: 1 }[st] ?? 1;
    const names = ['счёт создан', o.internal ? 'списали с баланса' : 'ждём оплату — страницу можно не обновлять', 'отправляем (обычно несколько секунд)', 'доставлено'];
    $('o-steps').innerHTML = names.map((n, i) => {
      let c = i < idx ? 'done' : i === idx ? 'now' : '';
      if (i === idx && (st === 'failed' || st === 'expired')) c = 'fail';
      if (st === 'done') c = 'done';
      return `<div class="st ${c}"><i>${c === 'done' ? '✓' : c === 'fail' ? '!' : ''}</i>${n}</div>`;
    }).join('');
    $('b2').classList.toggle('on', idx >= 2 || st === 'done');
    $('b3').classList.toggle('on', st === 'done');
    void order;
  }
  function buttons(st) {
    const b = [];
    if (st === 'waiting' && isInv) {
      if (o.qr) b.push(`<a class="btn2" href="${esc(o.qr)}" target="_blank" rel="noopener">открыть на этом устройстве</a>`);
      if (o.payUrl) b.push(`<a class="btn2 acc" href="${esc(o.payUrl)}" target="_blank" rel="noopener">открыть страницу оплаты</a>`);
      b.push(`<button class="btn2" type="button" id="o-tg"><svg width="16" height="16"><use href="#tgi"/></svg>прислать счёт в Telegram</button>`);
      b.push(`<button class="btn2" type="button" id="o-chk">я оплатил — проверить</button>`);
    }
    if (st === 'expired' || st === 'failed') b.push(`<a class="btn2 acc" href="https://t.me/${esc(S.guest.bot)}" target="_blank" rel="noopener">поддержка в боте</a>`);
    $('o-btns').innerHTML = b.join('');
    if ($('o-tg')) $('o-tg').onclick = async () => {
      $('o-tg').disabled = true;
      try { await api(`/api/site/order/${ref}/tg`, { method: 'POST', body: {} }); toast('счёт отправлен в чат с ботом — откройте Telegram на телефоне'); }
      catch (e) { toast(e.message); $('o-tg').disabled = false; }
    };
    if ($('o-chk')) $('o-chk').onclick = async () => {
      $('o-chk').disabled = true;
      try { const r = await api(`/api/order/${ref}/check`, { method: 'POST', body: {} }); toast(r.paid ? 'оплата найдена — отправляем' : 'банк пока не подтвердил оплату — подождите минуту'); }
      catch (e) { toast(e.message); }
      setTimeout(() => { if ($('o-chk')) $('o-chk').disabled = false; }, 4000);
    };
  }
  steps(o.internal ? 'delivering' : 'waiting');
  buttons(o.internal ? 'delivering' : 'waiting');
  (async () => {
    while (alive) {
      let s;
      try { s = await api(`/api/order/${ref}`); }
      catch (e) { if (e.status === 404) { alive = false; store.set('grace_order', null); closeModal(); return; } await sleep(3000); continue; }
      if (!alive) return;
      if (s.status !== lastSt) {
        lastSt = s.status;
        steps(s.status);
        buttons(s.status);
        if (s.status === 'delivering') {
          $('o-h').textContent = 'оплата получена — отправляем';
          const q = document.querySelector('#o-wrap .qr'); if (q) q.style.opacity = '.25';
        }
        if (s.status === 'expired') { $('o-h').textContent = 'счёт истёк'; $('o-sub').textContent = 'оплата не пришла за час. создайте новый заказ — цена могла измениться'; store.set('grace_order', null); }
        if (s.status === 'failed') {
          $('o-h').textContent = 'не получилось отправить';
          const er = $('o-err'); er.textContent = s.error || 'заказ не потерян: мы выдадим его автоматически или вернём деньги на баланс. если долго нет — напишите в поддержку'; er.classList.remove('hidden');
          store.set('grace_order', null);
        }
        if (s.status === 'done') { store.set('grace_order', null); alive = false; showDone(s); return; }
      }
      if (s.paused && s.status === 'waiting') { const er = $('o-err'); er.textContent = 'продажи на паузе: если вы уже оплатили — звёзды выдадутся автоматически, как только fragment заработает'; er.classList.remove('hidden'); }
      await sleep(s.status === 'delivering' ? 1200 : 2000);
    }
  })();
  return body;
}

function showDone(s) {
  const what = s.kind === 'premium' ? `Telegram Premium · ${s.amount} мес` : `${int(s.amount)} ⭐`;
  const colors = ['#FF8C27', '#FCB825', '#FFC46B', '#fff', '#32D74B'];
  const conf = Array.from({ length: 40 }, (_, i) => `<span style="left:${(i * 37) % 100}%;background:${colors[i % 5]};animation-delay:${(i % 10) * 0.08}s"></span>`).join('');
  openModal(`<div class="conf">${conf}</div><div class="center" style="position:relative">
    <svg class="done-star" viewBox="0 0 24 24" fill="url(#gsg)"><use href="#st"/></svg>
    <h3 style="font-size:30px;margin-top:10px">готово!</h3>
    <p class="mut" style="margin:6px 0 0;font-size:16px">${esc(what)} у <b style="color:#fff">${esc(s.recipient)}</b>${s.sec ? ` · выдано за ${secTxt(s.sec)}` : ''}</p>
    ${s.saved && s.saved.saved >= 1 ? `<p style="margin:12px 0 0;padding:10px 14px;border-radius:14px;background:rgba(50,215,75,.1);border:.5px solid rgba(50,215,75,.4)"><b style="color:#4CE06A">вы сэкономили ${money(Math.round(s.saved.saved))} ₽</b><br><span class="mut2" style="font-size:12px">у конкурентов эти звёзды стоили бы ≈ ${money(Math.round(s.saved.market))} ₽</span></p>` : ''}
    ${s.tx ? `<p style="margin:10px 0 0;font-size:13px"><a href="https://tonviewer.com/transaction/${esc(s.tx)}" target="_blank" rel="noopener">транзакция в tonviewer ↗</a></p>` : ''}
    <div id="rv" style="margin-top:22px"></div>
    <div class="btns" style="justify-content:center;margin-top:18px"><button class="btn2" type="button" id="d-more">купить ещё</button></div></div>`);
  $('d-more').onclick = closeModal;
  if (S.me) loadMe();
  reviewBlock();
}

async function reviewBlock() {
  let tx;
  try { tx = (await api('/api/review/offer')).tx; } catch (_) { return; }
  if (!tx || !$('rv')) return;
  $('rv').innerHTML = `<div style="border-top:.5px solid rgba(255,255,255,.08);padding-top:18px"><b>как вам покупка?</b><div class="rate" id="rate" style="margin-top:8px">${[1, 2, 3, 4, 5].map(n => `<button type="button" data-r="${n}" aria-label="${n}">★</button>`).join('')}</div></div>`;
  $('rate').querySelectorAll('button').forEach(b => {
    b.onmouseenter = () => $('rate').querySelectorAll('button').forEach(x => x.classList.toggle('on', +x.dataset.r <= +b.dataset.r));
    b.onclick = async () => {
      const n = +b.dataset.r;
      try { await api('/api/review', { method: 'POST', body: { tx, rating: n } }); } catch (e) { toast(e.message); return; }
      $('rv').innerHTML = `<div style="border-top:.5px solid rgba(255,255,255,.08);padding-top:18px;text-align:left">
        <b>${n >= 4 ? 'спасибо! добавите пару слов?' : 'что пошло не так?'}</b>
        <textarea id="rv-t" maxlength="500" placeholder="${n >= 4 ? 'необязательно' : 'расскажите — мы разберёмся'}" style="margin-top:10px"></textarea>
        <div class="btns" style="margin-top:10px"><button class="btn2 acc" type="button" id="rv-s">отправить</button>${n <= 3 ? `<a class="btn2" href="https://t.me/${esc(S.guest.bot)}" target="_blank" rel="noopener">поддержка</a>` : ''}</div></div>`;
      $('rv-s').onclick = async () => {
        const t = $('rv-t').value.trim();
        if (!t) { $('rv').innerHTML = '<p class="mut">спасибо за оценку!</p>'; return; }
        try { await api('/api/review/text', { method: 'POST', body: { tx, text: t } }); $('rv').innerHTML = '<p class="mut">спасибо, передали команде!</p>'; }
        catch (e) { toast(e.message); }
      };
    };
  });
}

// ------------------------------------------------------------ события

function bind() {
  $('pack-grid').addEventListener('click', e => {
    const b = e.target.closest('.pk[data-n]');
    if (b) { select({ kind: 'stars', n: +b.dataset.n }); return; }
    if (e.target.closest('#custom-tile') && e.target.id !== 'custom') $('custom').focus();
  });
  $('pack-grid').addEventListener('focusin', e => {
    if (e.target.id === 'custom') {
      const n = parseInt(S.custom, 10);
      if (n) select({ kind: 'stars', n, custom: true });
    }
  });
  let cTimer = 0;
  $('pack-grid').addEventListener('input', e => {
    if (e.target.id !== 'custom') return;
    const v = e.target.value.replace(/\D/g, '').slice(0, 5);
    if (v !== e.target.value) e.target.value = v;
    S.custom = v;
    const n = parseInt(v, 10);
    const g = S.guest;
    clearTimeout(cTimer);
    if (n >= g.min && n <= g.max) {
      S.sel = { kind: 'stars', n, custom: true };
      renderPacks(false); renderPrems(); renderTicket();
      cTimer = setTimeout(() => { loadCustomPrice(n); if (S.star) S.star.bump(0.8); }, 350);
    } else {
      S.sel = { kind: 'stars', n: n || 0, custom: true };
      renderPacks(false); renderPrems(); renderTicket();
      $('custom-note').textContent = v ? `от ${int(g.min)} до ${int(g.max)}` : `от ${int(g.min)} до ${int(g.max)}`;
    }
  });
  $('prem-grid').addEventListener('click', e => {
    const b = e.target.closest('.pm');
    if (b) select({ kind: 'premium', m: +b.dataset.m });
  });
  $('to').addEventListener('input', e => {
    const v = cleanName(e.target.value);
    if (v !== e.target.value.replace(/^@/, '')) e.target.value = v;
    S.toName = v; S.tErr = null;
    lookupRecipient();
  });
  $('to-self').onclick = () => { S.to = 'self'; S.tErr = null; lookupRecipient(); };
  $('to-other').onclick = () => { S.to = 'other'; S.tErr = null; renderTicket(); setTimeout(() => $('to').focus(), 0); lookupRecipient(); };
  $('pay').onclick = () => { if (!S.token) openLogin(startCheckout); else startCheckout(); };
  $('login-btn').onclick = () => openLogin(null);
  $('login-btn2').onclick = () => openLogin(null);
  $('me-btn').onclick = e => { e.stopPropagation(); $('me-menu').classList.toggle('hidden'); };
  document.addEventListener('click', e => { if (!e.target.closest('#me')) $('me-menu').classList.add('hidden'); });
  $('logout').onclick = async () => { try { await api('/api/site/logout', { method: 'POST', body: {} }); } catch (_) {} logoutLocal(); toast('вы вышли'); };
  const top = $('top');
  window.addEventListener('scroll', () => top.classList.toggle('scrolled', window.scrollY > 8), { passive: true });
}

async function init() {
  bind();
  $('lines').addEventListener('click', e => { if (e.target.closest('[data-pb-back]')) { e.preventDefault(); priceBack(); } });
  try {
    S.guest = await api('/api/site/shop');
  } catch (e) {
    $('lead').textContent = 'не удалось загрузить цены — обновите страницу через минуту';
    return;
  }
  const g = S.guest;
  S.sel = { kind: 'stars', n: g.packs.find(p => p.n === g.hit) ? g.hit : 500 };
  const bot = `https://t.me/${g.bot}`;
  for (const id of ['tg-open', 'me-bot', 'f-bot', 'f-support']) $(id).href = bot;
  $('f-bot').textContent = '@' + g.bot;
  $('f-offer').href = g.offer; $('f-policy').href = g.policy;
  renderAll(); renderReviews();
  if (S.token) await loadMe();
  window.addEventListener('hashchange', route);
  window.addEventListener('popstate', route);
  // ссылки на разделы сайта — без перезагрузки страницы
  document.addEventListener('click', e => {
    const a = e.target.closest && e.target.closest('a[href^="/"]');   // только явные пути сайта («#», tg://, внешние — не трогаем)
    if (!a || a.target === '_blank' || a.getAttribute('href').startsWith('//') || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    const raw = a.getAttribute('href').split(/[?#]/)[0];
    const v = BY_PATH[raw.replace(/\/+$/, '') || '/'];
    if (!v) return;
    e.preventDefault();
    go(v);
  });
  route();
  // вернулись со страницы оплаты или обновили страницу посреди заказа — показываем статус
  try {
    const last = JSON.parse(store.get('grace_order') || 'null');
    if (S.token && last && Date.now() - last.ts < 3600 * 1000) openOrder(last.ref, {});
  } catch (_) {}
  // звезда — после всего остального, чтобы тяжелая библиотека не задерживала цены
  try {
    const m = await import('/s/js/star3d.js?v=4');
    S.star = m.mountStar($('star3d'));
    $('star-fallback').classList.add('hidden');
  } catch (e) {
    $('star3d').remove();
  }
}


// ------------------------------------------------------------ разделы: рулетка, grace plus, профиль, рефералы

const VIEWS = ['buy', 'roulette', 'plus', 'profile', 'refs', 'api'];
let viewTimer = 0;
const left = sec => { sec = Math.max(0, Math.round(sec)); const h = Math.floor(sec / 3600), m = Math.ceil((sec % 3600) / 60); return h ? `${h} ч ${m === 60 ? 59 : m} мин` : `${Math.max(1, m)} мин`; };
const dm = ts => { const d = new Date((ts + 3 * 3600) * 1000); return String(d.getUTCDate()).padStart(2, '0') + '.' + String(d.getUTCMonth() + 1).padStart(2, '0'); };

// адреса разделов (25.10.2026): обычные пути вместо /#/раздел. старые ссылки (#/раздел, ?page=) переводятся на новые
const PATHS = { buy: '/', roulette: '/roulette', plus: '/plus', profile: '/profile', refs: '/refs', api: '/panel-api' };
const BY_PATH = Object.fromEntries(Object.entries(PATHS).map(([k, v]) => [v, k]));
const PAGE_ALIAS = { referrals: 'refs', partner: 'refs' };
function viewFromUrl() {
  const m = (location.hash || '').match(/^#\/(\w*)/);
  if (m) return VIEWS.includes(m[1]) ? m[1] : 'buy';
  const pg = location.search.match(/[?&]page=(\w+)/);   // ссылки вида ?page=roulette (как у мини-аппа)
  if (pg) { const k = PAGE_ALIAS[pg[1]] || pg[1]; return VIEWS.includes(k) ? k : 'buy'; }
  return BY_PATH[location.pathname.replace(/\/+$/, '') || '/'] || 'buy';
}
function go(v) {
  if (location.pathname !== PATHS[v] || location.hash || location.search) history.pushState(null, '', PATHS[v]);
  route();
}
function route() {
  clearInterval(viewTimer);
  const v = viewFromUrl();
  if (location.pathname !== PATHS[v] || location.hash || location.search) history.replaceState(null, '', PATHS[v]);
  VIEWS.forEach(x => $('v-' + x).classList.toggle('hidden', x !== v));
  document.querySelectorAll('.nav a').forEach(a => a.classList.toggle('on', a.dataset.v === v));
  $('me').classList.toggle('on', v === 'profile');
  $('me-menu').classList.add('hidden');
  const titles = { buy: 'звёзды telegram за 5 секунд', roulette: 'рулетка', plus: 'grace plus', profile: 'профиль', refs: 'рефералы', api: 'кабинет API' };
  document.title = 'grace stars — ' + titles[v];
  if (S.curView !== v) window.scrollTo(0, 0);
  S.curView = v;
  if (v === 'buy') return;
  if (!S.token) return gate(v);
  ({ roulette: viewRoulette, plus: viewPlus, profile: viewProfile, refs: viewRefs, api: viewApi })[v]();
}

function gate(v) {
  const what = { roulette: ['рулетка', 'крутите бесплатно каждый день: скидки, звёзды, подарки и VPN.'], plus: ['grace plus', 'подписка с кэшбэком, двумя спинами в день и ценой без надбавок.'],
    profile: ['профиль', 'история покупок, баланс, достижения и настройки.'], refs: ['рефералы', 'приглашайте друзей и получайте процент с их покупок на баланс.'],
    api: ['кабинет API', 'выдачи звёзд для вашего бота, депозит, ключи и уведомления.'] }[v];
  $('v-' + v).innerHTML = `<div class="pagew"><div class="gate"><svg width="64" height="64" fill="url(#gsg)" style="filter:drop-shadow(0 10px 26px rgba(255,140,39,.6))"><use href="#${v === 'plus' ? 'gem' : 'st'}"/></svg>
    <h1 style="margin:0;font-size:36px">${what[0]}</h1><p>${what[1]}<br>войдите через Telegram — это одна кнопка в боте.</p>
    <button class="pay center" type="button" id="g-in" style="max-width:320px"><span class="sh"></span><span class="t">войти через Telegram</span></button></div></div>`;
  $('g-in').onclick = () => openLogin(null);
}

function loading(v) {
  if (!$('v-' + v).firstElementChild || $('v-' + v).dataset.u !== S.token) $('v-' + v).innerHTML = `<div class="pagew"><div class="gate"><span class="spinner"></span></div></div>`;
  $('v-' + v).dataset.u = S.token;
}

function errView(v, e) { $('v-' + v).innerHTML = `<div class="pagew"><div class="gate"><p>${esc(e.message)}</p><button class="btn2" type="button" id="e-re">повторить</button></div></div>`; $('e-re').onclick = route; }

// ---- рулетка
let _sfx = null;
const sfx = () => (_sfx = _sfx || import('/s/js/sfx.js?v=1').then(m => m.default).catch(() => null));
const soundOn = () => store.get('grace_sound') !== '0';   // по умолчанию звук включён
const ICO = {
  pct: '<path d="M19 5L5 19"/><circle cx="6.5" cy="6.5" r="2.5"/><circle cx="17.5" cy="17.5" r="2.5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  star: '<path d="M12 2.5l2.9 6.1 6.6.8-4.9 4.6 1.3 6.6L12 17.3l-5.9 3.3 1.3-6.6-4.9-4.6 6.6-.8z" fill="currentColor" stroke="none"/>',
  spin: '<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v5h-5"/>',
  friend: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c1-3.2 3.5-5 6.5-5s5.5 1.8 6.5 5"/><path d="M19 8v6M16 11h6"/>',
  shield: '<path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
  gift: '<path d="M20 12v8H4v-8M2 7h20v5H2zM12 22V7M12 7H7.5a2.5 2.5 0 0 1 0-5C11 2 12 7 12 7zM12 7h4.5a2.5 2.5 0 0 0 0-5C13 2 12 7 12 7z"/>',
  heart: '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/>',
  x: '<path d="M8 8l8 8M16 8l-8 8"/>',
};
const ico = k => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICO[k]}</svg>`;
function prize(o) {
  const v = o.val, lab = String(o.label || '');
  const num = re => { const m = lab.match(re); return m ? m[1] : ''; };
  switch (o.type) {
    case 'discount': return { ic: 'pct', t: `−${v}%`, s: 'скидка на покупку', c: 'disc' };
    case 'discount_fast': return { ic: 'clock', t: `−${v}%`, s: `на ${num(/·(\d+)ч/) || 2} ч — успейте`, c: 'disc' };
    case 'discount_min': return { ic: 'pct', t: `−${v}%`, s: `на заказ от ${num(/·(\d+)/) || 300} ★`, c: 'disc' };
    case 'bonus_stars': return { ic: 'star', t: `+${v} ★`, s: 'к следующей покупке', c: 'star' };
    case 'stars': return { ic: 'star', t: `${v} ★`, s: 'сразу на аккаунт', c: 'star' };
    case 'spin': return { ic: 'spin', t: 'ещё спин', s: 'крутите снова', c: 'star' };
    case 'friend': return { ic: 'friend', t: `−${v}% другу`, s: 'промокод для друга', c: 'disc' };
    case 'vpn_std': return { ic: 'shield', t: 'VPN', s: 'richvpn на месяц', c: 'vpn' };
    case 'vpn_bypass': return { ic: 'shield', t: 'VPN LTE', s: 'обход глушилок, месяц', c: 'vpn' };
    case 'gift_bear': return { ic: 'gift', t: 'мишка', s: 'подарок в telegram', c: 'gift' };
    case 'gift_heart': return { ic: 'heart', t: 'сердце', s: 'подарок в telegram', c: 'gift' };
    case 'trust': return { ic: 'gift', t: `−${v}% trust`, s: 'промокод в trust market', c: 'vpn' };
    default: return { ic: 'x', t: 'пусто', s: 'повезёт в другой раз', c: 'none' };
  }
}
function reelCells(odds, n) {
  const pool = odds.filter(o => o.chance > 0);
  const tot = pool.reduce((a, o) => a + o.chance, 0);
  // на ленте редкие призы чаще, чем по шансам: так барабан выглядит интереснее (сам розыгрыш — на сервере)
  const w = o => o.type === 'none' ? o.chance * 0.5 : Math.max(o.chance, tot * 0.03);
  const wt = pool.reduce((a, o) => a + w(o), 0);
  return Array.from({ length: n }, () => { let r = Math.random() * wt; for (const o of pool) { r -= w(o); if (r <= 0) return o; } return pool[0]; });
}
function cellHtml(o) {
  const p = prize(o), rare = o.chance > 0 && o.chance <= 1;
  return `<div class="cell c-${p.c}${rare ? ' rare' : ''}">${rare ? '<span class="tag">редкий</span>' : ''}<span class="ci">${ico(p.ic)}</span><b>${esc(p.t)}</b><small>${esc(p.s)}</small></div>`;
}
async function viewRoulette() {
  loading('roulette');
  let d;
  try { d = await api('/api/roulette'); } catch (e) { return errView('roulette', e); }
  const odds = d.odds.concat(d.empty > 0 ? [{ type: 'none', val: 0, label: 'пусто', chance: d.empty }] : []);
  const maxCh = Math.max(...odds.map(o => o.chance));
  const list = odds.filter(o => o.chance > 0).sort((a, b) => a.chance - b.chance);
  $('v-roulette').innerHTML = `<div class="pagew">
    <div class="ph"><div><h1>ежедневная <span class="grad-t">рулетка</span></h1><p>крутите бесплатно ${d.plus ? `<b style="color:var(--acc2)">два раза в сутки</b> с grace plus` : 'раз в сутки'}: скидки, звёзды, подарки telegram и VPN.</p></div></div>
    <div class="g2">
      <div style="display:flex;flex-direction:column;gap:18px">
        <div class="reel-card"><div>
          <div class="reel-wrap"><div class="pointer"></div><div class="reel" id="reel">${reelCells(odds, 24).map(cellHtml).join('')}</div></div>
          <div class="r-status"><span id="r-state" style="display:flex;align-items:center;gap:10px"></span><button class="snd" type="button" id="snd" aria-label="звук"></button></div>
          <button class="pay center" type="button" id="spin"><span class="sh"></span><span class="t" id="spin-t">крутить</span></button>
        </div></div>
        <div id="r-res"></div>
        <p class="mut2" style="font-size:13px;margin:0;line-height:1.5">скидка действует ${d.ttl_days} дн. и применяется к следующей покупке. пока действует скидка из рулетки — крутить нельзя${d.plus ? ' (с grace plus — можно)' : ''}. для призов нужен @username и подписка на @grace_stars.</p>
      </div>
      <div class="card"><h2>призы и шансы</h2><div class="prizes">${list.map(o => { const p = prize(o); return `<div class="pz c-${p.c}"><span class="ci">${ico(p.ic)}</span><div class="t"><b>${esc(p.t)}</b><small>${esc(p.s)}</small><div class="bar"><i style="width:${Math.max(3, o.chance / maxCh * 100)}%"></i></div></div><span class="ch">${String(o.chance).replace('.', ',')}%</span></div>`; }).join('')}</div></div>
    </div></div>`;
  const reel = $('reel');
  reel.style.transform = `translateX(${reel.parentElement.clientWidth / 2 - (reel.children[8].offsetLeft + reel.children[8].offsetWidth / 2)}px)`;
  let state = d;
  function drawState() {
    const btn = $('spin');
    let msg = '', can = true, label = 'крутить';
    if (!state.has_username) { msg = 'для призов нужен @username — задайте его в настройках Telegram'; can = false; }
    else if (!state.sub) { msg = 'рулетка — для подписчиков канала @grace_stars'; label = 'подписаться на канал'; }
    else if (state.lock) { msg = state.lock; can = false; }
    else if (state.free) { msg = state.plus && state.plus_left != null ? `бесплатных спинов сегодня: ${state.plus_left}` : 'бесплатный спин доступен'; }
    else if (state.bonus > 0) { msg = `бонусных спинов: ${state.bonus}`; label = 'крутить бонусный'; }
    else { msg = `следующий бесплатный спин через ${left(state.free_in)}`; can = false; label = 'спин через ' + left(state.free_in); }
    if (state.bonus > 0 && state.free) msg += ` · бонусных: ${state.bonus}`;
    $('r-state').innerHTML = `<span class="dot${can ? '' : ' bad'}"></span>${esc(msg)}`;
    drawSnd();
    btn.disabled = !can; $('spin-t').textContent = label;
  }
  function drawSnd() {
    const on = soundOn();
    $('snd').innerHTML = on ? '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5L6 9H3v6h3l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/></svg>'
      : '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5L6 9H3v6h3l5 4z"/><path d="M16 9l5 6M21 9l-5 6"/></svg>';
    $('snd').classList.toggle('off', !on);
    $('snd').title = on ? 'звук включён' : 'звук выключен';
  }
  $('snd').onclick = () => { store.set('grace_sound', soundOn() ? '0' : '1'); drawSnd(); if (soundOn()) sfx().then(x => { if (x) { x.init(); x.tick(0.5, 2); } }); };
  drawState();
  viewTimer = setInterval(() => { if (!state.free && state.free_in > 0) { state.free_in -= 30; if (state.free_in <= 0) route(); else drawState(); } }, 30000);
  $('spin').onclick = async () => {
    if (!state.sub) { window.open(state.channel_url, '_blank', 'noopener'); state.sub = true; drawState(); toast('подпишитесь и нажмите «крутить»'); return; }
    $('spin').disabled = true; $('r-res').innerHTML = '';
    const S0 = soundOn() ? await sfx() : null;   // звук включаем по нажатию (иначе браузер не даст играть)
    if (S0) S0.init();
    let r;
    try { r = await api('/api/roulette/spin', { method: 'POST', body: {} }); }
    catch (e) { toast(e.message); drawState(); return; }
    if (r.need_sub) { state.sub = false; drawState(); toast('сначала подпишитесь на канал'); return; }
    const win = odds.find(o => o.type === r.type && o.val === r.val) || { type: r.type, val: r.val, label: r.label, chance: 0 };
    const fresh = reelCells(odds, 60); fresh[52] = win;
    reel.style.transition = 'none';
    reel.innerHTML = fresh.map(cellHtml).join('');
    // считаем по настоящему положению ячеек в разметке, а не по ширине «на глаз» — иначе барабан останавливался на соседней ячейке
    const at = i => reel.parentElement.clientWidth / 2 - (reel.children[i].offsetLeft + reel.children[i].offsetWidth / 2);
    reel.style.transform = `translateX(${at(2)}px)`;
    void reel.offsetWidth;
    const jitter = (Math.random() - 0.5) * reel.children[52].offsetWidth * 0.6;   // не по центру, но всегда внутри выигравшей ячейки
    reel.style.transition = 'transform 5.2s cubic-bezier(.12,.75,.15,1)';
    reel.style.transform = `translateX(${at(52) + jitter}px)`;
    if (S0) S0.whoosh();
    // щелчок на каждой ячейке, проходящей под стрелкой (тише и реже на скорости — как в мини-аппе)
    let lastIdx = null, lastT = performance.now(), going = true;
    const step = reel.children[1].offsetLeft - reel.children[0].offsetLeft, half = reel.children[0].offsetWidth / 2;
    const follow = now => {
      if (!going) return;
      const x = new DOMMatrixReadOnly(getComputedStyle(reel).transform).m41;
      const idx = Math.floor((reel.parentElement.clientWidth / 2 - x - reel.children[0].offsetLeft + (step - half * 2) / 2) / step);
      if (lastIdx !== null && idx !== lastIdx && S0) { const dt = now - lastT; lastT = now; S0.tick(Math.min(1, 60 / Math.max(dt, 16)), idx); }
      lastIdx = idx;
      requestAnimationFrame(follow);
    };
    requestAnimationFrame(follow);
    await sleep(5400);
    going = false;
    if (S0) { const big = ['stars', 'vpn_bypass', 'gift_bear', 'gift_heart'].includes(r.type) || (r.type === 'discount' && r.val >= 10); prize(win).c === 'none' ? S0.lose() : S0.win(big); }
    reel.children[52].classList.add('win');
    const p = prize(win);
    const lcc = t => String(t || '').replace(/[А-ЯЁ]/g, c => c.toLowerCase());   // промокоды латиницей капсом не трогаем
    $('r-res').innerHTML = `<div class="result c-${p.c}"><span class="ci">${ico(p.ic)}</span><div style="flex:1"><h3>${esc(lcc(r.title))}</h3><p>${esc(lcc(r.text))}</p></div>${r.link ? `<a class="btn2 acc" href="${esc(r.link)}" target="_blank" rel="noopener">${esc((r.link_text || 'открыть').toLowerCase())}</a>` : r.type !== 'none' && r.type !== 'spin' ? '<a class="btn2 acc" href="/">к покупке</a>' : ''}</div>`;
    state = { ...state, free: r.free, free_in: r.free_in, bonus: r.bonus, lock: r.lock, plus_left: state.plus_left != null ? Math.max(0, state.plus_left - (state.free ? 1 : 0)) : null };
    drawState();
    if (S.me) loadMe();
  };
}

// ---- grace plus
const pct = x => String(x).replace('.', ',') + '%';
async function viewPlus() {
  loading('plus');
  let d;
  try { d = await api('/api/plus'); } catch (e) { return errView('plus', e); }
  const daysLeft = d.active ? Math.max(0, Math.ceil((d.until - Date.now() / 1000) / 86400)) : 0;
  const rows = [
    ['рулетка', '1 спин раз в сутки', `${d.spins_per_day} спина, каждый через 24 ч`],
    ['скидка блокирует рулетку', 'да', 'нет'],
    ['надбавка по часам (днём и вечером)', `до +${d.evening_max}%`, 'нет'],
    ['надбавка за спрос', 'бывает', 'нет'],
    [`надбавка за заказ до ${d.small_max} ★`, `+${pct(d.small_adj)}`, 'нет'],
    ['кэшбэк на баланс', '—', `${d.cashback_pct}%`],
    ['ловец звёзд', `${d.catch_base} попытки за 24 ч`, `${d.catch_plus} попыток`],
    ['рефералы', `${pct(d.ref_first_base)} / ${pct(d.ref_next_base)}`, `${pct(d.ref_first)} / ${pct(d.ref_next)}`],
    ['акции и золотой час', 'позже', 'первым'],
    ['оповещение о цене', 'не чаще раза в 6 ч', 'сразу'],
    ['поддержка', 'в порядке очереди', 'приоритет'],
  ];
  const cta = d.active
    ? `<div class="card" style="display:flex;flex-direction:column;gap:14px">
        <div class="rowx" style="justify-content:space-between;flex-wrap:wrap"><span class="pill ok" style="height:28px;font-size:13px">подписка активна</span><span class="mut">до ${dm(d.until)} · осталось ${daysLeft} ${plural(daysLeft, 'день', 'дня', 'дней')}</span></div>
        <div class="prog" style="height:8px"><i style="width:${Math.min(100, daysLeft / d.days * 100)}%"></i></div>
        <div class="rowx" style="justify-content:space-between;flex-wrap:wrap;gap:10px"><span class="mut" style="font-size:14px">${d.auto ? `автопродление ${d.card ? esc(d.card) + ' · ' : ''}${money(d.renew_price)} ₽` : 'автопродление выключено'}</span>
        ${d.has_pm ? `<button class="btn2${d.auto ? '' : ' acc'}" type="button" id="p-auto">${d.auto ? 'отключить автопродление' : 'включить автопродление'}</button>` : ''}</div>
        ${d.cashback_total ? `<div class="mut" style="font-size:14px">кэшбэк уже получен: <b class="grad-t" style="font-size:18px">${money(d.cashback_total)} ₽</b></div>` : ''}
      </div>`
    : `<div style="display:flex;flex-direction:column;gap:12px;max-width:520px">
        <button class="pay" type="button" id="p-buy"><span class="sh"></span><span class="t">подключить grace plus</span><span class="p">${money(d.price)} ₽</span></button>
        <label class="chk"><input type="checkbox" id="p-autochk" checked>продлевать автоматически каждые ${d.days} дней</label>
        <p class="mut2" style="font-size:12px;margin:0;line-height:1.5">оплата картой, СБП или SberPay на странице ЮKassa. отключить автопродление можно здесь в любой момент${d.offer_url ? ` · <a href="${esc(d.offer_url)}" target="_blank" rel="noopener">оферта, раздел 12</a>` : ''}</p>
        <p class="mut" id="p-wait" style="display:none;margin:0"><span class="spinner" style="display:inline-block;vertical-align:middle;width:16px;height:16px;margin-right:8px"></span>ждём оплату — подписка включится сама</p>
      </div>`;
  $('v-plus').innerHTML = `<div class="pagew">
    <div class="g2 plus-hero">
      <div style="display:flex;flex-direction:column;gap:22px;justify-content:center">
        <span class="kicker"><svg width="14" height="14" fill="url(#gsg)"><use href="#gem"/></svg>подписка grace</span>
        <h1 class="h1" style="font-size:64px">grace <span class="grad-t">plus</span></h1>
        <p class="lead" style="margin:0;max-width:560px">звёзды без надбавок, кэшбэк с каждой покупки, два спина рулетки, больше попыток в мини-игре и все акции — раньше остальных.</p>
        ${cta}
      </div>
      <div class="ticket"><div class="ticket-in">
        <div class="gem-box"><div class="halo pl"></div><svg class="spk tw" width="16" height="16" style="position:absolute;left:16%;top:18%;fill:#FCB825;animation-delay:0s"><use href="#spark"/></svg><svg class="spk tw" width="11" height="11" style="position:absolute;left:82%;top:14%;fill:#FFD27A;animation-delay:-1s"><use href="#spark"/></svg><svg class="spk tw" width="15" height="15" style="position:absolute;left:86%;top:70%;fill:#FF9F30;animation-delay:-1.8s"><use href="#spark"/></svg><svg class="spk tw" width="10" height="10" style="position:absolute;left:10%;top:74%;fill:#FFC46B;animation-delay:-0.6s"><use href="#spark"/></svg><svg class="spk tw" width="8" height="8" style="position:absolute;left:56%;top:6%;fill:#fff;animation-delay:-2.2s"><use href="#spark"/></svg><div class="gem-ring"></div><svg class="star-fallback" id="gem-fb" viewBox="0 0 24 24" fill="url(#gsg)"><use href="#gem"/></svg><div id="gem3d"></div></div>
        <div class="t-cut"></div>
        <div style="padding:22px;text-align:center"><div style="font-size:52px;font-weight:700;letter-spacing:-.03em;line-height:1" class="grad-t">${money(d.price)} ₽</div>
          <div class="mut" style="margin-top:6px">за ${d.days} дней · ≈ ${money(Math.round(d.price / d.days * 10) / 10)} ₽ в день</div></div>
      </div></div>
    </div>
    <div><h2 class="sec" style="margin-bottom:14px">что входит</h2>
      <div class="bento">
        <div class="bx w3"><span class="bg-ic">${ico('pct')}</span><span class="tagx">главное</span><b class="bnum grad-t">0%</b><h3>цена без надбавок</h3><p>не действуют надбавка по часам (днём и вечером до +${d.evening_max}%), надбавка за спрос и за мелкий заказ (+${pct(d.small_adj)}). всегда базовая цена — и все скидки сверху.</p></div>
        <div class="bx w3"><span class="bg-ic">${ico('star')}</span><b class="bnum grad-t">${d.cashback_pct}%</b><h3>кэшбэк с каждой покупки</h3><p>возвращаем на баланс с каждой покупки звёзд. балансом можно платить за звёзды и premium.</p></div>
        <div class="bx w2"><span class="bg-ic">${ico('spin')}</span><b class="bnum grad-t">×${d.spins_per_day}</b><h3>спина в рулетке</h3><p>два спина — каждый восстанавливается через 24 часа, и скидка не блокирует прокрутку.</p></div>
        <div class="bx w2"><span class="bg-ic">${ico('friend')}</span><b class="bnum grad-t">${pct(d.ref_first)}</b><h3>с покупок друзей</h3><p>вместо ${pct(d.ref_first_base)} с первой и ${pct(d.ref_next)} вместо ${pct(d.ref_next_base)} — со следующих.</p></div>
        <div class="bx w2"><span class="bg-ic">${ico('clock')}</span><b class="bnum grad-t">1-й</b><h3>в очереди за акциями</h3><p>новые скидки и золотой час открываются вам сразу, остальным — позже.</p></div>
        <div class="bx w3 slim"><span class="ic2">${ico('star')}</span><div><h3>${d.codes_n} промокода в месяц</h3><p>скидка ${d.codes_pct}% друзьям на первую покупку — новые коды каждый месяц</p></div></div>
        <div class="bx w3 slim"><span class="ic2">${ico('spin')}</span><div><h3>свой вид мини-аппа</h3><p>темы «золото», «неон», «лёд» и анимированная рамка аватарки</p></div></div>
        <div class="bx w6 slim"><span class="ic2">${ico('friend')}</span><div><h3>своя реферальная ссылка</h3><p>вместо цифр — ваше имя: t.me/gracesapp?start=vasya. задаётся в разделе «рефералы»</p></div></div>
        <div class="bx w3 slim"><span class="ic2">${ico('star')}</span><div><h3>ловец звёзд — ${d.catch_plus} попыток</h3><p>вместо ${d.catch_base} за 24 часа: больше шансов забрать скидку из мини-игры</p></div></div>
        <div class="bx w3 slim"><span class="ic2">${ico('clock')}</span><div><h3>подсказка, когда дешевле</h3><p>на главной видно, когда звёзды дешевле обычного, а оповещение о цене приходит сразу</p></div></div>
        <div class="bx w6 slim"><span class="ic2">${ico('shield')}</span><div><h3>приоритет в поддержке и значок в профиле</h3><p>на ваши обращения отвечаем первыми</p></div></div>
      </div></div>
    ${d.codes && d.codes.length ? `<div class="card"><h2>промокоды для друзей · этот месяц</h2><p class="mut" style="margin:0 0 12px">каждый — скидка ${d.codes_pct}% на первую покупку одного друга</p>
      <div class="refgrid">${d.codes.map(c => `<div class="refc"><div style="flex:1;min-width:0"><b style="font-family:ui-monospace,monospace">${esc(c.code)}</b><span class="mut2" style="font-size:12px">${c.used ? 'использован · ' + esc(c.by || 'друг') : 'свободен'}</span></div>${c.used ? '<span class="pill ok">✓</span>' : `<button class="btn2 acc" type="button" data-cl="${esc(c.link)}">ссылка</button>`}</div>`).join('')}</div></div>` : ''}
    <div class="card"><h2>обычный аккаунт и grace plus</h2>
      <div class="cmp"><div class="cmp-h"><span></span><span>обычный</span><span class="grad-t">grace plus</span></div>
      ${rows.map(r => `<div class="cmp-r"><span>${esc(r[0])}</span><span class="mut">${esc(r[1])}</span><b>${esc(r[2])}</b></div>`).join('')}</div></div>
    <div><h2 class="sec" style="margin-bottom:14px">вопросы</h2>
      <details class="qa"><summary>когда списываются деньги?</summary><p>первый раз — при подключении. дальше, если автопродление включено, за час до конца периода по той же цене, что при подключении. после каждого списания бот пришлёт уведомление.</p></details>
      <details class="qa"><summary>как отключить автопродление?</summary><p>кнопкой на этой странице или в мини-аппе. подписка продолжит работать до конца оплаченного периода, новых списаний не будет.</p></details>
      <details class="qa"><summary>что если на карте не хватит денег?</summary><p>попробуем списать раз в сутки, всего ${d.retry_max} раза. если не получится — автопродление выключится само, а доступ сохранится до конца оплаченного периода.</p></details>
      <details class="qa"><summary>можно оплатить один раз, без привязки карты?</summary><p>да — снимите галочку «продлевать автоматически» перед оплатой: подписка будет на ${d.days} дней, карта не сохранится.</p></details>
    </div>
  </div>`;
  document.querySelectorAll('[data-cl]').forEach(b => b.onclick = async () => {
    try { await navigator.clipboard.writeText(b.dataset.cl); toast('ссылка с промокодом скопирована'); } catch (_) { prompt('скопируйте ссылку', b.dataset.cl); }
  });
  import('/s/js/star3d.js?v=4').then(m => { if ($('gem3d')) { m.mountStar($('gem3d'), { shape: 'gem' }); $('gem-fb').classList.add('hidden'); } }).catch(() => {});
  if ($('p-auto')) $('p-auto').onclick = async () => {
    try { await api('/api/plus/auto', { method: 'POST', body: { on: !d.auto } }); toast(d.auto ? 'автопродление отключено' : 'автопродление включено'); viewPlus(); } catch (e) { toast(e.message); }
  };
  if ($('p-buy')) $('p-buy').onclick = async () => {
    const w = window.open('', '_blank');
    try {
      const r = await api('/api/plus/subscribe', { method: 'POST', body: { auto: $('p-autochk').checked } });
      if (w) w.location.href = r.pay_url; else window.open(r.pay_url, '_blank');
      $('p-wait').style.display = 'block';
      const t0 = Date.now();
      clearInterval(viewTimer);
      viewTimer = setInterval(async () => {
        if (Date.now() - t0 > 20 * 60000) return clearInterval(viewTimer);
        try { const x = await api('/api/plus'); if (x.active) { clearInterval(viewTimer); toast('grace plus подключён!'); viewPlus(); loadMe(); } } catch (_) {}
      }, 3000);
    } catch (e) { if (w) w.close(); toast(e.message); }
  };
}

// ---- профиль
const ST_PILL = { done: ['ok', 'выдано'], wait: ['wait', 'ожидает'], unpaid: ['bad', 'не оплачен'], going: ['wait', 'выдаётся'], delay: ['bad', 'задержка'] };
function teamCard(t) {
  if (!t) return '';
  const w = Math.min(100, t.progress / t.target * 100), days = Math.max(0, Math.ceil((t.ends - Date.now() / 1000) / 86400));
  const prize = `скидка ${t.pct}% ${t.ttl_days === 1 ? 'на сутки' : 'на ' + t.ttl_days + ' дн.'}`;
  const note = t.reached ? (t.joined ? `цель выполнена! ваша награда — ${prize} — уже начислена` : `цель выполнена! купите звёзды до воскресенья — тоже получите ${prize.replace('скидка', 'скидку')}`)
    : (t.joined ? `ваш вклад: ${int(t.mine)} ★ ✓ — когда копилка наполнится, получите ${prize.replace('скидка', 'скидку')}` : `покупайте звёзды как обычно — каждая покупка идёт в копилку. наберём цель — всем, кто покупал на этой неделе, ${prize}`);
  return `<div class="card team"><div class="rowx" style="justify-content:space-between;align-items:baseline"><h2 style="margin:0">общая копилка недели <span class="mut" style="font-size:14px;font-weight:400">· ${dm(t.week_from)}–${dm(t.week_to)}</span></h2><span class="mut2" style="font-size:13px">${t.reached ? 'выполнено' : days <= 1 ? 'последний день' : 'ещё ' + days + ' ' + plural(days, 'день', 'дня', 'дней')}</span></div>
    <div style="margin:12px 0 10px"><b class="grad-t" style="font-size:34px;white-space:nowrap">${int(t.progress)}</b> <span class="mut">из ${int(t.target)} ★ — все покупатели вместе</span></div>
    <div class="prog" style="height:12px"><i style="width:${w.toFixed(1)}%"></i></div>
    <p style="margin:12px 0 0;font-size:14px;color:${t.joined || t.reached ? 'var(--ok)' : 'var(--mut)'}">${esc(note)}</p></div>`;
}

async function viewProfile() {
  loading('profile');
  let d;
  try { d = await api('/api/profile'); } catch (e) { return errView('profile', e); }
  const nm = d.username ? '@' + d.username : d.first_name;
  const ach = d.achievements.map(a => `<div class="ach${a.done && !a.claimed ? ' done' : ''}"><div class="tl"><span>${esc(a.title.toLowerCase())}</span><span class="mut" style="font-weight:400;font-size:13px">${int(a.cur)}/${int(a.goal)}</span></div>
    <div class="prog"><i style="width:${Math.round(a.cur / a.goal * 100)}%"></i></div><small>${esc(a.desc.toLowerCase())}<br>приз: ${esc(a.prize)}</small>
    ${a.claimed ? '<span class="got">✓ получено</span>' : a.done ? `<button class="btn2 acc" type="button" data-claim="${esc(a.key)}">забрать</button>` : ''}</div>`).join('');
  const orders = d.orders.length ? d.orders.map(o => { const p = ST_PILL[o.st] || ['ok', 'выдано'];
    return `<div class="ord"><div class="w"><b>${esc(o.title.toLowerCase().replace('grace plus', 'grace plus'))}</b><span>${esc(o.id)} · ${esc(o.when)}${o.tx ? ` · <a href="https://tonviewer.com/transaction/${esc(o.tx)}" target="_blank" rel="noopener">tonviewer</a>` : ''}</span></div><b style="white-space:nowrap">${money(o.sum)} ₽</b><span class="pill ${p[0]}">${p[1]}</span></div>`; }).join('')
    : '<p class="mut" style="margin:0">покупок пока нет</p>';
  $('v-profile').innerHTML = `<div class="pagew">
    <div class="ph"><div class="rowx"><span class="ava" style="width:64px;height:64px;border-radius:32px;font-size:26px">${esc((d.username || d.first_name || 'g')[0].toUpperCase())}</span>
      <div><h1 style="font-size:34px">${esc(nm)}</h1>${d.plus.active ? `<span class="pill ok" style="margin-top:6px">grace plus до ${dm(d.plus.until)}</span>` : ''}</div></div></div>
    <div class="g3">
      <div class="kpi"><span>баланс</span><b class="grad-t">${money(d.balance)} ₽</b></div>
      <div class="kpi"><span>куплено звёзд</span><b>${int(d.stars)} ★</b></div>
      <div class="kpi"><span>${d.saved && d.saved.total >= 1 ? 'сэкономили с grace' : 'потрачено'}</span><b>${d.saved && d.saved.total >= 1 ? money(d.saved.total) : money(d.spent)} ₽</b></div>
    </div>
    ${teamCard(d.team)}
    <div class="g2">
      <div class="card"><h2>мои заказы</h2>${orders}</div>
      <div style="display:flex;flex-direction:column;gap:20px">
        <div class="card"><h2>пополнить баланс</h2><div class="rowx"><input class="inp2" id="tp" inputmode="numeric" placeholder="от ${d.min_topup} до ${d.max_topup} ₽"><button class="btn2 acc" type="button" id="tp-go">пополнить</button></div><p class="mut2" style="font-size:12px;margin:8px 0 0">картой РФ через ЮKassa</p></div>
        <div class="card"><h2>серия покупок</h2><p style="margin:0;font-size:28px;font-weight:700">${d.streak} ${plural(d.streak, 'день', 'дня', 'дней')} 🔥</p><p class="mut" style="margin:8px 0 0;font-size:14px;line-height:1.45">покупайте ${d.spin_days} дня подряд — бонусный спин, ${d.disc_days} дней — скидка ${d.disc_pct}%</p></div>
        <div class="card"><h2>оповещение о цене</h2><div class="rowx"><input class="inp2" id="al" inputmode="decimal" placeholder="цена за ⭐, сейчас ${money(d.price_now)}" value="${d.alert ? String(d.alert).replace('.', ',') : ''}"><button class="btn2 acc" type="button" id="al-go">сохранить</button></div><p class="mut2" style="font-size:12px;margin:8px 0 0">бот напишет, когда звезда подешевеет. пусто — выключить</p></div>
      </div>
    </div>
    <div><h2 class="sec" style="margin-bottom:14px">достижения</h2><div class="g3">${ach}</div></div>
    <p class="mut2" style="font-size:13px;margin:0"><a href="${esc(d.offer_url)}" target="_blank" rel="noopener">оферта</a> · <a href="${esc(d.policy_url)}" target="_blank" rel="noopener">политика конфиденциальности</a></p>
  </div>`;
  $('v-profile').querySelectorAll('[data-claim]').forEach(b => b.onclick = async () => {
    b.disabled = true;
    try { const r = await api('/api/achievements/claim', { method: 'POST', body: { key: b.dataset.claim } }); toast('награда получена: ' + r.prize); viewProfile(); loadMe(); }
    catch (e) { toast(e.message); b.disabled = false; }
  });
  $('tp-go').onclick = async () => {
    const w = window.open('', '_blank');
    try { const r = await api('/api/topup', { method: 'POST', body: { amount: $('tp').value.replace(/\D/g, '') } });
      if (r.need_sub) { if (w) w.close(); window.open(r.channel_url, '_blank'); toast('пополнение — для подписчиков канала. подпишитесь и попробуйте снова'); return; }
      if (w) w.location.href = r.pay_url; else window.open(r.pay_url, '_blank'); toast('после оплаты баланс обновится сам');
      const b0 = d.balance, t0 = Date.now();
      clearInterval(viewTimer);
      viewTimer = setInterval(async () => { if (Date.now() - t0 > 600000) return clearInterval(viewTimer); try { const x = await api('/api/me'); if (x.balance > b0) { clearInterval(viewTimer); toast('баланс пополнен'); viewProfile(); loadMe(); } } catch (_) {} }, 4000);
    } catch (e) { if (w) w.close(); toast(e.message); }
  };
  $('al-go').onclick = async () => {
    try { const r = await api('/api/profile/alert', { method: 'POST', body: { price: $('al').value.trim() } }); toast(r.alert ? `напишем, когда цена опустится до ${money(r.alert)} ₽` : 'оповещение выключено'); }
    catch (e) { toast(e.message); }
  };
}

// ---- рефералы
async function viewRefs() {
  loading('refs');
  let d;
  try { d = await api('/api/referrals'); } catch (e) { return errView('refs', e); }
  const share = `https://t.me/share/url?url=${encodeURIComponent(d.link)}&text=${encodeURIComponent('звёзды telegram дешевле, чем в приложении — попробуй')}`;
  const list = d.refs.length ? `<div class="refgrid">${d.refs.map(r => `<div class="refc"><img src="${esc(r.av)}" alt="" loading="lazy"><div style="flex:1;min-width:0"><b>${esc(r.name)}</b><span class="mut2" style="font-size:12px">${r.bought ? `купил ${int(r.stars)} ★` : 'ещё не покупал'}</span></div>${r.bought ? '<span class="pill ok">✓</span>' : ''}</div>`).join('')}</div>`
    : `<div class="gate" style="margin:6px auto 4px"><p>пока никого — отправьте ссылку другу, и он появится здесь</p></div>`;
  $('v-refs').innerHTML = `<div class="pagew">
    <div class="ref-hero">
      <div>
        <h1>зовите друзей —<br><span class="grad-t">получайте ${d.first_pct}%</span></h1>
        <p class="lead">с первой покупки друга и ${d.next_pct}% со всех следующих. бонус приходит на баланс — им можно платить за звёзды и premium.${d.plus_boost ? ` <span style="color:var(--acc2)">ставка повышена с grace plus — обычно ${d.base_first}% и ${d.base_next}%.</span>` : (d.plus_first > d.base_first || d.plus_next > d.base_next) ? ` <a href="/plus" style="color:var(--acc2)">с grace plus — ${d.plus_first}% с первой покупки и ${d.plus_next}% со следующих →</a>` : ''}</p>
        <div class="linkbox"><code id="rl">${esc(d.link)}</code><button class="btn2 acc" type="button" id="rl-c" aria-label="скопировать ссылку" title="скопировать" style="padding:0;width:44px;justify-content:center"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><rect x="8" y="8" width="12" height="12" rx="2.5"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></svg></button></div>
        <div class="btns" style="margin-top:12px"><a class="btn2" target="_blank" rel="noopener" href="${share}"><svg width="16" height="16"><use href="#tgi"/></svg>отправить в Telegram</a></div>
      </div>
      <div class="ticket"><div class="ticket-in" style="padding:24px">
        <div class="calc">
          <div class="lbl">сколько вы получите</div>
          <div class="mut" style="font-size:14px">друг покупает <b style="color:#fff" id="c-n">500</b> ⭐ в месяц</div>
          <input type="range" min="50" max="5000" step="50" value="500" id="c-r" aria-label="сколько звёзд покупает друг">
          <div class="t-cut" style="margin:6px 0"></div>
          <div class="ln"><span>с первой покупки</span><span id="c-1"></span></div>
          <div class="ln"><span>каждый следующий месяц</span><span id="c-2"></span></div>
          <div class="ln"><span>за год с одного друга</span><span class="big grad-t" id="c-y" style="font-size:30px"></span></div>
        </div>
      </div></div>
    </div>
    <div class="g3" style="grid-template-columns:repeat(auto-fit,minmax(280px,1fr))">
      <div class="card" style="margin:0"><h2>своя ссылка${d.plus ? ' <span class="pill ok">grace plus</span>' : ''}</h2>
        ${d.plus ? `<p class="mut" style="margin:0 0 10px">вместо цифр — ваше имя. 4–24 символа: латиница, цифры и «_». старая ссылка продолжит работать.</p>
        <label class="linkbox" style="cursor:text"><code class="mut2" style="flex:none">${esc(d.slug_prefix)}</code><input id="rs-i" maxlength="24" autocomplete="off" spellcheck="false" placeholder="${esc(d.slug || 'ваше_имя')}" style="flex:1;min-width:80px;background:transparent;border:0;outline:0;color:var(--acc2);font:inherit"><button class="btn2 acc" type="button" id="rs-b">${d.slug ? 'изменить' : 'сохранить'}</button></label>`
        : `<p class="mut" style="margin:0 0 12px">ссылка с вашим именем вместо цифр, например ${esc(d.slug_prefix)}vasya — в grace plus.</p><a class="btn2" href="/plus">подробнее о grace plus</a>`}
      </div>
      <div class="card" style="margin:0"><h2>вывести бонус звёздами</h2>
        ${(d.has_username && !d.wd_busy && d.wd_unit && Math.floor(d.wd_avail / d.wd_unit) >= d.wd_min) ? `<p class="mut" style="margin:0 0 10px">по себестоимости, без нашей наценки: ${money(d.wd_unit)} ₽ за звезду. доступно <b class="grad-t">${money(d.wd_avail)} ₽</b>${d.username ? ` · придут на @${esc(d.username)}` : ''}.</p>` : `<p class="mut" style="margin:0 0 10px">доступно <b class="grad-t">${money(d.wd_avail)} ₽</b> бонуса с рефералов.</p>`}
        ${!d.has_username ? '<p class="mut2">нужен @username в настройках Telegram — звёзды придут на него</p>'
          : d.wd_busy ? '<p class="mut2">вывод уже идёт — бот пришлёт сообщение</p>'
          : (d.wd_unit && Math.floor(d.wd_avail / d.wd_unit) >= d.wd_min) ? `<div class="linkbox"><input id="wd-i" type="number" min="${d.wd_min}" placeholder="${Math.floor(d.wd_avail / d.wd_unit)}" style="flex:1;min-width:0;background:transparent;border:0;outline:0;color:#fff;font:inherit"><span class="mut2">⭐</span><button class="btn2 acc" type="button" id="wd-b">вывести</button></div>`
          : `<p class="mut2">бонус с покупок друзей можно забрать звёздами без нашей наценки — вывод откроется, когда накопится на ${d.wd_min} ⭐</p>`}
      </div>
    </div>
    <div class="g3">
      <div class="kpi"><span>приглашено</span><b>${int(d.total)}</b></div>
      <div class="kpi"><span>из них купили</span><b>${int(d.buyers)}</b></div>
      <div class="kpi"><span>заработано</span><b class="grad-t">${money(d.earned)} ₽</b></div>
    </div>
    <div class="steps3">
      <div class="step3"><span class="ci"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/></svg></span><b>1. поделитесь ссылкой</b><span>отправьте её другу или в чат — друг откроет бота по вашей ссылке</span></div>
      <div class="step3"><span class="ci"><svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor"><use href="#st"/></svg></span><b>2. друг покупает звёзды</b><span>в боте, мини-аппе или на сайте — без разницы</span></div>
      <div class="step3"><span class="ci"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z"/><path d="M4 7l11-3v3"/></svg></span><b>3. бонус на баланс</b><span>${d.first_pct}% с первой покупки и ${d.next_pct}% с каждой следующей — сразу после выдачи</span></div>
    </div>
    ${d.pb ? '' : `<div class="card" style="display:flex;align-items:center;gap:16px;flex-wrap:wrap"><div style="flex:1;min-width:240px"><h2 style="margin-bottom:6px">свой бот звёзд под вашим названием</h2><p class="mut" style="margin:0">вы ставите наценку и зарабатываете с каждой покупки — выдачу, оплату и мини-апп берём на себя. вывод по СБП.</p></div><a class="btn2 acc" target="_blank" rel="noopener" href="https://t.me/${esc(S.bot || 'gracesapp')}?start=partner">создать своего бота</a></div>`}
    <div class="card"><h2>приглашённые${d.total ? ` · ${int(d.total)}` : ''}</h2>${list}</div>
  </div>`;
  const calc = () => {
    const n = +$('c-r').value, price = n * (d.unit || 1.4);
    const a1 = price * d.first_pct / 100, a2 = price * d.next_pct / 100;
    $('c-n').textContent = int(n);
    $('c-1').textContent = money(a1) + ' ₽';
    $('c-2').textContent = money(a2) + ' ₽';
    $('c-y').textContent = int(a1 + a2 * 11) + ' ₽';
  };
  $('c-r').oninput = calc; calc();
  $('rl-c').onclick = async () => {
    try { await navigator.clipboard.writeText(d.link); toast('ссылка скопирована'); }
    catch (_) { const r = document.createRange(); r.selectNodeContents($('rl')); const sl = getSelection(); sl.removeAllRanges(); sl.addRange(r); toast('выделили ссылку — нажмите ctrl+c'); }
  };
  if ($('rs-b')) $('rs-b').onclick = async () => {
    const v = ($('rs-i').value || '').trim().toLowerCase().replace(/^@/, '');
    if (!v) return toast('введите имя для ссылки');
    try { await api('/api/referrals/slug', { method: 'POST', body: { slug: v } }); toast('ссылка сохранена'); viewRefs(); }
    catch (e) { toast(e.message); }
  };
  if ($('wd-b')) $('wd-b').onclick = async () => {
    const n = parseInt($('wd-i').value || $('wd-i').placeholder, 10);
    if (!n || n < d.wd_min) return toast('минимум ' + d.wd_min + ' звёзд');
    if (!confirm('вывести ' + n + ' ⭐ на @' + d.username + '? спишется ≈ ' + money(Math.ceil(n * d.wd_unit * 100) / 100) + ' ₽ бонуса.')) return;
    $('wd-b').disabled = true;
    try { await api('/api/referrals/withdraw', { method: 'POST', body: { stars: n } }); toast('отправляем звёзды — бот пришлёт сообщение'); viewRefs(); }
    catch (e) { toast(e.message); $('wd-b').disabled = false; }
  };
}



// ---- кабинет API-партнёра (/panel-api, 25.10.2026): обзор, операции, пополнение, интеграция
const AP = { tab: 'overview', p: '30', f: '', q: '', page: 0, d: null, cur: 'TON' };
const tonf = (x, n = 4) => (Math.round(Number(x || 0) * 10 ** n) / 10 ** n).toLocaleString('ru-RU', { maximumFractionDigits: n });
const dtm = ts => { if (!ts) return '—'; const d = new Date((ts + 3 * 3600) * 1000); return dm(ts) + ' ' + String(d.getUTCHours()).padStart(2, '0') + ':' + String(d.getUTCMinutes()).padStart(2, '0'); };
const OST = { done: ['ok', 'выдано'], failed: ['bad', 'отказ · возврат'], queued: ['wait', 'в очереди'], processing: ['wait', 'выдаётся'], checking: ['wait', 'проверяем кошелёк'] };

async function viewApi() {
  loading('api');
  try { AP.d = await api('/api/apip/dash?p=' + AP.p); } catch (e) { return errView('api', e); }
  renderApi();
}

function renderApi() {
  const d = AP.d, st = d.stats;
  const tabs = [['overview', 'обзор'], ['orders', 'операции'], ['deposit', 'пополнение'], ['dev', 'интеграция']];
  const head = `<div class="ahead">
      <div class="ahead-l"><span class="kicker">кабинет API</span><h1>@${esc(d.bot)}</h1>
        <div class="ameta"><span class="pill ${d.status === 'active' ? 'ok' : 'bad'}">${d.status === 'active' ? 'работает' : 'приостановлен'}</span>
          <span>себестоимость + ${String(d.fee_pct).replace('.', ',')}%</span><i></i><span>до ${d.rate_min} заказов в минуту</span></div></div>
      <a class="btn2 acc" href="${esc(d.docs)}" target="_blank" rel="noopener">документация API</a></div>
    <div class="g4">
      <div class="kpi"><span>депозит</span><b class="grad-t">${tonf(d.balance_ton)} TON</b><small>≈ ${int(d.balance_rub)} ₽</small></div>
      <div class="kpi"><span>хватит примерно на</span><b>${int(d.stars_est)} ★</b><small>1 TON ≈ ${int(d.stars_per_ton)} ★ при заказах по 500</small></div>
      <div class="kpi"><span>в работе сейчас</span><b>${d.in_work.n}</b><small>${d.in_work.n ? 'удержано ' + tonf(d.in_work.ton) + ' TON' : 'очередь пуста'}</small></div>
      <div class="kpi"><span>выдано за всё время</span><b>${int(d.all.stars)} ★</b><small>${int(d.all.orders)} заказов${d.all.premium ? ' · premium ' + d.all.premium : ''}</small></div>
    </div>
    <div class="atabs">${tabs.map(([k, n]) => `<button type="button" data-at="${k}" class="${AP.tab === k ? 'on' : ''}">${n}</button>`).join('')}</div>`;
  let body = '';
  if (AP.tab === 'overview') {
    const per = d.periods.map(([k, n]) => `<button type="button" data-ap="${k}" class="${AP.p === k ? 'on' : ''}">${n}</button>`).join('');
    const mx = Math.max(1, ...d.days.map(x => Math.max(x.spent, x.revenue)));
    const bars = d.days.map(x => `<div class="b" title="${x.d}: ${x.orders} заказов · ${int(x.stars)} ★ · потрачено ${money(x.spent)} ₽${x.revenue ? ' · выручка ' + money(x.revenue) + ' ₽ · прибыль ' + money(x.profit) + ' ₽' : ''}">
        <i style="height:${x.spent / mx * 100}%"></i>${x.profit > 0 ? `<em style="height:${x.profit / mx * 100}%"></em>` : ''}</div>`).join('');
    const pr = d.price;
    body = `<div class="pchips">${per}</div>
      <div class="g4">
        <div class="kpi"><span>выдач</span><b>${int(st.orders)}</b><small>${int(st.stars)} ★${st.premium ? ' · premium ' + st.premium : ''}${st.failed ? ' · отказов ' + st.failed : ''}</small></div>
        <div class="kpi"><span>потрачено с депозита</span><b>${tonf(st.spent_ton, 3)} TON</b><small>≈ ${money(st.spent_rub)} ₽ по курсу на момент выдач</small></div>
        <div class="kpi"><span>ваша выручка</span><b>${st.revenue_rub != null ? money(st.revenue_rub) + ' ₽' : '—'}</b><small>${st.revenue_rub != null ? 'по ' + st.with_price + ' заказам с ценой продажи' : 'передавайте sale_price_rub в заказе'}</small></div>
        <div class="kpi"><span>ваша прибыль</span><b style="color:${(st.profit_rub || 0) >= 0 ? 'var(--ok)' : 'var(--bad)'}">${st.profit_rub != null ? money(st.profit_rub) + ' ₽' : '—'}</b><small>${st.margin_pct != null ? 'маржа ' + String(st.margin_pct).replace('.', ',') + '%' : 'выручка − списано с депозита'}</small></div>
      </div>
      <div class="g2">
        <div class="card"><h2>по дням · 30 дней</h2><div class="abars">${bars}</div><div class="axl"><span>${d.days[0].d}</span><span>${d.days[14].d}</span><span>сегодня</span></div>
          <p class="mut2" style="font-size:13px;margin:10px 0 0"><span style="color:#FF9A2E">■</span> потрачено с депозита, ₽ · <span style="color:var(--ok)">■</span> ваша прибыль (если передаёте цену продажи). наведите на столбик — подробности</p></div>
        <div class="card"><h2>цена сейчас</h2>
          ${[100, 500, 1000].map(n => `<div class="ln"><span>${int(n)} ★</span><span>${pr.stars[n] != null ? tonf(pr.stars[n]) + ' TON <span class="mut2">≈ ' + money(pr.stars[n] * d.ton_rub) + ' ₽</span>' : '—'}</span></div>`).join('')}
          ${[3, 6, 12].map(m => `<div class="ln"><span>premium ${m} мес.</span><span>${pr.premium[m] != null ? tonf(pr.premium[m]) + ' TON <span class="mut2">≈ ' + money(pr.premium[m] * d.ton_rub) + ' ₽</span>' : '—'}</span></div>`).join('')}
          <p class="mut2" style="font-size:13px;margin:12px 0 0;line-height:1.45">цена = себестоимость (цена fragment + комиссия сети TON) + ${String(d.fee_pct).replace('.', ',')}%. курс 1 TON ≈ ${money(d.ton_rub)} ₽ — только для справки, списываем в TON.</p></div>
      </div>
      <div class="g3"><div class="kpi"><span>средняя выдача</span><b>${st.avg_sec != null ? String(st.avg_sec).replace('.', ',') + ' с' : '—'}</b></div>
        <div class="kpi"><span>пополнено за период</span><b>${tonf(st.deposits_ton, 3)} TON</b><small>${st.deposits_n} пополнений</small></div>
        <div class="kpi"><span>отказов за период</span><b>${st.failed}</b><small>деньги за них вернулись на депозит</small></div></div>`;
  } else if (AP.tab === 'orders') {
    body = `<div class="card"><div class="rowx" style="justify-content:space-between;flex-wrap:wrap;gap:10px;margin-bottom:12px">
        <div class="pchips">${[['', 'все'], ['done', 'выдано'], ['work', 'в работе'], ['failed', 'отказ']].map(([k, n]) => `<button type="button" data-of="${k}" class="${AP.f === k ? 'on' : ''}">${n}</button>`).join('')}</div>
        <input class="inp2" id="ao-q" style="max-width:320px" placeholder="поиск: external_id, @получатель, номер" value="${esc(AP.q)}"></div><div id="ao-list"><span class="spinner"></span></div></div>`;
  } else if (AP.tab === 'deposit') {
    const deps = d.deposits.length ? `<div class="tblw"><table class="tbl"><tr><th>когда</th><th class="r">сумма</th><th class="r">зачислено</th><th>статус</th></tr>${d.deposits.map(x => `<tr><td>${dtm(x.created)}</td>
        <td class="r">${x.asset === 'USDT' ? money(x.asset_amount) + ' USDT' : tonf(x.amount) + ' TON'}</td>
        <td class="r">${x.credited != null ? tonf(x.credited) + ' TON' + (x.asset === 'USDT' && x.usd_rate ? `<br><span class="mut2" style="font-size:12px">курс 1 TON = ${tonf(x.usd_rate, 4)} $</span>` : '') + (x.fee ? `<br><span class="mut2" style="font-size:12px">комиссия ${tonf(x.fee)} TON</span>` : '') : '—'}</td>
        <td>${x.status === 'paid' ? '<span class="pill ok">зачислено</span>' : x.status === 'pending' ? `<a class="pill wait" href="${esc(x.url)}" target="_blank" rel="noopener">ждёт оплаты →</a>` : '<span class="pill bad">истёк</span>'}</td></tr>`).join('')}</table></div>` : '<p class="mut" style="margin:0">пополнений пока не было</p>';
    body = `<div class="g2"><div class="card"><h2>история пополнений</h2>${deps}</div>
      <div class="card"><h2>пополнить депозит</h2><p class="mut" style="margin:0 0 12px;font-size:14px;line-height:1.5">через @CryptoBot в TON или USDT. USDT зачисляется в TON по курсу на момент оплаты, без комиссии. счёт откроется в Telegram, после оплаты депозит пополнится сам за несколько секунд. депозит невозвратный — он расходуется только на выдачи для вашего бота.</p>
        <div class="pchips" style="margin-bottom:12px">${['TON', 'USDT'].map(c => `<button type="button" data-cur="${c}" class="${AP.cur === c ? 'on' : ''}">${c}</button>`).join('')}</div>
        <div class="rowx"><input class="inp2" id="ad-amt" inputmode="decimal" placeholder="${AP.cur === 'TON' ? 'сумма в TON, например 10' : 'сумма в USDT, например 50'}"><button class="btn2 acc" type="button" id="ad-go">пополнить</button></div>
        <p class="mut2" id="ad-est" style="font-size:13px;margin:10px 0 0"></p></div></div>`;
  } else {
    const keys = d.keys.length ? d.keys.map(k => `<div class="ord"><div class="w"><b class="mono">${esc(k.prefix)}…</b><span>${esc(k.name || 'без названия')} · создан ${dtm(k.created)} · ${k.last ? 'использован ' + dtm(k.last) : 'ещё не использовался'}</span></div>
        ${k.revoked ? '<span class="pill bad">отозван</span>' : `<button class="btn2" type="button" data-kr="${k.id}">отозвать</button>`}</div>`).join('') : '<p class="mut" style="margin:0">ключей пока нет — создайте первый</p>';
    const wh = d.webhook;
    const hooks = d.hooks.length ? `<div class="tblw"><table class="tbl"><tr><th>когда</th><th>событие</th><th>результат</th><th class="r hm">время</th></tr>${d.hooks.map(h => `<tr><td>${dtm(h.ts)}</td><td>${esc(h.event)}${h.order ? ' #' + h.order : ''}</td>
        <td>${h.error ? `<span class="pill bad">${esc(h.error).slice(0, 60)}</span>` : `<span class="pill ok">${h.code}</span>`}</td><td class="r hm">${h.ms} мс</td></tr>`).join('')}</table></div>` : '<p class="mut" style="margin:0;font-size:14px">уведомлений ещё не было</p>';
    body = `<div class="g2"><div style="display:flex;flex-direction:column;gap:20px">
        <div class="card"><h2>уведомления (webhook)</h2><p class="mut" style="margin:0 0 12px;font-size:14px;line-height:1.5">когда заказ выдан или получил отказ, мы отправим POST с JSON на ваш адрес — не нужно опрашивать статус. запрос подписан секретом (заголовок X-Grace-Signature), повторяем до 6 раз, пока не ответите 2xx.</p>
          <div class="rowx"><input class="inp2" id="wh-url" placeholder="https://ваш-сервер/grace/webhook" value="${esc(wh.url || '')}"><button class="btn2 acc" type="button" id="wh-save">сохранить</button></div>
          ${wh.url ? `<div class="keybox"><span class="mut2" style="font-size:12px">секрет для проверки подписи</span><div class="mono" id="wh-sec" style="margin-top:4px">${'•'.repeat(24)}</div></div>
          <div class="rowx" style="flex-wrap:wrap;gap:8px"><button class="btn2" type="button" id="wh-show">показать секрет</button><button class="btn2" type="button" id="wh-copy">скопировать</button><button class="btn2" type="button" id="wh-rot">новый секрет</button><button class="btn2 acc" type="button" id="wh-test">проверить</button></div>` : ''}</div>
        <div class="card"><h2>последние уведомления</h2>${hooks}</div></div>
      <div class="card"><h2>API-ключи</h2><p class="mut" style="margin:0 0 12px;font-size:14px;line-height:1.5">ключ передаётся в заголовке <span class="mono" style="white-space:nowrap;word-break:normal">Authorization: Bearer gsk_…</span>. показываем его один раз — сохраните у себя. храните ключ только на сервере, не в коде бота на клиенте.</p>
        ${keys}<div class="rowx" style="margin-top:14px"><input class="inp2" id="k-name" placeholder="название, например «основной сервер»"><button class="btn2 acc" type="button" id="k-new">создать ключ</button></div>
        <p class="mut2" style="font-size:13px;margin:14px 0 0">адрес API: <span class="mono">${esc(location.origin)}/api/v1/</span> · <a href="${esc(d.docs)}" target="_blank" rel="noopener">документация</a></p></div></div>`;
  }
  $('v-api').innerHTML = `<div class="pagew">${head}${body}</div>`;
  const V = $('v-api');
  V.querySelectorAll('[data-at]').forEach(b => b.onclick = () => { AP.tab = b.dataset.at; renderApi(); });
  V.querySelectorAll('[data-ap]').forEach(b => b.onclick = async () => { AP.p = b.dataset.ap; await viewApi(); });
  if (AP.tab === 'orders') {
    V.querySelectorAll('[data-of]').forEach(b => b.onclick = () => { AP.f = b.dataset.of; AP.page = 0; renderApi(); });
    let t = 0;
    $('ao-q').oninput = e => { clearTimeout(t); t = setTimeout(() => { AP.q = e.target.value.trim(); AP.page = 0; loadApiOrders(); }, 350); };
    loadApiOrders();
  }
  if (AP.tab === 'deposit') {
    const usdt = AP.cur === 'USDT' && d.ton_usd > 0;
    const est = () => {
      const v = Number(String($('ad-amt').value).replace(',', '.'));
      const t = usdt ? v / d.ton_usd : v;
      $('ad-est').textContent = v > 0
        ? (usdt ? `≈ ${tonf(t, 3)} TON · ` : '') + `≈ ${int(t * d.stars_per_ton)} ★ · ≈ ${int(t * d.ton_rub)} ₽`
        : usdt ? `1 TON ≈ ${tonf(d.ton_usd, 3)} USDT ≈ ${int(d.stars_per_ton)} ★ · от ${money(d.min_usdt)} USDT` : `1 TON ≈ ${int(d.stars_per_ton)} ★ по текущей цене · от ${d.min_deposit} TON`;
    };
    $('ad-amt').oninput = est; est();
    V.querySelectorAll('[data-cur]').forEach(b => b.onclick = () => { AP.cur = b.dataset.cur; renderApi(); });
    $('ad-go').onclick = async () => {
      const w = window.open('', '_blank');
      try {
        const r = await api('/api/apip/deposit', { method: 'POST', body: { amount: $('ad-amt').value.replace(',', '.'), asset: AP.cur } });
        if (w) w.location.href = r.pay_url; else window.open(r.pay_url, '_blank');
        toast('счёт открыт в CryptoBot — после оплаты депозит пополнится сам');
        const b0 = d.balance_ton, t0 = Date.now();
        clearInterval(viewTimer);
        viewTimer = setInterval(async () => { if (Date.now() - t0 > 900000) return clearInterval(viewTimer); try { const x = await api('/api/apip/brief'); if (x.balance_ton > b0) { clearInterval(viewTimer); toast('депозит пополнен'); viewApi(); } } catch (_) {} }, 5000);
      } catch (e) { if (w) w.close(); toast(e.message); }
    };
  }
  if (AP.tab === 'dev') {
    $('wh-save').onclick = async () => {
      try { const r = await api('/api/apip/webhook', { method: 'POST', body: { url: $('wh-url').value.trim() } }); toast(r.secret ? 'адрес сохранён' : 'уведомления выключены'); viewApi(); } catch (e) { toast(e.message); }
    };
    if ($('wh-show')) {
      $('wh-show').onclick = () => { $('wh-sec').textContent = d.webhook.secret; };
      $('wh-copy').onclick = async () => { try { await navigator.clipboard.writeText(d.webhook.secret); toast('секрет скопирован'); } catch (_) { $('wh-sec').textContent = d.webhook.secret; toast('выделите и скопируйте вручную'); } };
      $('wh-rot').onclick = async () => { if (!confirm('сделать новый секрет? старый перестанет подходить к подписи сразу')) return; try { await api('/api/apip/webhook/secret', { method: 'POST' }); toast('новый секрет создан'); viewApi(); } catch (e) { toast(e.message); } };
      $('wh-test').onclick = async () => { try { const r = await api('/api/apip/webhook/test', { method: 'POST' }); toast(r.error ? 'не дошло: ' + r.error : 'дошло, ваш сервер ответил ' + r.code); viewApi(); } catch (e) { toast(e.message); } };
    }
    $('k-new').onclick = async () => {
      try {
        const r = await api('/api/apip/keys', { method: 'POST', body: { name: $('k-name').value.trim() } });
        openModal(`<h2 style="margin:0 0 8px">новый API-ключ</h2><p class="mut" style="margin:0;font-size:14px">скопируйте и сохраните — больше мы его не покажем.</p>
          <div class="keybox mono" id="nk">${esc(r.key)}</div><div class="rowx" style="gap:8px"><button class="btn2 acc" type="button" id="nk-c">скопировать</button><button class="btn2" type="button" id="nk-x">готово</button></div>`, { onClose: viewApi });
        $('nk-c').onclick = async () => { try { await navigator.clipboard.writeText(r.key); toast('ключ скопирован'); } catch (_) { toast('выделите ключ и скопируйте вручную'); } };
        $('nk-x').onclick = () => closeModal();
      } catch (e) { toast(e.message); }
    };
    V.querySelectorAll('[data-kr]').forEach(b => b.onclick = async () => {
      if (!confirm('отозвать ключ? запросы с ним сразу перестанут работать')) return;
      try { await api(`/api/apip/keys/${b.dataset.kr}/revoke`, { method: 'POST' }); toast('ключ отозван'); viewApi(); } catch (e) { toast(e.message); }
    });
  }
}

async function loadApiOrders() {
  const box = $('ao-list'); if (!box) return;
  let r;
  try { r = await api(`/api/apip/orders?f=${AP.f}&q=${encodeURIComponent(AP.q)}&page=${AP.page}`); } catch (e) { box.innerHTML = `<p class="mut">${esc(e.message)}</p>`; return; }
  if (!r.rows.length) { box.innerHTML = '<p class="mut" style="margin:0">заказов не найдено</p>'; return; }
  box.innerHTML = `<div class="tblw"><table class="tbl"><tr><th>№</th><th>когда</th><th>что</th><th>кому</th><th class="r">списано</th><th class="r hm">продали</th><th class="r hm">прибыль</th><th>статус</th></tr>
    ${r.rows.map(o => { const s = OST[o.internal] || ['wait', o.status];
      return `<tr><td>#${o.id}<br><span class="mut2 mono" style="font-size:11px">${esc(o.external_id)}</span></td><td>${dtm(o.created_at)}</td>
        <td>${o.type === 'stars' ? int(o.quantity) + ' ★' : 'premium ' + o.months + ' мес.'}</td><td>${esc(o.username)}</td>
        <td class="r">${tonf(o.price_ton)} TON${o.spent_rub != null ? `<br><span class="mut2" style="font-size:12px">≈ ${money(o.spent_rub)} ₽</span>` : ''}</td>
        <td class="r hm">${o.sale_price_rub != null ? money(o.sale_price_rub) + ' ₽' : '—'}</td>
        <td class="r hm" style="color:${(o.profit_rub || 0) >= 0 ? 'var(--ok)' : 'var(--bad)'}">${o.profit_rub != null ? money(o.profit_rub) + ' ₽' : '—'}</td>
        <td><span class="pill ${s[0]}" title="${esc(o.error || '')}">${s[1]}</span>${o.tx_hash ? `<br><a style="font-size:12px" href="https://tonviewer.com/transaction/${esc(o.tx_hash)}" target="_blank" rel="noopener">tonviewer</a>` : ''}${o.error && o.internal === 'failed' ? `<br><span class="mut2" style="font-size:12px">${esc(o.error)}</span>` : ''}</td></tr>`; }).join('')}</table></div>
    <div class="apager"><span class="mut2" style="font-size:13px">${r.page * r.per + 1}–${Math.min(r.found, (r.page + 1) * r.per)} из ${r.found}</span>
      <button class="btn2" type="button" id="ao-prev" ${r.page ? '' : 'disabled'}>‹</button><button class="btn2" type="button" id="ao-next" ${r.page + 1 < r.pages ? '' : 'disabled'}>›</button></div>`;
  $('ao-prev').onclick = () => { AP.page--; loadApiOrders(); };
  $('ao-next').onclick = () => { AP.page++; loadApiOrders(); };
}

init();
