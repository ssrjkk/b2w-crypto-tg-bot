"""Exercise the public editorial demo at its GitHub Pages subpath, without external calls."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import os

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass


def check(browser, url, width):
    context = browser.new_context(viewport={"width": width, "height": 900})
    requested_external = []
    page = context.new_page()
    page_errors = []

    def route(r):
        if r.request.url.startswith(url):
            return r.continue_()
        requested_external.append(r.request.url)
        return r.abort()

    context.route("**/*", route)
    page.on("pageerror", lambda error: page_errors.append(str(error)))
    response = page.goto(url)
    assert response.status == 200
    headline = page.get_by_role("heading", level=1)
    expect(headline).to_contain_text("Рынок шумит.")
    expect(page.get_by_role("img", name="B2W", exact=True)).to_be_visible()
    assert page.locator(".b2w-mark").evaluate("(img) => img.complete && img.naturalWidth > 0")
    assert page.evaluate("document.fonts.ready.then(()=>document.fonts.check('650 30px Literata'))")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if target := os.getenv("B2W_TEST_SCREENSHOTS"):
        Path(target).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=Path(target) / f"b2w-site-{width}.png", full_page=True)
    page.keyboard.press("Tab")
    expect(page.get_by_role("link", name="К содержанию")).to_be_focused()
    page.get_by_role("link", name="Проверить сигнал").click()
    slider = page.get_by_role("slider", name="Порог, USD", exact=False)
    expect(slider).to_be_focused()
    expect(page.locator("#signal-result")).to_have_text("Порог пересечён")
    slider.press("End")
    expect(page.locator("#signal-result")).to_have_text("Порог не достигнут")
    expect(page.locator("#crossing")).to_have_attribute("visibility", "hidden")
    slider.press("Home")
    expect(page.locator("#signal-result")).to_contain_text("Цена уже")
    slider.evaluate("(el) => { el.value = 67520; el.dispatchEvent(new Event('input')); }")
    expect(page.locator("#signal-result")).to_have_text("Порог пересечён")
    expect(page.locator("#crossing")).to_have_attribute("visibility", "visible")
    slider.press("ArrowRight")
    expect(page.locator("#signal-result")).to_have_text("Порог не достигнут")
    page.get_by_role("radio", name="Больше BTC").check()
    expect(page.locator("#mix-result")).to_have_text("BTC 70% · ETH 30%")
    page.get_by_role("radio", name="Больше ETH").check()
    expect(page.locator("#mix-result")).to_have_text("BTC 35% · ETH 65%")
    page.get_by_role("radio", name="55 / 45").check()
    expect(page.locator("#mix-result")).to_have_text("BTC 55% · ETH 45%")
    assert not requested_external, requested_external
    assert not page_errors, page_errors
    context.close()


def main():
    with TemporaryDirectory() as public:
        (Path(public) / "b2w-crypto-tg-bot").symlink_to(ROOT / "docs", target_is_directory=True)
        handler = partial(QuietHandler, directory=public)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            url = f"http://127.0.0.1:{server.server_port}/b2w-crypto-tg-bot/"
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(
                        executable_path=os.getenv("B2W_TEST_CHROMIUM") or None,
                        args=["--no-sandbox", "--disable-dev-shm-usage"],
                    )
                    for width in (320, 390, 768, 1440):
                        check(browser, url, width)
                    no_js = browser.new_context(java_script_enabled=False)
                    page = no_js.new_page()
                    page.goto(url)
                    expect(page.get_by_role("heading", level=1)).to_contain_text("Рынок шумит.")
                    expect(page.get_by_role("slider")).to_be_disabled()
                    expect(
                        page.get_by_text("Без JavaScript показан исходный пример.")
                    ).to_be_visible()
                    browser.close()
            finally:
                server.shutdown()
                thread.join(timeout=5)
    print(
        "Pages: 320/390/768/1440px, keyboard, threshold boundary, portfolio, no JS / no external calls"
    )


if __name__ == "__main__":
    main()
