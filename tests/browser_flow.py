from playwright.sync_api import sync_playwright
from pathlib import Path
import time

root = Path(__file__).resolve().parents[1]


def click(page, name):
    page.get_by_text(name, exact=True).first.click(timeout=5000)


def wait(page, name):
    page.get_by_text(name, exact=True).first.wait_for(timeout=10000)


def login(browser):
    context = browser.new_context(
        viewport={"width": 393, "height": 852}, locale="zh-CN"
    )
    page = context.new_page()
    page.set_default_timeout(6500)
    page.on(
        "request",
        lambda r: (
            print(r.method, r.url.split("/api/")[-1][:60])
            if "/remote/" in r.url
            else None
        ),
    )
    page.on("pageerror", lambda e: print("JS ERROR", e))
    page.on(
        "response",
        lambda r: (
            print("HTTP", r.status, r.url.split("?")[0])
            if r.status >= 400 and "account/me" not in r.url
            else None
        ),
    )
    page.add_init_script(
        """window.players=[];const Player=window.Audio;window.Audio=function(...args){const p=new Player(...args);window.players.push(p);return p}"""
    )
    page.goto("http://127.0.0.1:8765/")
    page.locator("input").nth(0).fill("studio")
    page.locator("input").nth(1).fill("studio-demo-01")
    click(page, "登录")
    wait(page, "用哪台设备")
    page.get_by_text("已同步账号和话术", exact=False).first.wait_for()
    return page


def until(a, expr, timeout=9000):
    start = time.monotonic()
    while not a.evaluate(expr):
        if time.monotonic() - start > timeout / 1000:
            raise AssertionError(expr)
        a.wait_for_timeout(50)


def run():
    with sync_playwright() as p:
        b = p.chromium.launch(
            executable_path="C:/Program Files/Google/Chrome/Application/chrome.exe",
            headless=True,
            args=["--autoplay-policy=no-user-gesture-required"],
        )
        a = login(b)
        control = None
        try:
            a.screenshot(path=root / ".local/home.png")
            click(a, "用哪台设备")
            click(a, "启用发声端")
            a.locator(".digits").wait_for()
            code = a.locator(".digits").inner_text()
            click(a, "‹")
            control = login(b)
            click(control, "用哪台设备")
            control.locator("input").first.fill(code)
            click(control, "连接发声端")
            wait(control, "开始播报")
            click(control, "开始播报")
            until(a, "players[0]?.currentTime>0.4")
            print("speaker plays main")
            assert control.evaluate("players.length") == 0
            click(control, "评论")
            until(
                a,
                "players[1]?.currentTime>0.1 && !players[1].paused && players[0].paused",
            )
            start = a.evaluate("players[0].currentTime")
            print("answer inserted at", start)
            until(a, "players[1].ended && !players[0].paused", timeout=14000)
            end = a.evaluate("players[0].currentTime")
            assert start <= end < start + 0.6
            print("main resumed at", end)
            click(control, "暂停主话术")
            until(a, "players[0].paused")
            wait(control, "继续播报")
            click(control, "关注")
            until(a, "!players[1].paused")
            until(a, "players[1].ended")
            assert a.evaluate("players[0].paused")
            print("paused interaction ok")
            click(control, "继续播报")
            until(a, "!players[0].paused")
            original = a.evaluate("players[0].currentSrc")
            click(control, "要直播的内容")
            control.locator(".sheet").filter(has_text="茶具介绍").get_by_text(
                "切播", exact=True
            ).click()
            wait(control, "用哪台设备")
            until(
                a,
                "players[0].currentSrc!="
                + repr(original)
                + " && !players[0].paused && players[0].currentTime>0.1",
            )
            click(control, "要直播的内容")
            control.locator(".sheet").filter(has_text="春日茶会").get_by_text(
                "切播", exact=True
            ).click()
            until(
                a,
                "players[0].currentSrc=="
                + repr(original)
                + " && !players[0].paused && players[0].currentTime>0.1",
            )
            print("controller switched both scripts")
            click(control, "结束直播")
            until(a, "players[0].paused && players[1].paused")
            wait(control, "开始播报")
            print("remote stop ok")
            click(control, "只开启互动")
            wait(control, "仅互动")
            click(control, "进场")
            until(a, "!players[1].paused && players[0].paused")
            until(a, "players[1].ended && players[0].paused")
            print("monitor-only welcome ok")
            click(control, "结束直播")
            wait(control, "只开启互动")
            click(a, "用哪台设备")
            click(a, "结束并断开发声端")
            wait(a, "启用发声端")
            print("release ok")
        except Exception:
            for n, page in enumerate([a, control]):
                if page:
                    print(page.locator("body").inner_text()[:650])
                    page.screenshot(path=root / f".local/error{n}.png")
            raise
        finally:
            for page in [a, control]:
                if page:
                    page.request.post(
                        "http://127.0.0.1:8765/api/account/logout", data={}
                    )
            b.close()


if __name__ == "__main__":
    run()
