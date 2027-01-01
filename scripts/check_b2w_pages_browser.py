"""Exercise the public editorial demo at its GitHub Pages subpath, without external calls."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import base64
import json
import shutil
import xml.etree.ElementTree as ET
import os
from datetime import UTC, datetime

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass


def check(browser, url, width):
    context = browser.new_context(viewport={"width": width, "height": 900})
    requested_external = []
    context.add_init_script("""
        window.walletCalls=[];
        window.walletChain='0x2105';
        window.walletAccount='0x'+'a'.repeat(40);
        window.walletListeners={};
        window.ethereum={
          on(event,callback){walletListeners[event]=callback},
          removeListener(event){delete walletListeners[event]},
          async request({method,params}){
            walletCalls.push(method);
            if(method==='eth_chainId')return walletChain;
            if(method==='eth_requestAccounts'){
              walletListeners.accountsChanged?.([walletAccount]);
              return [walletAccount];
            }
            if(method==='eth_accounts')return [walletAccount];
            if(method==='eth_getBalance'){
              if(params[0]!==walletAccount||params[1]!=='latest')throw Error('bad params');
              return '0xde0b6b3a7640000';
            }
            throw Error('unexpected method '+method);
          }
        };
    """)
    page = context.new_page()
    page.clock.install(time=datetime(2027, 1, 15, 8, 0, tzinfo=UTC))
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
    expect(headline).to_have_text("Обзор рынка")
    expect(page.locator("#local-portfolio .lead")).to_contain_text("Регистрация не нужна")
    expect(page.locator(".alert-guide")).to_contain_text("открытой вкладке")
    expect(page.get_by_role("link", name="К свежим котировкам")).to_have_attribute("href", "#market")
    expect(page.get_by_role("link", name="Добавить позиции")).to_have_attribute(
        "href", "#local-portfolio"
    )
    for slogan in ("Рынок шумит", "Меньше шума", "Свои цифры отдельно от шума"):
        assert slogan not in page.locator("main").inner_text()

    expect(page.get_by_role("img", name="B2W", exact=True)).to_be_visible()
    assert page.locator(".b2w-mark").evaluate("(img) => img.complete && img.naturalWidth > 0")
    assert headline.evaluate("el => getComputedStyle(el).fontFamily.startsWith('Geologica')")
    assert page.evaluate(
        "document.fonts.load('800 30px Geologica', 'Цены BTC').then(faces => faces.length === 2)"
    )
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
    expect(page.locator("#coins button")).to_have_count(8)
    expect(page.locator("#pair")).to_have_text("Bitcoin")
    expect(page.locator("#asof")).to_contain_text("UTC")
    page.locator("#versus").select_option("ETH")
    expect(page.locator("#legend")).to_contain_text("ETH")
    page.locator("#scrub").press("Home")
    expect(page.locator("#readout")).to_contain_text("BTC +0,00%")
    expect(page.locator("#readout")).to_contain_text("ETH +0,00%")
    page.locator("#versus").select_option("")
    page.locator('[data-layout="list"]').click()
    expect(page.locator(".instruments .columns")).to_be_visible()
    page.locator('[data-layout="heat"]').click()
    expect(page.locator(".instruments .columns")).to_be_hidden()
    close = page.locator("#close").inner_text()
    page.locator("#timeline").press("Home")
    expect(page.locator("#timeline")).to_have_value("1")
    expect(page.locator("#close")).not_to_have_text(close)
    expect(page.locator("#delta")).to_contain_text("срез")
    page.locator("#playback").click()
    page.clock.run_for(400)
    page.locator("#playback").click()
    assert int(page.locator("#timeline").input_value()) > 1
    page.locator("#end-time").click()
    expect(page.locator("#close")).to_have_text(close)
    expect(page.locator("#timeline")).to_have_value("288")
    page.locator('[data-sym="SOL"]').click()
    expect(page.locator("#pair")).to_have_text("Solana")
    page.locator('[data-days="7"]').click()
    page.get_by_role("button", name="Свечи", exact=True).click()
    archive = page.locator("#scrub")
    archive.focus()
    archive.press("Home")
    expect(page.locator("#readout")).to_contain_text("Закр.")
    page.locator("#sort-archive").click()
    expect(page.locator('[data-sym="SOL"]')).to_have_attribute("aria-pressed", "true")
    page.locator("#pair-alert").click()
    expect(page.locator("#local-alert-asset")).to_have_value("solana")
    expect(page.locator("#quick")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#quick")).to_be_hidden()
    page.locator('[data-sym="BTC"]').click()
    page.locator("#pair-alert").click()
    expect(page.locator("#local-alert-asset")).to_have_value("bitcoin")
    page.locator("#quick [data-dismiss]").click()
    page.get_by_role("button", name="Линия", exact=True).click()
    page.locator('[data-days="1"]').click()
    expect(archive).to_have_attribute("max", "287")
    assert not requested_external, requested_external
    page.locator("#gallery summary").click()
    assert page.locator(".editorial-cutout").count() == 6
    for art in ("market", "history", "portfolio", "alerts", "workspace", "wallet"):
        asset = ROOT / "docs" / "assets" / "editorial" / f"{art}.svg"
        svg = ET.fromstring(asset.read_text(encoding="utf-8"))
        photo = svg.find(".//{http://www.w3.org/2000/svg}image")
        assert photo is not None, f"{art}: missing real archive photograph"
        prefix, encoded = photo.attrib["href"].split(",", 1)
        assert prefix == "data:image/jpeg;base64"
        raw = base64.b64decode(encoded, validate=True)
        assert raw.startswith(b"\xff\xd8") and raw.endswith(b"\xff\xd9")
        assert 1000 <= len(raw) <= 150_000
        graphic = page.locator(f'#gallery [data-art="{art}"] img')
        expect(graphic).to_be_visible()
        graphic.scroll_into_view_if_needed()
        expect(graphic).to_have_js_property("complete", True)
        assert graphic.evaluate("(img) => img.naturalWidth > 0")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if target := os.getenv("B2W_TEST_SCREENSHOTS"):
        page.screenshot(path=Path(target) / f"b2w-editorial-{width}.png", full_page=True)
    assert page.locator(".object-cutout").count() == 3
    for section in (".converter", "#workspace-title", "#pilot-title"):
        cutout = page.locator(f"{section} .object-cutout")
        cutout.scroll_into_view_if_needed()
        expect(cutout).to_be_visible()
        expect(cutout).to_have_js_property("complete", True)
        assert cutout.evaluate("(img) => img.naturalWidth > 0")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#market-refresh").scroll_into_view_if_needed()
    expect(page.locator("#market-rows tr")).to_have_count(8)
    page.get_by_label("Поиск актива").fill("solana")
    expect(page.locator("#market-rows tr")).to_have_count(1)
    page.get_by_role("button", name="SOL в избранном").click()
    page.get_by_label("Поиск актива").fill("")
    page.get_by_label("Только избранное").check()
    expect(page.locator("#market-rows tr")).to_have_count(1)
    page.get_by_label("Только избранное").uncheck()
    calls = []
    def quote_fixture(route):
        calls.append(route.request.url)
        observed_at = page.evaluate('Math.floor(Date.now()/1000)')
        if len(calls) == 2:
            route.fulfill(
                json={"ethereum": {"usd": 50, "last_updated_at": observed_at}},
                headers={"Access-Control-Allow-Origin": "*"},
            )
        elif len(calls) == 3:
            route.fulfill(
                status=429,
                json={"error": "rate limited"},
                headers={"Access-Control-Allow-Origin": "*", "Retry-After": "60"},
            )
        else:
            route.fulfill(
                json={
                    "bitcoin": {"usd": 100, "usd_24h_change": 2, "last_updated_at": observed_at},
                    "solana": {"usd": 20, "usd_24h_change": -1, "last_updated_at": observed_at - 600},
                },
                headers={"Access-Control-Allow-Origin": "*"},
            )

    context.route("https://api.coingecko.com/api/v3/simple/price?*", quote_fixture)
    page.get_by_role("button", name="Обновить котировки").click()
    expect(page.locator("#market-status")).to_contain_text("1 из 8")
    expect(page.locator("#market-rows tr").filter(has_text="Bitcoin")).to_contain_text("Свежая")
    expect(page.locator("#market-rows tr").filter(has_text="Solana")).to_contain_text("Устаревшая")
    btc = page.locator("#market-rows tr").filter(has_text="Bitcoin")
    sol = page.locator("#market-rows tr").filter(has_text="Solana")
    expect(btc.locator("td").nth(1)).to_have_text("+2%")
    expect(sol.locator("td").nth(1)).to_have_text("—")
    btc.get_by_role("button", name="Открыть график BTC").focus()
    page.evaluate("window.originalBtcRow=document.activeElement.closest('tr')")
    page.clock.fast_forward(16_000)
    assert page.evaluate("window.originalBtcRow === document.activeElement.closest('tr')")
    page.locator("#convert-asset").select_option("bitcoin")
    page.locator("#convert-amount").fill("2")
    expect(page.locator("#convert-result")).to_contain_text("200")
    page.locator("#local-asset").select_option("bitcoin")
    page.locator("#local-quantity").fill("2,0")
    page.locator("#local-cost").fill("80,00")
    page.get_by_role("button", name="Сохранить позицию").click()
    expect(page.locator("#local-total")).to_contain_text("200")
    expect(page.locator("#local-pnl")).to_contain_text("40")
    expect(page.locator("#local-basis")).to_contain_text("160")
    expect(page.locator("#local-return")).to_contain_text("25%")
    expect(page.locator("#allocation-data")).to_be_visible()
    expect(page.locator("#allocation-legend")).to_contain_text("100%")
    page.get_by_role("button", name="Редактировать BTC в портфеле").click()
    expect(page.locator("#local-quantity")).to_have_value("2.0")
    expect(page.locator("#local-cost")).to_have_value("80.00")
    expect(page.locator("#local-quantity")).to_be_focused()

    page.locator("#local-asset").select_option("solana")
    page.locator("#local-quantity").fill("1")
    page.locator("#local-cost").fill("10")
    page.get_by_role("button", name="Сохранить позицию").click()
    expect(page.locator("#local-total")).to_have_text("—")
    expect(page.locator("#local-pnl")).to_have_text("—")
    expect(page.locator("#local-basis")).to_contain_text("170")
    expect(page.locator("#local-return")).to_have_text("—")
    expect(page.locator("#allocation-data")).to_be_hidden()

    page.get_by_role("button", name="Удалить SOL из портфеля").click()
    expect(page.locator("#local-total")).to_contain_text("200")
    expect(page.locator("#allocation-data")).to_be_visible()
    page.locator("#convert-asset").select_option("solana")
    expect(page.locator("#convert-result")).to_contain_text("Нужна свежая котировка")
    assert len(calls) == 1
    page.get_by_role("button", name="Обновить котировки").click()
    expect(page.locator("#market-status")).to_contain_text("Лимит запросов")
    assert len(calls) == 1
    page.clock.fast_forward(31_000)
    page.get_by_role("button", name="Обновить котировки").click()
    expect(page.locator("#market-status")).to_contain_text("1 из 8")
    expect(page.locator("#market-rows tr").filter(has_text="Bitcoin")).to_contain_text("Устаревшая")
    expect(page.locator("#market-rows tr").filter(has_text="Ethereum")).to_contain_text("Свежая")
    expect(page.locator("#market-rows tr").filter(has_text="Bitcoin").locator("td").nth(1)).to_have_text("—")
    page.locator("#convert-asset").select_option("bitcoin")
    expect(page.locator("#convert-result")).to_contain_text("Нужна свежая котировка")
    page.clock.fast_forward(31_000)
    page.get_by_role("button", name="Обновить котировки").click()
    expect(page.locator("#market-status")).to_contain_text("Источник недоступен")
    expect(page.locator("#market-rows tr").filter(has_text="Ethereum")).to_contain_text("Устаревшая")
    page.clock.fast_forward(31_000)
    page.get_by_role("button", name="Обновить котировки").click()
    expect(page.locator("#market-status")).to_contain_text("Лимит запросов")
    assert len(calls) == 3
    page.reload()
    expect(page.get_by_role("button", name="SOL в избранном")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#local-portfolio-rows")).to_contain_text("BTC")
    expect(page.locator("#local-total")).to_have_text("—")
    expect(page.locator("#local-basis")).to_contain_text("160")
    expect(page.locator("#allocation-data")).to_be_hidden()
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Очистить портфель").click()
    expect(page.locator("#local-portfolio-rows")).to_contain_text("Добавь первую позицию")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert len(calls) == 3
    history_calls = []
    stamp = page.evaluate("Date.now()")

    def history_fixture(route):
        history_calls.append(route.request.url)
        route.fulfill(
            json={"prices": [[stamp - 3600000, 100], [stamp - 1800000, 90], [stamp, 110]]},
            headers={"Access-Control-Allow-Origin": "*"},
        )

    context.route("https://api.coingecko.com/api/v3/coins/*/market_chart?*", history_fixture)
    page.get_by_label("Актив графика").select_option("bitcoin")
    page.get_by_role("combobox", name="Период", exact=True).select_option("7")
    assert not history_calls
    page.get_by_role("button", name="Открыть график ETH").click()
    expect(page.locator("#history-asset")).to_have_value("ethereum")
    expect(page.locator("#history-asset")).to_be_focused()
    page.get_by_role("button", name="Открыть график BTC").click()
    expect(page.locator("#history-asset")).to_have_value("bitcoin")
    assert not history_calls
    page.get_by_role("button", name="Загрузить график").click()
    expect(page.locator("#history-data")).to_be_visible()
    expect(page.locator("#history-last")).to_contain_text("110")
    expect(page.locator("#history-change")).to_contain_text("+10")
    expect(page.locator("#history-chart-desc")).to_contain_text("3 наблюдений")
    point = page.get_by_role("slider", name="Точка на графике")
    expect(point).to_have_value("2")
    expect(page.locator("#history-point-value")).to_contain_text("110")
    point.focus()
    point.press("Home")
    expect(point).to_have_value("0")
    expect(page.locator("#history-point-value")).to_contain_text("100")
    point.press("ArrowRight")
    expect(point).to_have_value("1")
    expect(page.locator("#history-point-value")).to_contain_text("90")
    with page.expect_download() as history_export:
        page.get_by_role("button", name="Скачать историю CSV").click()
    assert history_export.value.suggested_filename == "b2w-bitcoin-7d.csv"
    lines = history_export.value.path().read_text().splitlines()
    assert lines[0] == "timestamp_utc,price_usd"
    assert [line.split(",")[1] for line in lines[1:]] == ["100", "90", "110"]
    assert all(line.split(",")[0].endswith("Z") for line in lines[1:])

    assert len(history_calls) == 1
    page.get_by_label("Актив графика").select_option("ethereum")
    expect(page.locator("#history-data")).to_be_hidden()
    page.get_by_role("button", name="Загрузить график").click()
    expect(page.locator("#history-status")).to_contain_text("Лимит запросов")
    assert len(history_calls) == 1
    page.get_by_label("Актив графика").select_option("bitcoin")
    expect(page.locator("#history-data")).to_be_visible()
    assert len(history_calls) == 1
    page.reload()
    alert_calls = []
    baseline_stamp = page.evaluate("Math.floor(Date.now() / 1000)")

    def alert_fixture(route):
        alert_calls.append(route.request.url)
        route.fulfill(
            json={"bitcoin": {"usd": 100 if len(alert_calls) == 1 else 110,
                              "last_updated_at": baseline_stamp + (len(alert_calls) - 1) * 31}},
            headers={"Access-Control-Allow-Origin": "*"},
        )

    context.route("https://api.coingecko.com/api/v3/simple/price?*", alert_fixture)
    page.locator("#local-alert-asset").select_option("bitcoin")
    page.locator("#local-alert-threshold").fill("105")
    page.get_by_role("button", name="Создать правило").click()
    expect(page.locator("#local-alert-rows")).to_contain_text("Ожидает наблюдения")
    assert not alert_calls
    page.get_by_role("button", name="Обновить котировки").click()
    expect(page.locator("#local-alert-rows")).to_contain_text("Ожидает пересечения")
    page.clock.fast_forward(31_000)
    page.get_by_role("button", name="Обновить котировки").click()
    expect(page.locator("#local-alert-rows")).to_contain_text("Сработало")
    expect(page.locator("#local-alert-rows")).to_contain_text("110")
    assert len(alert_calls) == 2
    page.reload()
    expect(page.locator("#local-alert-rows")).to_contain_text("Сработало")
    page.get_by_role("button", name="Повторить BTC выше 105", exact=False).click()
    expect(page.locator("#local-alert-rows")).to_contain_text("Ожидает наблюдения")
    page.get_by_role("button", name="Удалить правило BTC", exact=False).click()
    expect(page.locator("#local-alert-rows")).to_contain_text("Нет ценовых правил")
    assert len(alert_calls) == 2

    # Export/import must preserve exact manual amounts and never send data to a provider.
    page.locator("#local-asset").select_option("bitcoin")
    page.locator("#local-quantity").fill("0,125")
    page.locator("#local-cost").fill("80,50")
    page.get_by_role("button", name="Сохранить позицию").click()
    page.locator("#local-alert-threshold").fill("105")
    page.get_by_role("button", name="Создать правило").click()
    with page.expect_download() as backup:
        page.get_by_role("button", name="Скачать JSON").click()
    assert backup.value.suggested_filename == "b2w-workspace.json"
    payload = backup.value.path().read_bytes()
    state = json.loads(payload)
    assert state["version"] == 1
    assert state["favorites"] == ["solana"]
    assert state["positions"] == [{"id": "bitcoin", "quantity": "0.125", "cost": "80.50"}]
    assert len(state["alerts"]) == 1
    assert set(state) == {"version", "favorites", "positions", "alerts"}

    def select_backup(data):
        page.locator("#workspace-file").set_input_files(
            {"name": "workspace.json", "mimeType": "application/json", "buffer": data}
        )

    select_backup(b'{"version":2}')
    expect(page.locator("#workspace-status")).to_contain_text("Импорт отклонён")
    expect(page.locator("#workspace-preview")).to_be_hidden()
    expect(page.locator("#local-portfolio-rows")).to_contain_text("BTC")
    select_backup(payload)
    expect(page.locator("#workspace-summary")).to_have_text("Избранное: 1 · позиции: 1 · правила: 1.")
    page.get_by_role("button", name="Отменить импорт").click()
    expect(page.locator("#workspace-preview")).to_be_hidden()
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Удалить локальные данные").click()
    expect(page.locator("#local-portfolio-rows")).to_contain_text("Добавь первую позицию")
    expect(page.locator("#local-alert-rows")).to_contain_text("Нет ценовых правил")
    expect(page.get_by_role("button", name="SOL в избранном")).to_have_attribute("aria-pressed", "false")
    select_backup(payload)
    expect(page.locator("#workspace-preview")).to_be_visible()
    expect(page.locator("#local-portfolio-rows")).to_contain_text("Добавь первую позицию")
    page.get_by_role("button", name="Заменить рабочую копию").click()
    expect(page.locator("#local-portfolio-rows")).to_contain_text("0.125")
    expect(page.locator("#local-alert-rows")).to_contain_text("Ожидает наблюдения")
    page.reload()
    expect(page.locator("#local-portfolio-rows")).to_contain_text("0.125")
    expect(page.get_by_role("button", name="SOL в избранном")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#local-alert-rows")).to_contain_text("Ожидает наблюдения")
    assert len(alert_calls) == 2
    assert page.evaluate("walletCalls.length") == 0
    page.get_by_role("button", name="Подключить тестовый кошелёк").click()
    expect(page.locator("#wallet-status")).to_contain_text("Выбери Base Sepolia")
    assert page.evaluate("walletCalls") == ["eth_chainId"]
    page.evaluate("() => {window.walletChain='0x14a34'}")
    page.get_by_role("button", name="Подключить тестовый кошелёк").click()
    expect(page.locator("#wallet-balance")).to_have_text("1 ETH (testnet)")
    expect(page.locator("#wallet-address")).to_have_text("0x" + "a" * 40)
    page.get_by_role("button", name="Обновить баланс").click()
    expect(page.locator("#wallet-balance")).to_have_text("1 ETH (testnet)")
    assert page.evaluate("walletCalls.filter(x=>x==='eth_requestAccounts').length") == 1
    page.evaluate("() => {window.walletChain='0x2105';walletListeners.chainChanged('0x2105')}")
    expect(page.locator("#wallet-balance")).to_have_text("—")
    expect(page.locator("#wallet-refresh")).to_be_disabled()
    # A network change during account permission invalidates that in-flight result.
    page.evaluate("""() => {
        walletChain='0x14a34';
        window.originalWalletRequest=ethereum.request;
        ethereum.request=({method,params})=>{
            if(method==='eth_requestAccounts')return new Promise(resolve=>{window.resolveWallet=resolve;});
            return originalWalletRequest({method,params});
        };
    }""")
    page.get_by_role("button", name="Подключить тестовый кошелёк").click()
    page.wait_for_function("typeof window.resolveWallet === 'function'")
    page.evaluate("""() => {
        walletChain='0x2105';
        walletListeners.chainChanged(walletChain);
        resolveWallet([walletAccount]);
    }""")
    expect(page.locator("#wallet-connect")).to_be_enabled()
    expect(page.locator("#wallet-address")).to_have_text("—")
    expect(page.locator("#wallet-balance")).to_have_text("—")
    assert page.evaluate("Object.keys(walletListeners).length") == 0

    page.evaluate("""() => {
        walletChain='0x14a34';ethereum.request=originalWalletRequest;
    }""")
    page.get_by_role("button", name="Подключить тестовый кошелёк").click()
    expect(page.locator("#wallet-balance")).to_have_text("1 ETH (testnet)")
    page.evaluate("() => {window.ethereum={...ethereum}}")
    page.get_by_role("button", name="Обновить баланс").click()
    expect(page.locator("#wallet-address")).to_have_text("—")
    expect(page.locator("#wallet-connect")).to_be_enabled()
    page.evaluate("() => {window.walletChain='0x14a34';window.ethereum.request=()=>new Promise(()=>{})}")
    page.get_by_role("button", name="Подключить тестовый кошелёк").click()
    expect(page.locator("#wallet-status")).to_contain_text("Проверяем сеть")
    page.clock.fast_forward(16_000)
    expect(page.locator("#wallet-status")).to_contain_text("не ответил вовремя")
    expect(page.locator("#wallet-connect")).to_be_enabled()
    expect(page.locator("#wallet-balance")).to_have_text("—")
    assert set(page.evaluate("walletCalls")) <= {
        "eth_chainId", "eth_requestAccounts", "eth_accounts", "eth_getBalance"
    }
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not requested_external, requested_external
    assert not page_errors, page_errors

    # An existing legacy profile must migrate on the first new-version load.
    page.evaluate("""() => {
        localStorage.removeItem('b2w-workspace-v1');
        localStorage.setItem('b2w-market-favorites-v1', JSON.stringify(['ethereum']));
        localStorage.setItem('b2w-local-portfolio-v1', JSON.stringify([{id:'ethereum',quantity:'2',cost:'50'}]));
        localStorage.setItem('b2w-local-alerts-v1', JSON.stringify([{id:'123-456',asset:'ethereum',direction:'below',threshold:'40',hit:null}]));
    }""")
    page.reload()
    expect(page.get_by_role("button", name="ETH в избранном")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#local-portfolio-rows")).to_contain_text("ETH")
    expect(page.locator("#local-alert-rows")).to_contain_text("ETH")
    assert page.evaluate("""() => ['b2w-market-favorites-v1','b2w-local-portfolio-v1','b2w-local-alerts-v1']
        .every(key=>localStorage.getItem(key)===null)""")
    other = context.new_page()
    other.goto(url)
    expect(other.get_by_role("button", name="ETH в избранном")).to_have_attribute("aria-pressed", "true")
    other.get_by_role("button", name="ETH в избранном").click()
    expect(page.get_by_role("button", name="ETH в избранном")).to_have_attribute("aria-pressed", "false")
    expect(page.locator("#local-portfolio-rows")).to_contain_text("ETH")
    other.close()

    stamp = page.evaluate("Math.floor(Date.now()/1000)")
    context.route(
        "https://api.coingecko.com/api/v3/simple/price?*",
        lambda route: route.fulfill(
            json={
                "bitcoin": {"usd": 100, "last_updated_at": stamp},
                "ethereum": {"usd": 50, "last_updated_at": stamp},
            },
            headers={"Access-Control-Allow-Origin": "*"},
        ),
    )
    page.get_by_role("button", name="Обновить котировки").click()
    expect(page.locator("#local-total")).to_contain_text("100")
    page.locator("#local-asset").select_option("bitcoin")
    page.locator("#local-quantity").fill("1")
    page.locator("#local-cost").fill("40")
    page.get_by_role("button", name="Сохранить позицию").click()
    expect(page.locator("#local-total")).to_contain_text("200")
    expect(page.locator("#local-basis")).to_contain_text("140")
    expect(page.locator("#local-pnl")).to_contain_text("60")
    expect(page.locator("#allocation-legend li")).to_have_count(2)
    for row in page.locator("#allocation-legend li").all():
        expect(row).to_contain_text("50%")
    page.clock.fast_forward(301_000)
    expect(page.locator("#allocation-data")).to_be_hidden()
    expect(page.locator("#local-return")).to_have_text("—")
    expect(page.locator("#local-basis")).to_contain_text("140")
    context.route(
        "https://api.coingecko.com/api/v3/simple/price?*",
        lambda route: route.fulfill(
            body=" " * 65537,
            headers={"Access-Control-Allow-Origin": "*", "Content-Type": "application/json"},
        ),
    )
    page.get_by_role("button", name="Обновить котировки").click()
    expect(page.locator("#market-status")).to_contain_text("Источник недоступен")
    expect(page.locator("#local-total")).to_have_text("—")
    page.clock.fast_forward(31_000)
    context.route(
        "https://api.coingecko.com/api/v3/coins/*/market_chart?*",
        lambda route: route.fulfill(
            body=" " * 1048577,
            headers={"Access-Control-Allow-Origin": "*", "Content-Type": "application/json"},
        ),
    )
    page.get_by_role("button", name="Загрузить график").click()
    expect(page.locator("#history-status")).to_contain_text("История недоступна")
    expect(page.locator("#history-data")).to_be_hidden()

    page.reload()
    auto_calls = []
    auto_switch = page.get_by_role("checkbox", name="Автообновление раз в минуту")
    expect(auto_switch).not_to_be_checked()
    page.clock.fast_forward(61_000)
    stamp = page.evaluate("Math.floor(Date.now()/1000)")

    def auto_fixture(route):
        auto_calls.append(route.request.url)
        count = len(auto_calls)
        route.fulfill(
            json={"bitcoin": {"usd": 100 if count == 1 else 110,
                              "last_updated_at": stamp + count * 60}},
            headers={"Access-Control-Allow-Origin": "*"},
        )

    context.route("https://api.coingecko.com/api/v3/simple/price?*", auto_fixture)
    page.locator("#local-alert-asset").select_option("bitcoin")
    page.locator("#local-alert-threshold").fill("105")
    page.get_by_role("button", name="Создать правило").click()
    auto_switch.check()
    assert not auto_calls
    page.clock.fast_forward(61_000)
    expect(page.locator("#market-status")).to_contain_text("1 из 8")
    expect(page.locator("#local-alert-rows")).to_contain_text("Ожидает пересечения")
    assert len(auto_calls) == 1

    # Simulate a favorite change from another tab without resetting the alert baseline.
    page.evaluate("""() => {
        const key='b2w-workspace-v1', state=JSON.parse(localStorage.getItem(key));
        state.favorites=['bitcoin'];localStorage.setItem(key,JSON.stringify(state));
        window.dispatchEvent(new StorageEvent('storage',{key,newValue:JSON.stringify(state)}));
    }""")
    expect(page.locator("#local-alert-rows")).to_contain_text("Ожидает пересечения")
    page.evaluate("""() => {
        Object.defineProperty(document,'hidden',{configurable:true,value:true});
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    page.clock.fast_forward(61_000)
    expect(page.locator("#market-auto-status")).to_contain_text("вкладка скрыта")
    assert len(auto_calls) == 1
    page.evaluate("""() => {
        Object.defineProperty(document,'hidden',{configurable:true,value:false});
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    expect(page.locator("#local-alert-rows")).to_contain_text("Сработало")
    assert len(auto_calls) == 2
    auto_switch.uncheck()
    page.clock.fast_forward(61_000)
    assert len(auto_calls) == 2
    page.reload()
    expect(auto_switch).not_to_be_checked()
    assert len(auto_calls) == 2

    # Recover from a clock correction without generating a false price crossing.
    page.evaluate("localStorage.removeItem('b2w-workspace-v1')")
    page.reload()
    stamp = page.evaluate("Math.floor(Date.now()/1000)")
    page.clock.set_system_time(datetime.fromtimestamp(stamp + 600, UTC))
    corrected_calls = []
    observations = [(stamp + 600, 90), (stamp, 110), (stamp + 31, 90), (stamp + 62, 110)]

    def corrected_fixture(route):
        at, price = observations[len(corrected_calls)]
        corrected_calls.append(route.request.url)
        route.fulfill(
            json={"bitcoin": {"usd": price, "last_updated_at": at}},
            headers={"Access-Control-Allow-Origin": "*"},
        )

    context.route("https://api.coingecko.com/api/v3/simple/price?*", corrected_fixture)
    page.locator("#local-alert-asset").select_option("bitcoin")
    page.locator("#local-alert-threshold").fill("100")
    page.get_by_role("button", name="Создать правило").click()
    page.get_by_role("button", name="Обновить котировки").click()
    expect(page.locator("#local-alert-rows")).to_contain_text("Ожидает пересечения")
    page.clock.fast_forward(31_000)
    page.clock.set_system_time(datetime.fromtimestamp(stamp, UTC))
    page.get_by_role("button", name="Обновить котировки").click()
    expect(page.locator("#market-status")).to_contain_text("1 из 8")
    expect(page.locator("#market-rows tr").filter(has_text="Bitcoin")).to_contain_text("110")
    expect(page.locator("#local-alert-rows")).not_to_contain_text("Сработало")
    page.clock.fast_forward(31_000)
    page.get_by_role("button", name="Обновить котировки").click()
    expect(page.locator("#market-rows tr").filter(has_text="Bitcoin")).to_contain_text("90")
    page.clock.fast_forward(31_000)
    page.get_by_role("button", name="Обновить котировки").click()
    expect(page.locator("#local-alert-rows")).to_contain_text("Сработало")
    assert len(corrected_calls) == 4

    page.clock.fast_forward(31_000)
    context.route(
        "https://api.coingecko.com/api/v3/coins/*/market_chart?*",
        lambda route: route.fulfill(
            json={"prices": [[stamp * 1000, 90], [stamp * 1000, 110], [(stamp + 31) * 1000, 100]]},
            headers={"Access-Control-Allow-Origin": "*"},
        ),
    )
    page.get_by_role("button", name="Загрузить график").click()
    expect(page.locator("#history-status")).to_contain_text("История недоступна")
    expect(page.locator("#history-data")).to_be_hidden()
    assert not requested_external, requested_external
    assert not page_errors, page_errors
    context.close()


def check_workspace_conflicts(browser, url):
    context = browser.new_context()
    context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())
    first = context.new_page()
    first.goto(url)
    seed = {
        "version": 1,
        "favorites": ["bitcoin"],
        "positions": [{"id": "ethereum", "quantity": "2", "cost": "50"}],
        "alerts": [{
            "id": "123-456", "asset": "bitcoin", "direction": "above",
            "threshold": "100", "hit": {"at": 8640000000000, "price": 110},
        }],
    }
    first.evaluate("state => localStorage.setItem('b2w-workspace-v1', JSON.stringify(state))", seed)
    first.reload()
    expect(first.locator("#local-basis")).to_contain_text("100")
    expect(first.locator("#local-alert-rows")).to_contain_text("проверь часы")
    second = context.new_page()
    second.goto(url)
    expect(second.locator("#local-basis")).to_contain_text("100")
    # Queue two writes from the same revision behind a real cross-tab Web Lock.
    first.evaluate("""() => {
        navigator.locks.request('b2w-workspace-v1', () => new Promise(resolve => {
            window.releaseWorkspace = resolve;
        }));
    }""")
    first.wait_for_function("typeof window.releaseWorkspace === 'function'")
    first.get_by_role("button", name="SOL в избранном").evaluate("(el) => el.click()")
    second.locator("#local-asset").select_option("bitcoin")
    second.locator("#local-quantity").fill("1")
    second.locator("#local-cost").fill("80")
    second.locator("#local-portfolio-form").evaluate("(el) => el.requestSubmit()")
    first.evaluate("window.releaseWorkspace()")
    expect(second.locator("#local-portfolio-status")).to_contain_text("другой вкладке")
    expect(second.locator("#local-basis")).to_contain_text("100")
    second.locator("#local-portfolio-form").evaluate("(el) => el.requestSubmit()")
    expect(second.locator("#local-basis")).to_contain_text("180")
    result = second.evaluate("JSON.parse(localStorage.getItem('b2w-workspace-v1'))")
    assert set(result["favorites"]) == {"bitcoin", "solana"}
    assert len(result["positions"]) == 2

    # A malformed canonical snapshot must not be silently replaced by a normal edit.
    bad = '{"version":1,"positions":"corrupt"}'
    second.evaluate("raw => localStorage.setItem('b2w-workspace-v1', raw)", bad)
    second.reload()
    expect(second.locator("#workspace-status")).to_contain_text("повреждены")
    second.locator("#local-asset").select_option("bitcoin")
    second.locator("#local-quantity").fill("1")
    second.locator("#local-cost").fill("80")
    second.locator("#local-portfolio-form").evaluate("(el) => el.requestSubmit()")
    expect(second.locator("#local-portfolio-status")).to_contain_text("заблокирована")
    assert second.evaluate("localStorage.getItem('b2w-workspace-v1')") == bad
    with second.expect_download() as recovered:
        second.locator("#workspace-export").click()
    assert recovered.value.suggested_filename == "b2w-workspace-recovery.json"
    assert recovered.value.path().read_text() == bad
    context.close()
    print("Workspace: clock rollback, cross-tab conflict, corrupt snapshot recovery", flush=True)


def check_chart_actions(browser, url, width):
    context = browser.new_context(viewport={"width": width, "height": 820})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    page.locator("#focus-view").click()
    page.locator("#grid-view").click()
    expect(page.locator("#tiles button")).to_have_count(8)
    first = page.locator("#tiles strong").first
    latest = first.inner_text()
    page.locator("#timeline").press("Home")
    expect(first).not_to_have_text(latest)
    page.locator("#timeline").press("End")
    page.locator("#tiles button").nth(1).click()
    expect(page.locator("#pair")).to_have_text("Ethereum")
    expect(page.locator("#matrix")).to_be_hidden()
    page.locator('[data-sym="BTC"]').click()
    expect(page.locator('#bar-size')).to_have_value("3")
    expect(page.locator("#scrub")).to_have_attribute("max", "95")
    page.locator("#bar-size").select_option("6")
    expect(page.locator("#scrub")).to_have_attribute("max", "47")
    page.locator("#ruler").click()
    page.keyboard.press("Home")
    page.keyboard.press("Enter")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("Enter")
    expect(page.locator("#distance-box")).to_have_count(1)
    expect(page.locator("#distance")).to_contain_text("30 мин")
    movement = page.evaluate("""() => {
        const rows=window.b2wSnapshot.day.BTC;
        return Math.abs(100*(rows[11][3]/rows[5][3]-1)).toFixed(2).replace('.',',')+'%';
    }""")
    expect(page.locator("#distance")).to_contain_text(movement)
    page.locator("#measure-stop").click()
    expect(page.locator("#distance-box")).to_have_count(0)
    page.locator('[data-view="line"]').click()
    expect(page.locator("#plot .ma20")).to_have_count(1)
    expected = page.evaluate("""() => {
        const prices = window.b2wSnapshot.day.BTC.slice(-20).map(row=>row[3]);
        return prices.reduce((sum, close)=>sum+close, 0)/20;
    }""")
    displayed = page.locator('[data-ma="20"] span').inner_text()
    assert abs(float("".join(displayed.split()).replace(",", ".")) - expected) < 0.006
    page.locator('[data-ma="50"]').click()
    expect(page.locator("#plot .ma50")).to_have_count(1)
    page.locator('[data-view="bars"]').click()
    expect(page.locator("#bar-size")).to_have_value("6")
    expect(page.locator("#plot .ma50")).to_have_count(0)
    page.locator("#bar-size").select_option("3")
    expect(page.locator("#plot .ma50")).to_have_count(1)
    page.locator('[data-view="line"]').click()
    page.keyboard.press("/")
    page.locator("#lookup").fill("ethereum")
    page.keyboard.press("Enter")
    expect(page.locator("#pair")).to_have_text("Ethereum")
    page.locator("#focus-view").click()
    expect(page.locator("#coins")).to_be_hidden()
    page.keyboard.press("Escape")
    expect(page.locator("#coins")).to_be_visible()
    page.locator("#local-alert-threshold").fill("123")
    page.locator("#pick").click()
    page.locator("#scrub").click(position={"x": 75, "y": 70})
    expect(page.locator("#quick")).to_be_visible()
    expect(page.locator("#local-alert-asset")).to_have_value("ethereum")
    price = page.locator("#local-alert-threshold").input_value()
    assert float(price) > 0
    page.locator("#local-alert-add").click()
    expect(page.locator("#quick")).to_be_hidden()
    expect(page.locator("#local-alert-threshold")).to_have_value("123")
    expect(page.locator("#markers .alarm")).to_have_count(1)
    expect(page.locator("#plot .saved-price")).to_have_count(1)
    page.locator("#pair-portfolio").click()
    page.locator("#local-quantity").fill("0.5")
    page.locator("#local-cost").fill(price)
    page.locator("#local-save").click()
    expect(page.locator("#markers .entry")).to_have_count(1)
    expect(page.locator("#local-portfolio-rows")).to_contain_text("ETH")
    page.reload()
    expect(page.locator("#markers")).to_be_hidden()
    page.locator('[data-sym="ETH"]').click()
    expect(page.locator("#markers a")).to_have_count(2)
    page.locator("#pair-portfolio").click()
    expect(page.locator("#local-quantity")).to_have_value("0.5")
    page.keyboard.press("Escape")
    assert not errors, errors
    context.close()


def check_live_positions(browser, url):
    page = browser.new_page(viewport={"width": 390, "height": 860})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("https://api.kraken.com/**", lambda route: route.abort())
    page.add_init_script("""
        window.WebSocket=class {
          constructor(){setTimeout(()=>this.onopen(),0);}
          close(){this.closed=true;}
          send(raw){
            if(JSON.parse(raw).params.channel!=='trade')return;
            window.tradeSocket=this;
            window.sendTrades=(prices,first,type='update')=>this.onmessage({data:JSON.stringify({
              channel:'trade',type,data:prices.map((price,i)=>({
                symbol:'BTC/USD',trade_id:first+i,timestamp:new Date(Date.now()).toISOString(),
                price,qty:0.1,side:'buy'
              }))
            })});
          }
        };
    """)
    page.goto(url)
    page.locator("#local-quantity").fill("2")
    page.locator("#local-cost").fill("80")
    page.locator("#local-save").click()
    page.locator("#local-alert-threshold").fill("105")
    page.locator("#local-alert-add").click()
    expect(page.locator("#local-alert-rows")).to_contain_text("Ожидает наблюдения")
    page.locator("#stream").click()
    page.wait_for_function("() => !!window.sendTrades")
    page.evaluate("sendTrades([91,107,100],1,'snapshot')")
    expect(page.locator("#local-total")).to_contain_text("200")
    expect(page.locator("#local-pnl")).to_contain_text("40")
    expect(page.locator("#local-alert-rows")).to_contain_text("Ожидает пересечения")
    page.locator('#rule-presets [data-pct="-5"]').click()
    expect(page.locator("#local-alert-threshold")).to_have_value("95")
    expect(page.locator("#local-alert-direction")).to_have_value("below")
    page.evaluate("""() => {
        const bars = Array.from({length:288},()=>[80,90,70,80,2]);
        document.dispatchEvent(new CustomEvent('b2w:history',{detail:{step:300000,
            packet:{seen:Date.now(),end:Date.now(),result:{BTC:bars}}}}));
    }""")
    expect(page.locator("#session-return")).to_have_text("+25%")
    page.locator("#equity-session").click()
    expect(page.locator("#session-return")).to_have_text("0%")
    page.locator("#equity-day").click()
    page.locator("#equity-plot").hover()
    expect(page.locator("#equity-readout")).to_be_visible()
    page.locator("#timeline").press("Home")
    page.locator('[data-days="7"]').click()
    assert not page.evaluate("tradeSocket.closed")
    page.locator("#timeline").press("Home")
    page.evaluate("sendTrades([108,99],4)")
    expect(page.locator("#local-alert-rows")).to_contain_text("Сработало")
    expect(page.locator("#trigger-notice")).to_contain_text("108")
    expect(page.locator("#local-total")).to_contain_text("198")
    expect(page.locator("#local-return")).to_contain_text("23,75%")
    page.get_by_role("button", name="Повторить BTC").click()
    expect(page.locator("#local-alert-rows")).to_contain_text("Ожидает пересечения")
    page.evaluate("sendTrades([111],4)")
    page.evaluate("window.dispatchEvent(new Event('offline'))")
    expect(page.locator("#local-total")).to_have_text("—")
    expect(page.locator("#local-alert-rows")).to_contain_text("Ожидает наблюдения")
    page.evaluate("window.sendTrades=null;window.dispatchEvent(new Event('online'))")
    page.wait_for_function("() => !!window.sendTrades")
    page.evaluate("sendTrades([112],8,'snapshot')")
    expect(page.locator("#local-total")).to_contain_text("224")
    expect(page.locator("#local-alert-rows")).to_contain_text("Ожидает пересечения")
    page.evaluate("sendTrades([102,105],9)")
    expect(page.locator("#local-alert-rows")).to_contain_text("Сработало")
    expect(page.locator("#trigger-notice")).to_contain_text("105")
    page.locator("#stream").click()
    expect(page.locator("#local-total")).to_have_text("—")
    assert not errors, errors
    page.close()


def check_stream(browser, url):
    context = browser.new_context(viewport={"width": 390, "height": 840})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
        window.WebSocket=class {
          constructor(){window.socket=this;setTimeout(()=>this.onopen(),0);}
          close(){this.closed=true;}
          send(raw){
            const {params}=JSON.parse(raw);
            if(params.channel!=='ohlc')return;
            window.emitPrice=(close,volume)=>this.onmessage({data:JSON.stringify({
              channel:'ohlc',type:'update',data:params.symbol.map(symbol=>({
                interval:5,interval_begin:new Date(Math.floor(Date.now()/300000)*300000).toISOString(),
                symbol,open:100,high:120,low:80,close,volume
              }))
            })});
            window.emitPrice(105,10);
          }
        };
    """)
    page.route("https://api.kraken.com/**", lambda route: route.abort())
    page.goto(url)
    page.evaluate("""() => {
        window.readCandles=async()=>new Map(Array.from({length:288},(_,i)=>[
          (Math.floor(Date.now()/300000)-i)*300000,[100,110,90,100,2]
        ]));
    }""")
    page.locator("#stream").click()
    expect(page.locator("#source-kind")).to_contain_text("LIVE", timeout=12000)
    expect(page.locator("#close")).to_have_text("$105,00")
    page.evaluate("window.emitPrice(108,11)")
    expect(page.locator("#close")).to_have_text("$108,00")
    page.locator("#timeline").press("Home")
    page.evaluate("window.emitPrice(109,12)")
    expect(page.locator("#source-kind")).to_have_text("Просмотр")
    expect(page.locator("#close")).to_have_text("$100,00")
    page.locator("#timeline").press("End")
    expect(page.locator("#close")).to_have_text("$109,00")
    page.evaluate("window.dispatchEvent(new Event('offline'))")
    expect(page.locator("#source-kind")).to_have_text("Нет сети")
    assert page.evaluate("socket.closed")
    page.locator("#stream").click()
    expect(page.locator("#source-kind")).to_have_text("Снимок Kraken")
    assert not errors, errors
    context.close()


def check_order_book(browser, url):
    context = browser.new_context(viewport={"width": 390, "height": 820})
    page = context.new_page()
    calls, errors = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def depth(route):
        calls.append(route.request.url)
        bids = [[str(100-i), "2", 1] for i in range(25)]
        asks = [[str(101+i), "3", 1] for i in range(25)]
        if len(calls) == 2:
            bids[0][0] = "110"
        pair = "XXBTZUSD" if "XBTUSD" in calls[-1] else "XETHZUSD"
        route.fulfill(json={"error": [], "result": {pair: {"bids": bids, "asks": asks}}},
                      headers={"Access-Control-Allow-Origin": "*"})

    context.route("https://api.kraken.com/0/public/Depth?*", depth)
    page.goto(url)
    assert not calls
    page.locator('[data-layout="book"]').click()
    expect(page.locator("#spread")).to_contain_text("$1,00")
    expect(page.locator("#asks .book-row")).to_have_count(6)
    expect(page.locator("#asks .book-row").last).to_contain_text("303,00")
    expect(page.locator("#bids .book-row").first).to_contain_text("200,00")
    expect(page.locator("#depth path")).to_have_count(4)
    expect(page.locator("#coins")).to_be_hidden()
    page.locator("#book-refresh").click()
    expect(page.locator("#book-state")).to_contain_text("недоступен")
    expect(page.locator("#book-data")).to_be_hidden()
    page.locator("#choose-pair").click()
    page.locator("#lookup").fill("ETH")
    page.keyboard.press("Enter")
    expect(page.locator("#finder")).to_be_hidden()
    expect(page.locator("#book-pair")).to_contain_text("ETH")
    expect(page.locator("#book-data")).to_be_hidden()
    assert len(calls) == 2
    page.locator("#book-refresh").click()
    expect(page.locator("#book-data")).to_be_visible()
    assert "pair=ETHUSD" in calls[-1]
    page.locator('[data-layout="heat"]').click()
    expect(page.locator("#coins")).to_be_visible()
    assert not errors, errors
    context.close()


def check_board_feed(browser, url):
    """A partial refresh must not leak one instrument into a different time window."""
    context = browser.new_context()
    page = context.new_page()
    page.goto(url)
    page.evaluate(
        """() => {
          const now = Math.max(Date.now(), b2wSnapshot.end) + 3600000;
          Date.now = () => now;
          const delay = window.setTimeout;
          window.setTimeout = (fn, ms, ...args) => delay(fn, ms === 1050 ? 1 : ms, ...args);
        }"""
    )
    end = page.evaluate("Math.floor(Date.now()/300000)*300")
    calls = []

    def candles(route):
        from urllib.parse import parse_qs, urlsplit

        params = parse_qs(urlsplit(route.request.url).query)
        pair = params["pair"][0]
        calls.append(pair)
        key = {"XBTUSD": "XXBTZUSD", "DOGEUSD": "XDGUSD", "XRPUSD": "XXRPZUSD"}.get(pair, pair)
        rows = [[end - i * 300, "10", "12", "9", "11", "10", "4", 5] for i in range(720, 0, -1)]
        if pair == "XRPUSD" and len(calls) == 8:
            rows.pop(-3)
        rows.append([end, "12", "99", "10", "99", "12", "9", 1])
        route.fulfill(
            json={"error": [], "result": {key: rows, "last": end - 300}},
            headers={"Access-Control-Allow-Origin": "*"},
        )

    context.route("https://api.kraken.com/0/public/OHLC?*", candles)
    before = page.locator("#close").inner_text()
    page.locator("#reload-board").click()
    expect(page.locator("#feed-status")).to_contain_text("прежние данные")
    expect(page.locator("#close")).to_have_text(before)
    expect(page.locator("#source-kind")).to_have_text("Архив Kraken")
    page.reload()
    page.evaluate(
        """end => {
          Date.now = () => end;
          const delay = window.setTimeout;
          window.setTimeout = (fn, ms, ...args) => delay(fn, ms === 1050 ? 1 : ms, ...args);
        }""",
        end * 1000,
    )
    page.locator("#reload-board").click()
    expect(page.locator("#feed-status")).to_contain_text("Обновлены")
    assert len(calls) == 16
    expect(page.locator("#close")).to_have_text("$11,00")
    page.locator('[data-days="7"]').click()
    expect(page.locator("#source-kind")).to_have_text("Архив Kraken")
    page.locator('[data-days="1"]').click()
    expect(page.locator("#close")).to_have_text("$11,00")
    expect(page.locator("#market-rows tr").first).to_contain_text("Нет данных")
    context.close()


def main():
    with TemporaryDirectory() as public:
        shutil.copytree(ROOT / "docs", Path(public) / "b2w-crypto-tg-bot")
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
                    check_chart_actions(browser, url, 390)
                    check_chart_actions(browser, url, 1440)
                    check_live_positions(browser, url)
                    check_stream(browser, url)
                    check_order_book(browser, url)
                    check_board_feed(browser, url)
                    check_workspace_conflicts(browser, url)
                    no_js = browser.new_context(java_script_enabled=False)
                    page = no_js.new_page()
                    page.goto(url)
                    expect(page.get_by_role("heading", level=1)).to_have_text("Обзор рынка")
                    expect(page.locator("#threshold")).to_be_disabled()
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
