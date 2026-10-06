import asyncio, sys
from playwright.async_api import async_playwright
bot = sys.argv[1]
async def main():
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context("/data/profile", headless=True, viewport={"width": 1100, "height": 900}, locale="ru-RU", args=["--no-sandbox"])
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://web.telegram.org/k/"); await asyncio.sleep(6)
        await page.locator("input.input-search-input").first.click(); await page.keyboard.type("@" + bot); await asyncio.sleep(3)
        await page.locator(".search-group a.chatlist-chat, .search-group-contacts a, .search-super-content-chats a").first.click(); await asyncio.sleep(4)
        link = page.locator("a.reply-markup-button").filter(has_text="Оплатить").last
        href = await link.get_attribute("href", timeout=10000); print("HREF", href)
        ext = await ctx.new_page()
        async def onr(r):
            if "cbrpay" in r.url or "nspk" in r.url and "static" not in r.url and "woff" not in r.url:
                try: print("RESP", r.status, r.url[:110], (await r.text())[:500].replace("\n", " "))
                except Exception: pass
        ext.on("response", lambda r: asyncio.ensure_future(onr(r)))
        await ext.goto(href, timeout=30000); await asyncio.sleep(7)
        print("URL", ext.url); print((await ext.inner_text("body"))[:1500]); await ext.screenshot(path=f"/data/peek_{bot}.png")
        await ctx.close()
asyncio.run(main())
