"""проверка: тексты кнопок с data-fit не переносятся и не вылезают, на узких и широких экранах. только чтение (спин не жмем)"""
import asyncio, urllib.parse, json
from playwright.async_api import async_playwright
init = open('/data/qa/initdata.txt').read().split('\n')[0]
TG = 'https://grace.richvpn.fun/#tgWebAppData=' + urllib.parse.quote(init) + '&tgWebAppVersion=8.0&tgWebAppPlatform=android'
STATES = {
  'wait': dict(free=False, free_in=86340, bonus=0, lock=None, sub=True, has_username=True),
  'wait5m': dict(free=False, free_in=300, bonus=0, lock=None, sub=True, has_username=True),
  'free': dict(free=True, bonus=0, lock=None, sub=True, has_username=True),
  'bonus': dict(free=False, free_in=3700, bonus=2, lock=None, sub=True, has_username=True),
  'lock': dict(free=True, bonus=0, lock={'pct': 7}, sub=True, has_username=True),
  'nosub': dict(free=True, bonus=0, lock=None, sub=False, has_username=True),
  'noname': dict(free=True, bonus=0, lock=None, sub=True, has_username=False),
}
CHECK = """() => { const bad = []; document.querySelectorAll('#app [data-fit]').forEach(el => {
  if (!el.offsetParent) return;
  const cs = getComputedStyle(el), fs = parseFloat(cs.fontSize), r = el.getBoundingClientRect();
  const box = (el.closest('[data-fit-box]') || el.parentNode).getBoundingClientRect();
  const txt = el.textContent.trim();
  if (r.height > fs * 1.6) bad.push('перенос: ' + txt);
  if (el.scrollWidth > el.clientWidth + 1 && el.clientWidth) bad.push('обрезан: ' + txt);
  if (r.left < box.left - 0.5 || r.right > box.right + 0.5) bad.push('вылез из кнопки: ' + txt + ' ' + Math.round(r.right - box.right));
  if (r.right > innerWidth + 0.5) bad.push('за экраном: ' + txt);
});
document.querySelectorAll('#app h1, #app h1 ~ *').forEach(el => { const r = el.getBoundingClientRect(); if (r.width && r.right > innerWidth + 0.5) bad.push('шапка за экраном: ' + el.textContent.trim().slice(0, 30)); });
if (document.documentElement.scrollWidth > innerWidth + 1) bad.push('горизонтальная прокрутка');
return bad; }"""
FONTS = """() => [...document.querySelectorAll('#app [data-fit]')].filter(e => e.offsetParent).map(e => e.textContent.trim().slice(0, 34) + ' = ' + parseFloat(getComputedStyle(e).fontSize).toFixed(1))"""
async def main():
    errs, fails = [], 0
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--no-sandbox'])
        for w in (320, 360, 390, 430):
            cur = {}
            async def rl(route):
                r = await route.fetch(); d = await r.json(); d.update(cur)
                await route.fulfill(response=r, body=json.dumps(d))
            page = await (await b.new_context(viewport={'width': w, 'height': 800}, device_scale_factor=2)).new_page()
            page.on('pageerror', lambda e: errs.append(str(e)))
            await page.route('**/api/roulette', rl)
            await page.goto(TG); await page.wait_for_timeout(3500)
            for scr in ('Main', 'Referrals'):
                await page.evaluate(f"App.go('{scr}')"); await page.wait_for_timeout(900)
                bad = await page.evaluate(CHECK); fails += len(bad)
                print(w, scr, 'ok' if not bad else bad, '|', await page.evaluate(FONTS))
                if w in (320, 360): await page.screenshot(path=f'/data/qa/fit_{scr}_{w}.png')
            for name, stt in STATES.items():
                cur.clear(); cur.update(stt)
                await page.evaluate("App.snaps = {}; App.go('Main')"); await page.wait_for_timeout(400)
                await page.evaluate("App.go('Roulette')"); await page.wait_for_timeout(1300)
                bad = await page.evaluate(CHECK); fails += len(bad)
                print(w, 'рулетка', name, 'ok' if not bad else bad, '|', await page.evaluate(FONTS))
                if w in (320, 360): await page.screenshot(path=f'/data/qa/fit_r_{name}_{w}.png')
            await page.close()
        await b.close()
    print('ошибки js:', errs or 'нет', '| провалов:', fails)
asyncio.run(main())
