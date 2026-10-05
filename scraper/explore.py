import asyncio, sys
from playwright.async_api import async_playwright
bots = sys.argv[1:]
async def main():
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context("/data/profile", headless=True,
            viewport={"width": 1100, "height": 900}, locale="ru-RU", args=["--no-sandbox"])
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        for b in bots:
            await page.goto(f"https://web.telegram.org/k/#@{b}")
            await asyncio.sleep(6)
            st = page.get_by_text("START", exact=True)
            vis = [e for e in await st.all() if await e.is_visible()]
            if vis:
                await vis[0].click(timeout=5000)
            else:
                await page.keyboard.press("Escape")
                await page.locator("div.input-message-input[contenteditable]").first.click(force=True)
                await page.keyboard.type("/start"); await page.keyboard.press("Enter")
            await asyncio.sleep(5)
            await page.locator("a.chatlist-chat").first.click()
            await asyncio.sleep(3)
            await page.screenshot(path=f"/data/{b}.png")
            txt = await page.locator(".scrollable > .bubbles-inner").inner_text(timeout=8000)
            print("=====", b); print(txt[-1500:])
            btns = await page.locator("div.reply-markup button, .reply-keyboard button").all_inner_texts()
            print("BUTTONS:", btns)
        await ctx.close()
asyncio.run(main())
