import asyncio, sys
from playwright.async_api import async_playwright
bot, steps = sys.argv[1], sys.argv[2:]
async def last(page):
    if not await page.locator(".bubbles-inner").count():
        await page.locator("a.chatlist-chat").first.click(); await asyncio.sleep(3)
    t = await page.locator(".bubbles-inner").last.inner_text()
    btns = await page.locator(".reply-markup-button").all_inner_texts()
    return t[-700:] + "\nBTN: " + " || ".join(b.strip() for b in btns[-12:])
async def main():
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context("/data/profile", headless=True,
            viewport={"width": 1100, "height": 900}, locale="ru-RU", args=["--no-sandbox"])
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://web.telegram.org/k/")
        await asyncio.sleep(6)
        import os
        if os.environ.get("TITLE"):
            await page.locator("a.chatlist-chat").filter(has_text=os.environ["TITLE"]).first.click()
            await asyncio.sleep(4)
        else:
          await page.locator("input.input-search-input").first.click()
          await page.keyboard.type("@" + bot)
          await asyncio.sleep(3)
          await page.locator(".search-group a.chatlist-chat, .search-group-contacts a, .search-super-content-chats a").first.click()
          await asyncio.sleep(4)
        st = [e for e in await page.get_by_text("START", exact=True).all() if await e.is_visible()]
        if st: await st[0].click(); await asyncio.sleep(4)
        for i, s in enumerate(steps):
            if s.startswith("say:"):
                await page.locator("div.input-message-input").first.click(force=True)
                await page.keyboard.type(s[4:]); await page.keyboard.press("Enter")
            else:
                await page.locator(".reply-markup-button, .reply-keyboard-button").filter(has_text=(__import__("re").compile(s[3:]) if s.startswith("re:") else s)).last.click(timeout=8000)
            await asyncio.sleep(4)
            print(f"--- step {i} [{s}]\n{await last(page)}")
            await page.screenshot(path=f"/data/{bot}_{i}.png")
        await ctx.close()
asyncio.run(main())
