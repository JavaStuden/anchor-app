"""Create an isolated customer and test script editing, redemption and rendering in Chrome."""

from browser_flow import sync_playwright, click, wait, root
import uuid

with sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path="C:/Program Files/Google/Chrome/Application/chrome.exe",
        headless=True,
    )
    page = browser.new_page(viewport={"width": 393, "height": 852}, locale="zh-CN")
    page.set_default_timeout(7000)
    page.on("pageerror", lambda e: print("JS error", e))
    page.goto("http://127.0.0.1:8765/")
    try:
        click(page, "注册新账号")
        for i, v in enumerate(
            ["tester" + uuid.uuid4().hex[:8], "本地测试", uuid.uuid4().hex]
        ):
            page.locator("input").nth(i).fill(v)
        click(page, "注册并登录")
        page.get_by_text("已同步账号和话术", exact=False).first.wait_for()
        click(page, "我的")
        page.get_by_text("算力卡兑换", exact=False).first.click()
        page.locator("input").first.fill("LAB-ONE-HOUR")
        click(page, "立即兑换")
        wait(page, "01:00:00")
        print("redeem ok")
        click(page, "‹")
        page.locator(".nav").get_by_text("直播", exact=False).first.click()
        click(page, "用别人的声音")
        click(page, "选用")
        wait(page, "要直播的内容")
        click(page, "要直播的内容")
        click(page, "新增话术")
        page.locator("input").first.fill("播报测试")
        page.locator("textarea").first.fill(
            "大家好，这里是智能体主播的本地语音播报测试。"
        )
        click(page, "保存话术")
        wait(page, "生成")
        click(page, "生成")
        wait(page, "已就绪")
        print("create and render ok")
        page.screenshot(path=root / ".local/library.png")
        click(page, "编辑")
        page.locator("textarea").first.fill("修改后的新内容，需要重新生成。")
        click(page, "保存话术")
        wait(page, "待生成")
        print("old audio invalidated")
        click(page, "‹")
        click(page, "自动互动")
        click(page, "添加问答")
        page.locator("input").last.fill("地址")
        page.locator("textarea").last.fill("请看商品详情")
        click(page, "保存互动设置")
        wait(page, "自动互动")
        print("settings saved")
    except Exception:
        print(page.locator("body").inner_text()[:700])
        page.screenshot(path=root / ".local/library-error.png")
        raise
    finally:
        page.request.post("http://127.0.0.1:8765/api/account/logout", data={})
        browser.close()
