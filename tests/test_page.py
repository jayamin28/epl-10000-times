"""The live page, opened in a real browser against the committed feed.

Skipped where Playwright is not installed (the weekly CI job only needs the model).
"""
from __future__ import annotations

import functools
import http.server
import threading
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

SITE = Path(__file__).resolve().parents[1] / "site"
CARD = "#0B0D19"


def lum(hex_: str) -> float:
    c = [int(hex_[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a: str, b: str) -> float:
    x, y = lum(a), lum(b)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


@pytest.fixture(scope="module")
def server():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    handler = functools.partial(Quiet, directory=str(SITE))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/"
    httpd.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:  # pragma: no cover
            pytest.skip(f"no browser: {e}")
        yield b
        b.close()


def open_page(browser, url, width):
    page = browser.new_page(viewport={"width": width, "height": 900})
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())
    page.goto(url)
    page.wait_for_selector("#content:not(.hidden)", timeout=15000)
    return page, errors


@pytest.mark.parametrize("width", [390, 1280])
def test_page_renders_without_errors_or_sideways_scroll(server, browser, width):
    page, errors = open_page(browser, server, width)
    assert errors == []
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    page.close()


def test_page_carries_the_launch_brand_and_no_preview_tag(server, browser):
    page, _ = open_page(browser, server, 1280)
    assert "10,000 different universes" in page.text_content("h1")
    assert page.title() == "The EPL in 10,000 different universes"
    assert "after Gameweek" in page.inner_text("#stamp")
    assert "preview" not in page.content().lower()
    page.close()


def test_every_club_colour_reads_on_the_dark_page(server, browser):
    page, _ = open_page(browser, server, 1280)
    teams = page.eval_on_selector_all("#pick option", "os => os.map(o => o.value)")
    assert len(teams) == 20
    failures = []
    for t in teams:
        page.select_option("#pick", t)
        accent = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()")
        ink = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--accent-ink').trim()")
        if contrast(accent, CARD) < 3:
            failures.append((t, accent, "mark"))
        if contrast(accent, ink) < 4.5:
            failures.append((t, accent, ink, "chip text"))
    assert failures == []
    page.close()


@pytest.fixture(scope="module")
def site_with_universes(tmp_path_factory):
    """A copy of the site plus a page universe file built from the committed universes table."""
    import json
    import shutil
    import pandas as pd
    from eplsim import tables
    root = tmp_path_factory.mktemp("site")
    shutil.copytree(SITE, root, dirs_exist_ok=True)
    src = Path(__file__).resolve().parents[1] / "outputs" / "universes" / "2026-27" / "gw10.parquet"
    if not src.exists():
        pytest.skip("no universes table committed yet")
    u = pd.read_parquet(src)
    teams = json.loads((root / "feed.json").read_text())["matrix"]["teams"]
    out = root / "universes" / "2026-27"
    out.mkdir(parents=True, exist_ok=True)
    (out / "gw10.json").write_text(json.dumps(tables.site_universes(u, teams)))
    (root / "universes" / "index.json").write_text(json.dumps(tables.site_universe_index(root, "2026-27")))
    return root, u


def test_universe_picker_shows_where_your_club_finished(browser, site_with_universes):
    root, u = site_with_universes

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(root)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    try:
        page, errors = open_page(browser, url, 1280)
        page.wait_for_selector("#uni-gw option", state="attached")
        page.select_option("#uni-gw", "10")  # the fixture is built from gw10; later gameweeks are on the copied site too
        page.select_option("#pick", "Liverpool")
        page.fill("#uni-n", "2324")
        page.click("#uni-form button[type=submit]")
        page.wait_for_function("document.querySelector('#uni-mine') && /points/.test(document.querySelector('#uni-mine').textContent)")
        row = u[(u.universe == 2324) & (u.team == "Liverpool")].iloc[0]
        text = page.text_content("#uni-mine")
        assert f"{int(row.points)} points" in text and "Where Liverpool finished" in text
        assert "after Gameweek 10" in page.text_content("#uni-out")
        page.select_option("#uni-gw", "5")
        page.wait_for_function("/Saved from Gameweek 10 on/.test(document.querySelector('#uni-mine').textContent)")
        assert "after Gameweek 5" in page.text_content("#uni-out")
        assert not errors, errors
    finally:
        httpd.shutdown()


def test_visit_counter_is_wired_but_silent_off_the_live_site(server, browser):
    page, errors = open_page(browser, server, 1280)
    page.wait_for_selector("#uni-gw option", state="attached")
    src = page.get_attribute("script[data-goatcounter]", "src")
    endpoint = page.get_attribute("script[data-goatcounter]", "data-goatcounter")
    assert src == "//gc.zgo.at/count.js" and endpoint == "https://jayportfolio.goatcounter.com/count"
    assert page.evaluate("window.goatcounter && window.goatcounter.no_onload") is True  # not the live host
    sent = []
    page.on("request", lambda r: sent.append(r.url) if "goatcounter" in r.url or "zgo.at/count" in r.url and "count.js" not in r.url else None)
    page.click("#uni-rand")
    page.select_option("#pick", "Arsenal")
    page.wait_for_timeout(300)
    assert not sent and not errors, (sent, errors)
    assert "no cookies" in page.text_content("footer")


def test_change_indicators_match_the_fact_sheet(server, browser):
    """Every arrow on the page is the change the fact sheet prints (Jay, 30 Nov): same numbers, same rounding."""
    import json
    from eplsim import post_facts as pf
    feed = json.loads((SITE / "feed.json").read_text(encoding="utf-8"))
    hist = json.loads((SITE / "history.json").read_text(encoding="utf-8"))
    if len(hist["matchweeks"]) < 2:
        pytest.skip("needs two gameweeks")
    page, errors = open_page(browser, server, 1280)
    since = hist["matchweeks"][-2]["matchweek"]
    assert f"since Gameweek {since}" in page.inner_text("#races-note")
    cols = {"title": 4, "top4": 5, "top5": 6, "relegated": 7}
    for r in feed["movers"]["rows"]:
        if r["race"] not in cols:
            continue
        label = page.get_attribute(f'#races tr[data-team="{r["team"]}"] td:nth-child({cols[r["race"]] + 1}) .dlt', "aria-label")
        expected = pf.change(r["before"], r["after"]).replace(" point", " percentage point")   # "down 13 percentage points"
        assert label.lower() == f"{expected} since gameweek {since}", (r, label)
    # a move under 3 points is grey and says so; the fact sheet marks the same one "within noise"
    lv = next(c for c in feed["clubs"] if c["team"] == "Liverpool")
    prev = {k: v[-2] for k, v in hist["clubs"]["Liverpool"].items()}
    cell = page.locator('#races tr[data-team="Liverpool"] td:nth-child(5) .dlt')
    if pf.within_noise(prev["title"], lv["title"]):
        assert "flat" in cell.get_attribute("class") and cell.get_attribute("aria-label").endswith("within noise")
        # the first gameweek has nothing to compare with: no arrows
    page.select_option("#mw", str(hist["matchweeks"][0]["matchweek"]))
    page.wait_for_timeout(600)
    assert page.eval_on_selector_all(".dlt", "els => els.length") == 0
    assert errors == []


def test_heatmap_club_code_makes_that_club_your_club(server, browser):
    page, errors = open_page(browser, server, 1280)
    try:
        page.evaluate("localStorage.clear()")
        start = page.eval_on_selector("#pick", "s => s.value")
        other = page.eval_on_selector_all(".mpick", "bs => bs.map(b => b.dataset.team)")
        target = next(t for t in other if t != start)
        page.click(f'.mpick[data-team="{target}"]')
        assert page.eval_on_selector("#pick", "s => s.value") == target
        assert page.eval_on_selector(f'.mrow[data-team="{target}"]', "r => r.querySelector('.mpick').getAttribute('aria-pressed')") == "true"
        assert target in page.inner_text("#club-head")
        assert not errors, errors
    finally:
        page.close()
