"""90+ frontend in a real (headless) browser: home, buy + play, watch-gate purchase at kick-off,
stats panel, interruption -> refund. Needs the local stack (scripts/up-local.sh)."""
import re
import uuid

GATE_403 = r"^403 .*/api/watch/\d+/token$"  # no_ticket while sitting on the "buy a ticket" gate (expected)
KICKOFF_404 = r"^404 .*/live/\d+/index\.m3u8"  # fresh broadcast: playlist not written yet, the player retries
CONSOLE_404 = r"status of 404"  # the browser logs those retries as console errors


def _no_errors(tab, allow=()):
    errs = [e for e in tab.errors if not any(re.search(a, e) for a in allow)]
    assert errs == [], errs


def test_home_renders_and_counts_down(tab, start_now):
    start_now()
    page = tab.page
    page.goto("/")
    page.locator("article.hero2").wait_for()
    assert page.locator("article.sm").count() >= 1, "expected more live cards next to the hero"
    hero = page.locator("article.hero2").inner_text()
    assert re.search(r"\$\d+\.\d\d", hero) and "I'M IN" in hero.upper().replace("’", "'")
    assert "MATCHDAY WIRE" in page.locator("body").inner_text().upper()
    assert "KICKING OFF SOON" in page.locator("main").inner_text().upper()
    clock = lambda: re.findall(r"\b\d\d:\d\d\b", page.locator("main").inner_text())
    before = clock()
    page.wait_for_timeout(2200)
    assert clock() != before, "countdowns should tick"
    _no_errors(tab)


def test_register_buy_from_home_and_play(tab, start_now):
    start_now()
    page = tab.page
    page.goto("/")
    page.get_by_role("button", name=re.compile(r"log in . sign up", re.I)).click()
    dlg = page.get_by_role("dialog")
    dlg.locator("input[name=display_name]").fill("FE Tester")
    dlg.locator("input[name=email]").fill(f"fe-{uuid.uuid4().hex[:10]}@example.com")
    dlg.locator("input[name=password]").fill("password123")
    dlg.get_by_role("button", name="Create account").click()
    page.get_by_text(re.compile(r"stubs? in wallet", re.I)).wait_for()

    # newest live card = one of the broadcasts start-now just created (list is ordered by starts_at)
    page.locator("article.sm").last.get_by_role("button").click()
    label = tab.pay()
    m = re.search(r"\$(\d+\.\d\d)", label)
    assert m, label
    page.wait_for_url(re.compile(r"/watch/\d+"))
    tab.wait_playing()
    assert page.locator(".scorebar").is_visible()
    assert tab.bad(allow=(KICKOFF_404,)) == []  # in particular no 403 on playlist/segments

    page.get_by_text("My tickets", exact=True).first.click()
    page.wait_for_url(re.compile(r"/tickets"))
    page.locator("main").get_by_text(re.compile(r"\$\d+\.\d\d")).first.wait_for()
    text = page.locator("main").inner_text()
    paid = re.findall(r"\$(\d+\.\d\d)", text)
    assert paid, text
    # price drops by the second between viewing and paying: never charged more than shown
    assert float(paid[0]) <= float(m.group(1)) and float(m.group(1)) - float(paid[0]) < 0.15, (label, paid)
    _no_errors(tab, allow=(CONSOLE_404,))


def test_gate_purchase_at_kickoff_plays_without_reload(logged_in, start_now):
    tab = logged_in
    b = start_now()
    page = tab.page
    page.goto(f"/watch/{b['id']}")
    gate = page.locator(".video button.btn.primary").first
    gate.wait_for()
    assert "BUY A TICKET" in page.locator(".video").inner_text().upper()
    gate.click()
    tab.pay()
    tab.wait_playing(timeout=60)  # may show "Waiting for kick-off feed…" until the origin has segments
    assert f"/watch/{b['id']}" in page.url
    assert tab.bad(allow=(GATE_403, KICKOFF_404)) == []
    _no_errors(tab, allow=(r"status of 40[34]",))


def test_stats_panel_tabs(logged_in, start_now, gw, api_user):
    tab = logged_in
    b = start_now()
    assert gw.post(f"/api/broadcasts/{b['id']}/purchase", json={"card_number": "4242424242424242"},
                   headers=api_user["headers"]).status_code == 201
    page = tab.page
    page.goto(f"/watch/{b['id']}")
    page.locator(".scorebar").wait_for()
    page.get_by_text("◂ Numbers").click()
    panel = page.locator("aside.panel")
    panel.wait_for()
    for name, needle in (("Lineups", re.compile(r"GK")), ("Commentary", re.compile(r"\d+'")),
                         ("Stats", re.compile(r"Possession"))):
        page.get_by_role("tab", name=name).click()
        assert page.get_by_role("tab", name=name).get_attribute("aria-selected") == "true"
        assert needle.search(panel.locator("[role=tabpanel]:visible").inner_text()), name
    first = page.locator(".scorebar .m").inner_text()
    page.wait_for_timeout(7000)
    assert page.locator(".scorebar .m").inner_text() != first, "live minute should advance"
    _no_errors(tab, allow=(CONSOLE_404,))


def test_interruption_shows_refund(logged_in, start_now, gw, internal, api_user):
    tab = logged_in
    b = start_now()
    r = gw.post(f"/api/broadcasts/{b['id']}/purchase", json={"card_number": "4242424242424242"},
                headers=api_user["headers"])
    assert r.status_code == 201, r.text
    price = r.json()["price_cents"] / 100
    page = tab.page
    page.goto(f"/watch/{b['id']}")
    tab.wait_playing(timeout=60, advance=1)
    assert gw.post(f"/api/internal/broadcasts/{b['id']}/interrupted", headers=internal).status_code == 200
    page.get_by_role("heading", name="Broadcast ended").wait_for(timeout=15000)
    assert f"${price:.2f} refund on its way" in page.locator("main").inner_text()
    page.get_by_role("button", name="Back to home").click()
    page.wait_for_url(re.compile(r"/$"))
    page.goto("/tickets")
    page.get_by_text(re.compile(rf"Refunded \${price:.2f}", re.I)).wait_for()
    _no_errors(tab, allow=(CONSOLE_404,))
