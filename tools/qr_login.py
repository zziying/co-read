"""Headless QR login for weread: screenshot the QR, poll until scanned, save state."""
import asyncio, sys, time, json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "weread"))
from weread_fetch import _new_context, DEFAULT_STATE_PATH, SHELF_URL
from playwright.async_api import async_playwright

QR_PNG = "/tmp/weread_qr.png"
STATUS = "/tmp/weread_login_status.json"


def report(**kw):
    with open(STATUS, "w") as f:
        json.dump({"ts": time.strftime("%H:%M:%S"), **kw}, f, ensure_ascii=False)
    print(kw, flush=True)


async def main():
    async with async_playwright() as pw:
        ctx = await _new_context(pw, state_path=None, headless=True)
        page = await ctx.new_page()
        await page.goto("https://weread.qq.com/", wait_until="domcontentloaded")
        await asyncio.sleep(3)
        # 找登录按钮弹出二维码
        for sel in ["text=登录", ".navBar_link_Login", "button:has-text('登录')"]:
            try:
                await page.click(sel, timeout=5000)
                break
            except Exception:
                continue
        await asyncio.sleep(3)
        await page.screenshot(path=QR_PNG, full_page=False)
        report(stage="qr_ready", png=QR_PNG)

        deadline = time.time() + 600
        last_shot = time.time()
        while time.time() < deadline:
            content = await page.content()
            # 登录成功后弹窗消失/出现头像
            cookies = {c["name"] for c in await ctx.cookies()}
            if "wr_skey" in cookies and "wr_vid" in cookies:
                await ctx.storage_state(path=DEFAULT_STATE_PATH)
                report(stage="logged_in", saved=DEFAULT_STATE_PATH)
                # 验证书架
                try:
                    await page.goto(SHELF_URL, wait_until="domcontentloaded", timeout=20000)
                    await ctx.storage_state(path=DEFAULT_STATE_PATH)
                except Exception:
                    pass
                await ctx.close()
                return
            # QR过期时页面出现刷新遮罩，自动点掉
            try:
                refresh = page.locator("text=点击刷新")
                if await refresh.count() > 0 and await refresh.first.is_visible():
                    await refresh.first.click()
                    await asyncio.sleep(2)
                    await page.screenshot(path=QR_PNG, full_page=False)
                    last_shot = time.time()
                    report(stage="qr_renewed_after_expiry", png=QR_PNG)
            except Exception:
                pass
            if time.time() - last_shot > 20:  # 定期重截，保持图是新的
                await page.screenshot(path=QR_PNG, full_page=False)
                last_shot = time.time()
                report(stage="qr_refreshed", png=QR_PNG)
            await asyncio.sleep(2)
        report(stage="timeout")
        await ctx.close()


asyncio.run(main())
