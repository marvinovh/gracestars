# одноразовый вход в telegram web по qr; профиль сохраняется в /data/profile
import asyncio, sys
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            "/data/profile", headless=True, viewport={"width": 1000, "height": 800},
            locale="ru-RU", args=["--no-sandbox"])
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://web.telegram.org/k/")
        for i in range(120):
            await asyncio.sleep(2)
            if await page.locator("a.chatlist-chat").count():
                print("LOGGED_IN", flush=True); break
            await page.screenshot(path="/data/qr.png")
            print("wait", i, flush=True)
        else:
            print("TIMEOUT"); sys.exit(1)
        await page.screenshot(path="/data/after.png")
        await ctx.close()
asyncio.run(main())
