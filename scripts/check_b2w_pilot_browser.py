"""Optional Chromium acceptance with the real local API and no external services."""

import base64
import csv
import hashlib
import hmac
import json
import os
import socket
import tempfile
import threading
import time
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode
import uvicorn
from playwright.sync_api import sync_playwright, expect
from app.pilot.server import Config, create_app
from app.pilot.store import Store

token = "999999:browser-test-only"
secret = "offline-browser-test-secret-only-abcdefghijklmnopqrstuvwxyz"
fixture_dir = tempfile.TemporaryDirectory(prefix="b2w-pilot-smoke-")
db = str(Path(fixture_dir.name) / "pilot.db")
sock = socket.socket()
sock.bind(("127.0.0.1", 0))
port = sock.getsockname()[1]
base = f"http://127.0.0.1:{port}"
cfg = Config(True, db, token, secret, frozenset({101, 202}))
server = uvicorn.Server(
    uvicorn.Config(
        create_app(cfg), host="127.0.0.1", port=port, log_level="error", access_log=False
    )
)
thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
thread.start()
for _ in range(100):
    if server.started:
        break
    time.sleep(0.05)
assert server.started


def fixture(uid, start_param=None):
    data = {"auth_date": str(int(time.time())), "user": json.dumps({"id": uid})}
    if start_param:
        data["start_param"] = start_param
    lines = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    key = hmac.digest(b"WebAppData", token.encode(), "sha256")
    data["hash"] = hmac.new(key, lines.encode(), hashlib.sha256).hexdigest()
    return urlencode(data)


try:
    stamp = int(time.time()) - 20
    store = Store(db)
    store.ingest_quote("BTC", Decimal("94"), stamp - 900, stamp - 900)
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv("B2W_TEST_CHROMIUM") or None,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
            headless=True,
        )
        guest = browser.new_context(viewport={"width": 320, "height": 700})
        guest.route(
            "**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort()
        )
        guest_page = guest.new_page()
        guest_page.goto(base + "/mini-app/?view=journal")
        expect(guest_page.get_by_role("heading", name="Публичное демо")).to_be_visible()
        expect(guest_page.get_by_role("link", name="Открыть сайт B2W")).to_be_visible()
        expect(guest_page.locator("#operations-panel")).not_to_be_visible()
        assert guest_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        guest.close()

        denied = browser.new_context(viewport={"width": 320, "height": 700})
        denied.add_init_script(
            "window.Telegram={WebApp:{ready(){},initData:" + json.dumps(fixture(303)) + "}};"
        )
        denied.route(
            "**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort()
        )
        denied_page = denied.new_page()
        denied_page.goto(base + "/mini-app/?view=portfolio")
        expect(denied_page.get_by_role("heading", name="Доступ ограничен")).to_be_visible()
        expect(denied_page.get_by_role("button", name="Поставить алерт")).not_to_be_visible()
        denied.close()

        offline = browser.new_context(viewport={"width": 390, "height": 700})
        offline.add_init_script(
            "window.Telegram={WebApp:{ready(){},initData:" + json.dumps(fixture(101)) + "}};"
        )
        offline.route(
            "**/*",
            lambda r: (
                r.continue_()
                if r.request.url.startswith(base + "/")
                and not r.request.url.endswith("/api/pilot/session")
                else r.abort()
            ),
        )
        offline_page = offline.new_page()
        offline_page.goto(base + "/mini-app/")
        expect(offline_page.get_by_role("heading", name="Не удалось открыть пилот")).to_be_visible()
        expect(offline_page.get_by_role("button", name="Повторить")).to_be_visible()
        offline.close()

        entry = browser.new_context(viewport={"width": 390, "height": 850})
        entry.add_init_script(
            "window.Telegram={WebApp:{ready(){},initData:" + json.dumps(fixture(101))
            + ",BackButton:{show(){window.backVisible=true},hide(){window.backVisible=false},"
            + "onClick(f){window.b2wBack=f}}}};document.addEventListener('DOMContentLoaded',()=>{"
            + "document.documentElement.style.setProperty('--tg-safe-area-inset-top','44px');"
            + "document.documentElement.style.setProperty('--tg-content-safe-area-inset-top','12px');});"
        )
        entry.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
        direct = entry.new_page()
        for tab, heading in (("market", "Рынок"), ("alerts", "Алерты"), ("portfolio", "Портфель")):
            direct.goto(base + "/mini-app/?view=" + tab)
            expect(direct.get_by_role("button", name=heading, exact=True)).to_have_attribute("aria-current", "page")
        direct.goto(base + "/mini-app/?view=journal")
        expect(direct.locator("#portfolio-view")).to_be_visible()
        expect(direct.locator("#operations-panel > summary")).to_be_focused()
        expect(direct.locator("#operation-summary")).to_contain_text("За этот период записей нет.")
        assert direct.evaluate("window.backVisible") is True
        assert direct.locator(".masthead").evaluate("(x)=>parseFloat(getComputedStyle(x).paddingTop)") >= 56
        direct.evaluate("window.b2wBack()")
        expect(direct.locator("#market-view")).to_be_visible()
        assert direct.evaluate("window.backVisible") is False
        direct.goto(base + "/mini-app/?view=unknown")
        expect(direct.locator("#market-view")).to_be_visible()
        entry.close()

        for n, (width, uid) in enumerate([(390, 101), (1280, 202)]):
            ctx = browser.new_context(viewport={"width": width, "height": 850})
            ctx.add_init_script(
                "window.Telegram={WebApp:{ready(){},colorScheme:'dark',initData:"
                + json.dumps(fixture(uid))
                + ",onEvent(name,callback){if(name==='themeChanged')window.changeTheme=callback}}};"
            )

            def route(r):
                url = r.request.url
                if url.startswith(base + "/"):
                    return r.continue_()
                return r.abort()

            ctx.route("**/*", route)
            page = ctx.new_page()
            failures = []
            page.on("pageerror", lambda e: failures.append(str(e)))
            store.ingest_quote("BTC", Decimal("99"), stamp + n * 4, int(time.time()))
            store.ingest_quote("ETH", Decimal("3214"), stamp + n * 4, int(time.time()))
            page.goto(base + "/mini-app/")
            expect(page.get_by_role("heading", name="Рынок")).to_be_visible()
            expect(page.locator("#market-health")).to_contain_text("Свежие котировки:")
            expect(page.locator("html")).to_have_attribute("data-theme", "dark")
            assert page.locator("html").evaluate("(el)=>getComputedStyle(el).colorScheme") == "dark"
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.evaluate("() => {Telegram.WebApp.colorScheme='light';window.changeTheme()}")
            expect(page.locator("html")).to_have_attribute("data-theme", "light")

            expect(page.get_by_role("img", name="B2W", exact=True)).to_be_visible()
            assert page.locator(".b2w-mark").evaluate(
                "(img) => img.complete && img.naturalWidth > 0"
            )
            assert page.evaluate(
                "document.fonts.ready.then(()=>document.fonts.check('650 24px Literata'))"
            )
            if out := os.getenv("B2W_TEST_SCREENSHOTS"):
                target = Path(out)
                target.mkdir(parents=True, exist_ok=True)
                expect(
                    page.locator("#market-items article").last.locator("p.number")
                ).to_contain_text("214 USD")
                page.screenshot(path=target / f"b2w-mini-market-{width}.png", full_page=True)
            page.get_by_text("История цены за 24 ч", exact=True).first.click()
            expect(page.get_by_role("img", name="Наблюдения цены BTC за 24 часа")).to_be_visible()
            page.get_by_text("История цены за 24 ч", exact=True).last.click()
            expect(page.get_by_text("Пока мало наблюдений для графика.")).to_be_visible()
            expect(page.get_by_role("button", name="BTC в избранном")).to_be_visible()
            page.get_by_role("button", name="BTC в избранном").click()
            expect(page.get_by_role("button", name="BTC в избранном")).to_have_attribute(
                "aria-pressed", "true"
            )
            page.get_by_role("button", name="Поставить алерт").click()
            expect(page.get_by_label("Порог, USD")).to_be_focused()
            page.get_by_label("Порог, USD").fill("102")
            page.get_by_role("button", name="Создать алерт").click()
            expect(page.get_by_role("heading", name="BTC · выше 102 USD")).to_be_visible()
            page.get_by_role("button", name="Изменить", exact=True).click()
            page.get_by_label("Порог, USD").fill("100")
            page.get_by_role("button", name="Сохранить", exact=True).click()
            expect(page.get_by_text("BTC · выше 100 USD", exact=True)).to_be_visible()
            assert (
                store.ingest_quote("BTC", Decimal("101"), stamp + n * 4 + 1, int(time.time())) == 1
            )
            page.get_by_role("button", name="Рынок", exact=True).click()
            page.get_by_role("button", name="Алерты", exact=True).click()
            expect(page.get_by_text("Сработал", exact=True)).to_be_visible()
            page.get_by_text("История срабатываний", exact=True).click()
            expect(page.locator("details").get_by_text("101 USD", exact=False)).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.get_by_role("button", name="Портфель", exact=True).click()
            page.get_by_label("Количество").fill("2")
            page.get_by_label("Средняя цена, USD").fill("90")
            page.get_by_role("button", name="Сохранить запись").click()
            expect(page.locator("#total-value")).to_have_text("202 USD")
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="Скачать CSV").click()
            assert downloaded.value.suggested_filename == "b2w-portfolio.csv"
            assert downloaded.value.path().read_text().splitlines()[1] == "BTC,2,90,202,22"
            page.get_by_text("Журнал операций", exact=True).click()
            expect(page.locator("#operation-summary")).to_contain_text("За этот период записей нет.")
            today = page.get_by_label("Дата операции (UTC)").input_value()
            assert today == page.evaluate("new Date().toISOString().slice(0,10)")
            date_input = page.get_by_label("Дата операции (UTC)")
            date_input.fill("2099-12-31")
            assert date_input.evaluate("(input) => input.validity.rangeOverflow")
            date_input.fill(today)
            page.get_by_label("Объём записи").fill("-2")
            page.get_by_label("Цена единицы, USD").fill("100")
            page.get_by_role("button", name="Записать операцию").click()
            expect(page.locator("#notice")).to_have_text("Введите число больше нуля.")
            expect(page.get_by_text("Покупка · BTC", exact=True)).to_have_count(0)
            page.get_by_label("Объём записи").fill("2")
            page.get_by_role("button", name="Записать операцию").click()
            expect(page.get_by_text("Покупка · BTC", exact=True)).to_be_visible()
            page.get_by_label("Тип операции").select_option("sell")
            page.get_by_label("Объём записи").fill("1")
            page.get_by_label("Цена единицы, USD").fill("120")
            page.get_by_label("Комиссия операции, USD").fill("1")
            page.get_by_role("button", name="Записать операцию").click()
            expect(page.locator("#operation-summary")).to_contain_text("Результат продаж: 19.00 USD")
            with page.expect_download() as ledger:
                page.get_by_role("button", name="Скачать операции CSV").click()
            assert ledger.value.suggested_filename == "b2w-operations-30d.csv"
            with ledger.value.path().open(newline="", encoding="utf-8") as ledger_file:
                rows = list(csv.DictReader(ledger_file))
            assert len(rows) == 2
            sale_row = next(row for row in rows if row["side"] == "sell")
            assert (sale_row["day"], sale_row["fee"], sale_row["realized_usd"]) == (today, "1", "19.00")
            export_route = "**/api/pilot/operations.csv?days=30"
            page.route(export_route, lambda route: route.abort())
            page.get_by_role("button", name="Скачать операции CSV").click()
            expect(page.locator("#notice")).to_contain_text("Нет связи с сервисом или истекло время ожидания.")
            expect(page.locator("#operation-summary")).to_contain_text("19.00 USD")
            page.unroute(export_route)
            with page.expect_download() as retried:
                page.get_by_role("button", name="Скачать операции CSV").click()
            assert retried.value.path().read_bytes() == ledger.value.path().read_bytes()
            page.get_by_text("Карточка для пересылки", exact=True).click()
            toggle = page.get_by_label("Показать результат продаж в USD")
            expect(toggle).not_to_be_checked()
            expect(page.locator("#share-hint")).to_contain_text("Суммы скрыты")
            toggle.check()
            expect(page.locator("#share-hint")).to_contain_text("19.00 USD")
            canvas = page.locator("#share-preview")
            with_amount = canvas.evaluate("(c) => c.toDataURL()")
            # Hold the encoder callback to model toggling privacy during a download.
            canvas.evaluate("""c => {
              c.toBlob = cb => {
                window.releasePng = cb;
                HTMLCanvasElement.prototype.toBlob.call(c, b => { window.pendingPng = b; });
              };
            }""")
            page.evaluate("""() => {
              const click = HTMLAnchorElement.prototype.click;
              window.pngClicks = 0;
              HTMLAnchorElement.prototype.click = function() {
                if (this.download.endsWith('.png')) window.pngClicks++;
                return click.call(this);
              };
            }""")
            page.get_by_role("button", name="Скачать карточку PNG").click()
            page.wait_for_function("() => window.pendingPng instanceof Blob")
            toggle.uncheck()
            without_amount = canvas.evaluate("(c) => c.toDataURL()")
            assert with_amount != without_amount
            page.evaluate("window.releasePng(window.pendingPng)")
            assert page.evaluate("window.pngClicks") == 0
            canvas.evaluate("c => { delete c.toBlob; }")
            with page.expect_download() as card:
                page.get_by_role("button", name="Скачать карточку PNG").click()
            assert card.value.suggested_filename.endswith(".png")
            png = card.value.path().read_bytes()
            assert png.startswith(bytes.fromhex("89504e470d0a1a0a"))
            assert base64.b64encode(png).decode() == without_amount.split(",", 1)[1]
            if target := os.getenv("B2W_TEST_SCREENSHOTS"):
                Path(target).mkdir(parents=True, exist_ok=True)
                (Path(target) / "b2w-example-private-card.png").write_bytes(png)
                page.locator("#operations-panel").screenshot(
                    path=Path(target) / f"b2w-journal-{width}.png"
                )
            sale = page.locator("#operation-items li").filter(has_text="Продажа · BTC")
            sale.get_by_role("button", name="Отменить запись").click()
            sale.get_by_role("button", name="Подтвердить отмену").click()
            expect(page.locator("#operation-summary")).to_contain_text("Пока нет продаж.")
            expect(sale.get_by_text("Запись отменена.", exact=True)).to_be_visible()
            page.get_by_text("Журнал операций", exact=True).click()
            page.get_by_text("История изменений портфеля", exact=True).click()
            expect(page.get_by_text("BTC · Добавлена", exact=True)).to_be_visible()
            page.get_by_label("Количество").fill("3")
            page.get_by_label("Средняя цена, USD").fill("90")
            page.get_by_role("button", name="Сохранить запись").click()
            expect(page.get_by_text("BTC · Изменена", exact=True)).to_be_visible()
            page.get_by_role("button", name="Удалить запись").click()
            expect(page.get_by_text("BTC · Удалена", exact=True)).to_be_visible()
            with page.expect_download() as journal:
                page.get_by_role("button", name="Скачать историю CSV").click()
            assert journal.value.suggested_filename == "b2w-portfolio-history.csv"
            assert len(journal.value.path().read_text().splitlines()) == 4
            page.get_by_text("Активность за период", exact=True).click()
            expect(page.locator("#activity-total")).to_contain_text("Добавлено: 1 · Изменено: 1 · Удалено: 1")
            page.locator("#activity-days").select_option("30")
            with page.expect_download() as report:
                page.get_by_role("button", name="Скачать сводку CSV").click()
            assert report.value.suggested_filename == "b2w-portfolio-activity-30d.csv"
            assert report.value.path().read_text().splitlines()[1].endswith(",BTC,1,1,1")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.get_by_text("Импортировать CSV", exact=True).click()
            csv_input = page.get_by_label("CSV портфеля")
            csv_input.set_input_files(
                {
                    "name": "invalid.csv",
                    "mimeType": "text/csv",
                    "buffer": b"symbol,quantity,average_cost_usd\nBTC,4,90\nBTC,5,100\n",
                }
            )
            expect(page.locator("#notice")).to_contain_text("одна строка для BTC")
            expect(page.get_by_role("button", name="Подтвердить импорт")).to_be_hidden()
            expect(page.get_by_text("Ручных записей пока нет.")).to_be_visible()
            csv_input.set_input_files(
                {
                    "name": "b2w-portfolio.csv",
                    "mimeType": "text/csv",
                    "buffer": b"symbol,quantity,average_cost_usd\nBTC,4,90\n",
                }
            )
            expect(page.get_by_role("button", name="Подтвердить импорт")).to_be_visible()
            expect(page.get_by_text("Ручных записей пока нет.")).to_be_visible()
            page.get_by_role("button", name="Подтвердить импорт").click()
            expect(page.locator("#total-value")).to_have_text("404 USD")

            # Hold a GET snapshot across a newer position save.
            held = []
            portfolio_url = base + "/api/pilot/portfolio"

            def hold_old_portfolio(route):
                if route.request.method == "GET" and not held:
                    held.append(route)
                else:
                    route.continue_()

            page.route(portfolio_url, hold_old_portfolio)
            page.get_by_role("button", name="Рынок", exact=True).click()
            page.get_by_role("button", name="Портфель", exact=True).click()
            page.get_by_label("Количество").fill("5")
            page.get_by_label("Средняя цена, USD").fill("90")
            page.get_by_role("button", name="Сохранить запись").click()
            expect(page.locator("#total-value")).to_have_text("505 USD")
            assert len(held) == 1
            with page.expect_response(
                lambda r: r.url == portfolio_url and r.request.method == "GET"
            ) as older:
                held[0].fulfill(
                    json={
                        "items": [
                            {"symbol": "BTC", "quantity": "4", "average_cost": "90",
                             "price": "101", "value": "404", "pnl": "44", "stale": False}
                        ],
                        "total_value": "404",
                    }
                )
            older.value.finished()
            page.evaluate("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
            expect(page.locator("#total-value")).to_have_text("505 USD")
            expect(page.get_by_role("button", name="Портфель", exact=True)).to_be_enabled()
            page.unroute(portfolio_url, hold_old_portfolio)

            # Read-only export must not discard an in-flight portfolio refresh.
            held.clear()
            page.route(portfolio_url, hold_old_portfolio)
            page.get_by_role("button", name="Обновить портфель").click()
            with page.expect_download() as exported:
                page.get_by_role("button", name="Скачать CSV", exact=True).click()
            assert exported.value.suggested_filename == "b2w-portfolio.csv"
            assert len(held) == 1
            with page.expect_response(
                lambda r: r.url == portfolio_url and r.request.method == "GET"
            ) as newer:
                held[0].fulfill(
                    json={
                        "items": [
                            {"symbol": "BTC", "quantity": "5", "average_cost": "90",
                             "price": "103", "value": "515", "pnl": "65", "stale": False}
                        ],
                        "total_value": "515",
                    }
                )
            newer.value.finished()
            expect(page.locator("#total-value")).to_have_text("515 USD")
            expect(page.locator("#portfolio-loaded")).to_contain_text("Получено:")
            page.unroute(portfolio_url, hold_old_portfolio)

            def unavailable_portfolio(route):
                route.abort()

            page.route(portfolio_url, unavailable_portfolio)
            page.get_by_role("button", name="Обновить портфель").click()
            expect(page.locator("#portfolio-note")).to_contain_text("может быть неактуальной")
            expect(page.locator("#total-value")).to_have_text("515 USD")
            page.unroute(portfolio_url, unavailable_portfolio)
            page.get_by_role("button", name="Обновить портфель").click()
            expect(page.locator("#total-value")).to_have_text("505 USD")

            csv_url = base + "/api/pilot/portfolio.csv"
            page.route(csv_url, lambda route: route.fulfill(json={"unexpected": True}))
            page.get_by_role("button", name="Скачать CSV", exact=True).click()
            expect(page.locator("#notice")).to_contain_text("неожиданный формат файла")
            page.unroute(csv_url)
            page.get_by_role("button", name="Алерты", exact=True).click()
            page.get_by_role("button", name="Обновить алерты").click()
            expect(page.get_by_text("Сработал", exact=True)).to_be_visible()
            page.get_by_role("button", name="Портфель", exact=True).click()
            expect(page.locator("#total-value")).to_have_text("505 USD")
            assert not failures, failures
            if out := os.getenv("B2W_TEST_SCREENSHOTS"):
                target = Path(out)
                target.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=target / f"b2w-pilot-{width}.png", full_page=True)
            print(
                width,
                "px: local API + signed fixture + quote chart + alerts + portfolio CSV export/import and journal",
                flush=True,
            )
            with page.expect_response(
                lambda r: r.url.endswith("/api/pilot/session") and r.request.method == "DELETE"
            ) as logout:
                page.get_by_role("button", name="Завершить сессию").click()
            assert logout.value.status == 200
            expect(page.get_by_role("heading", name="Сессия завершена")).to_be_visible()
            expect(page.locator("#pilot")).to_be_hidden()
            assert page.locator("#position-items").count() == 1
            expect(page.locator("#position-items")).to_be_empty()
            expect(page.locator("#portfolio-loaded")).to_be_empty()
            expect(page.locator("#operation-items")).to_be_empty()
            expect(page.locator("#share-hint")).to_be_empty()
            expect(page.locator("#operation-summary")).to_be_empty()
            page.get_by_role("button", name="Повторить").click()
            expect(page.get_by_role("heading", name="Рынок")).to_be_visible()
            logout_url = base + "/api/pilot/session"

            def failed_logout(route):
                if route.request.method == "DELETE":
                    route.abort()
                else:
                    route.continue_()

            page.route(logout_url, failed_logout)
            page.get_by_role("button", name="Завершить сессию").click()
            expect(page.get_by_role("heading", name="Локальная сессия закрыта")).to_be_visible()
            expect(page.locator("#gate-text")).to_contain_text("Серверный отзыв не подтверждён")
            expect(page.locator("#pilot")).to_be_hidden()
            expect(page.locator("#market-items")).to_be_empty()
            expect(page.locator("#position-items")).to_be_empty()
            page.unroute(logout_url, failed_logout)
            assert not failures, failures
            ctx.close()
            alert_id = store.alerts(uid)[0]["id"]
            linked = browser.new_context(viewport={"width": width, "height": 850})
            linked.add_init_script(
                "window.Telegram={WebApp:{ready(){},initData:"
                + json.dumps(fixture(uid, f"alert_{alert_id}"))
                + "}};"
            )
            linked.route("**/*", route)
            opened = linked.new_page()
            opened.goto(base + "/mini-app/?view=journal")
            expect(opened.locator(f"#alert-{alert_id}")).to_be_focused()
            linked.close()
        # Separate account/session fixture for an actual post-commit response loss.
        recovery = browser.new_context(viewport={"width": 390, "height": 850})
        recovery.add_init_script(
            "window.Telegram={WebApp:{ready(){},initData:" + json.dumps(fixture(202)) + "}};"
        )
        recovery.route(
            "**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort()
        )
        page = recovery.new_page()
        page.goto(base + "/mini-app/?view=journal")
        expect(page.locator("#operations-panel")).to_be_visible()
        operations_url = base + "/api/pilot/operations"
        committed = []

        def lose_receipt(route):
            if route.request.method == "POST":
                response = route.fetch()
                assert response.status == 201
                committed.append(response.json()["id"])
                route.abort()
            else:
                route.continue_()

        page.route(operations_url, lose_receipt)
        page.get_by_label("Объём записи").fill("0.125")
        page.get_by_label("Цена единицы, USD").fill("111")
        page.get_by_role("button", name="Записать операцию").click()
        expect(page.locator("#notice")).to_contain_text("Нет связи")
        assert len(committed) == 1
        key = page.evaluate("sessionStorage.getItem('b2w-pilot-pending-operation-v1')")
        assert key and store.operation_attempt(202, key) == committed[0]
        page.unroute(operations_url, lose_receipt)
        page.reload()
        expect(page.locator("#operation-recovery")).to_be_visible()
        page.get_by_role("button", name="Проверить сохранение").click()
        expect(page.locator("#operation-recovery")).to_be_hidden()
        assert page.evaluate("sessionStorage.getItem('b2w-pilot-pending-operation-v1')") is None
        # The same values can now intentionally be recorded as a distinct operation.
        page.get_by_label("Объём записи").fill("0.125")
        page.get_by_label("Цена единицы, USD").fill("111")
        page.get_by_role("button", name="Записать операцию").click()
        expect(page.locator("#notice")).to_have_text("Операция записана.")
        rows = page.locator("#operation-items li").filter(has_text="0.125 × 111 USD")
        expect(rows).to_have_count(2)
        recovery.close()
        browser.close()
finally:
    server.should_exit = True
    thread.join(timeout=8)
    fixture_dir.cleanup()
