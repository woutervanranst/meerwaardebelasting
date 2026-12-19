"""Van bestand tot berekening, via de webserver. Alle gegevens zijn verzonnen."""
import csv
import io
from datetime import date
from functools import partial

import pytest
from fastapi.testclient import TestClient
from ortools.sat.python import cp_model

from fakes import bux_csv, degiro_pdf, saxo_pdf, saxo_portfolio_pdf
from meerwaarde.advice import advise as real_advise
from meerwaarde.prices import Quote
from meerwaarde.web import app as web

KEY = "IE00TEST0001"


@pytest.fixture
def client(monkeypatch):
    on_date(monkeypatch, date(2026, 12, 17))
    return TestClient(web.create_app(), base_url="http://127.0.0.1")


def on_date(monkeypatch, day):
    monkeypatch.setattr(web, "advise", partial(real_advise, today=day))


def upload(client, *files):
    return client.post("/api/bestanden", files=[("files", f) for f in files]).json()


def advise(client, accounts, prices, **extra):
    return client.post("/api/berekening", json={"accounts": accounts, "prices": prices, **extra}).json()


def degiro_case(client, holdings=2000, ownership="gemeenschappelijk"):
    [account] = upload(client, ("t.pdf", degiro_pdf([
        ("11-05-2026", "VOORBEELD ETF", KEY, -500, "14,0000")])))["accounts"]
    account["holdings"] = {KEY: holdings}
    account["ownership"] = ownership
    return account


PRICES = {KEY: {"year_end": 10, "now": 15}}
EXACT = {"likelihood": 1, "margin": 0, "spread": 0}


def test_upload_returns_accounts_and_readable_messages(client):
    result = upload(client, ("bux.csv", bux_csv([("2026-01-02", "BUY", KEY, "Testfonds", "2", "100")])),
                    ("portefeuille.pdf", saxo_portfolio_pdf()), ("foto.txt", b"hallo"))
    assert [a["platform"] for a in result["accounts"]] == ["BUX"]
    assert [m["level"] for m in result["messages"]] == ["info", "fout"]


def test_damaged_pdf_does_not_crash(client):
    result = upload(client, ("stuk.pdf", b"%PDF-1.4 kapot"))
    assert result["messages"][0]["level"] == "fout"


def test_advice_uses_what_is_left_of_both_exemptions(client):
    # al gerealiseerd: 500 x 4 = 2.000; rest 18.000 = 3.600 stuks x 5, maar er zijn er 2.000
    result = advise(client, [degiro_case(client)], PRICES, settings=EXACT)
    assert result["problems"] == []
    [order] = result["orders"]
    assert (order["quantity"], float(order["gain"])) == (2000, 10000)
    assert [float(p["after"]["net"]) for p in result["partners"]] == [6000, 6000]


def test_ownership_changes_the_advice(client):
    result = advise(client, [degiro_case(client, ownership="partner_a")], PRICES, settings=EXACT)
    assert result["orders"][0]["quantity"] == 1600  # 8.000 over / 5
    assert [float(p["after"]["net"]) for p in result["partners"]] == [10000, 0]


def test_explanation_shows_the_calculation(client):
    text = " ".join(advise(client, [degiro_case(client)], PRICES, settings=EXACT)["orders"][0]["why"])
    assert "2.000 stuks van vóór 2026" in text
    assert "€ 10.000,00" in text
    assert "elk de helft" in text


def test_missing_price_and_wrong_quantity_are_reported_together(client):
    first = degiro_case(client)
    second = {**degiro_case(client, holdings=5), "id": "tweede", "label": "Tweede"}
    second["trades"] = [{"instrument": KEY, "date": "2026-02-01", "quantity": 10, "price": 12}]
    result = advise(client, [first, second], {KEY: {"year_end": None, "now": 15}})
    assert len(result["problems"]) == 2
    assert result["orders"] == []


def test_evidence_file_lists_every_sale(client):
    result = advise(client, [degiro_case(client)], PRICES)
    rows = list(csv.DictReader(io.StringIO(result["evidence_csv"]), delimiter=";"))
    assert [(r["datum"], r["aantal"], r["meerwaarde_eur"]) for r in rows] == [("2026-05-11", "500", "2000,00")]


def test_foreign_accounts_are_mentioned_for_the_tax_return(client):
    notes = " ".join(advise(client, [degiro_case(client)], PRICES)["tax_return"]["notes"])
    assert "DEGIRO" in notes


def test_coming_back_in_2027_gives_the_final_amounts_of_2026(client, monkeypatch):
    # 2026: 500 x 4 = 2.000 winst. De verkoop van 2027 hoort bij de volgende aangifte.
    account = degiro_case(client)
    account["trades"].append({"instrument": KEY, "date": "2027-02-01", "quantity": -100, "price": 20})
    on_date(monkeypatch, date(2027, 5, 1))
    result = advise(client, [account], PRICES, settings=EXACT)
    assert result["orders"] == []
    assert [float(p["after"]["net"]) for p in result["partners"]] == [1000, 1000]
    assert [s["date"] for s in result["sales"]] == ["2026-05-11"]
    assert "2027-02-01" not in result["evidence_csv"]
    assert "2026 is voorbij" in result["summary"]


def test_split_without_known_ratio_blocks_the_advice(client):
    [account] = upload(client, ("saxo.pdf", saxo_pdf("Pot", "11111/2222222EUR", [
        ("Voorbeeld Wereld\nUCITS ETF", KEY, "VBLD:xpar", "EUR", "30-nov-2026", "100", "1,0000", "8,0", "11,0", "*")],
        [("23-feb-2026", "ETF", "Voorbeeld Wereld\nUCITS ETF", "EUR", "Stock split", "-", "0,000", "-", "0,00", "0")],
    )))["accounts"]
    problems = advise(client, [account], PRICES)["problems"]
    assert "split" in problems[0]
    prices = {KEY: {**PRICES[KEY], "splits": [{"date": "2026-02-23", "ratio": 25}]}}
    assert advise(client, [account], prices)["problems"] == []


def test_current_prices_are_not_needed_for_the_return_in_2027(client, monkeypatch):
    on_date(monkeypatch, date(2027, 4, 1))
    result = advise(client, [degiro_case(client)], {KEY: {"year_end": 10}})
    assert result["problems"] == [] and float(result["partners"][0]["after"]["net"]) == 1000  # de helft van 500 x 4


def test_prices_endpoint_returns_quotes_per_key(client, monkeypatch):
    monkeypatch.setattr(web, "lookup", lambda instrument, http, expected=None, early=None: Quote(
        year_end=10, now=15, source="test") if instrument.key == KEY else None)
    body = {"instruments": [{"key": KEY, "name": "a"}, {"key": "weg", "name": "b"}], "expected": {KEY: {"price": "14", "date": "2026-05-11"}}}
    assert list(client.post("/api/koersen", json=body).json()) == [KEY]


def test_other_websites_cannot_reach_the_local_server():
    foreign = TestClient(web.create_app(), base_url="http://kwaadaardig.example")
    assert foreign.get("/").status_code == 400


def test_stock_exchange_tax_is_taken_from_the_name_or_another_account(client):
    # DEGIRO toont geen beurstaks; een ETF betaalt 0,12% en geen 0,35%
    assert advise(client, [degiro_case(client)], PRICES)["positions"][0]["tob"] == "0.0012"
    account = degiro_case(client)
    account["instruments"][KEY]["name"] = "Zonder Aanduiding"
    other = {**account, "id": "bux", "platform": "BUX", "trades": [], "holdings": {KEY: 1},
             "instruments": {KEY: {**account["instruments"][KEY], "tob": "0.0132"}}}
    assert {p["tob"] for p in advise(client, [account, other], PRICES)["positions"]} == {"0.0132"}


def test_many_small_purchases_are_summarised_in_the_explanation(client):
    account = degiro_case(client, holdings=100)
    account["trades"] = [{"instrument": KEY, "date": f"2026-0{m}-01", "quantity": 20, "price": 10} for m in range(1, 6)]
    why = advise(client, [account], PRICES, settings=EXACT)["orders"]
    assert why == []  # 500 euro winst: de extra vrijstelling van volgend jaar is meer waard
    account["trades"] = [{**t, "quantity": 2000} for t in account["trades"]]
    account["holdings"] = {KEY: 10000}
    why = advise(client, [account], PRICES, settings=EXACT)["orders"][0]["why"]
    assert any("4.000 stuks gekocht sinds 2026, in 2 aankopen" in line and "€ 20.000,00" in line for line in why)
    assert len(why) == 4


def test_taking_a_loss_above_the_exemption_is_explained_as_such(client):
    winner = degiro_case(client, holdings=0, ownership="partner_a")
    winner["trades"][0]["quantity"] = -3000  # 12.000 euro winst: 2.000 belastbaar
    loser = {**degiro_case(client, ownership="partner_a"), "id": "verlies", "label": "Verlies", "trades": [],
             "holdings": {"V": 1000}, "instruments": {"V": {"key": "V", "name": "Verliezer ETF"}}}
    result = advise(client, [winner, loser], {**PRICES, "V": {"year_end": 20, "now": 12}})
    assert result["orders"][0]["kind"] == "verlies"
    assert "verlies" in result["summary"] and "€ 200 " in result["summary"]  # van 200 euro belasting naar 0
    assert "vastklikken" not in result["summary"]


def test_an_account_named_after_its_platform_is_not_named_twice(client):
    result = advise(client, [degiro_case(client)], PRICES)
    assert {p["account_label"] for p in result["positions"]} == {"DEGIRO"}
    other = {**degiro_case(client), "platform": "Saxo BE", "label": "Spaarpot"}
    assert {p["account_label"] for p in advise(client, [other], PRICES)["positions"]} == {"Saxo BE – Spaarpot"}


def test_a_fund_is_recognised_by_its_issuer_when_the_name_omits_etf(client):
    # DEGIRO schrijft "ISHARES CORE S&P 500", zonder ETF of UCITS
    account = degiro_case(client)
    account["instruments"][KEY]["name"] = "ISHARES CORE S&P 500"
    assert advise(client, [account], PRICES)["positions"][0]["tob"] == "0.0012"
    account["instruments"][KEY]["name"] = "Invesco Ltd"  # een aandeel
    assert advise(client, [account], PRICES)["positions"][0]["tob"] == "0.0035"


def test_saxo_belgium_adds_a_currency_fee_outside_the_euro(client):
    def costs(currency):
        account = degiro_case(client) | {"platform": "Saxo BE", "fixed_fee": "0", "percent_fee": "0"}
        account["instruments"][KEY]["currency"] = currency
        [order] = advise(client, [account], {KEY: {**PRICES[KEY], "tob": "0"}}, settings=EXACT)["orders"]
        return float(order["costs"]) / float(order["amount"])
    assert costs("EUR") == 0
    assert costs("USD") == pytest.approx(2 * 0.0025)  # verkopen en terugkopen


def test_headline_rounds_to_whole_euros(client):
    summary = advise(client, [degiro_case(client)], PRICES)["summary"]
    assert summary.startswith("€ 10.000 winst belastingvrij vastklikken kost")  # een berekening, geen opdracht
    assert "," not in summary  # kosten zijn een schatting, dus geen centen


def test_explanation_says_when_a_higher_historical_price_is_lost(client):
    account = degiro_case(client, holdings=3000)
    account["trades"] = [{"instrument": KEY, "date": "2026-03-01", "quantity": 2990, "price": 8}]
    prices = {KEY: {**PRICES[KEY], "historical": {"gemeenschappelijk": 17}}}  # 10 oude stukken: waarde 10, ooit gekocht aan 17, nu 15
    [order] = advise(client, [account], prices, settings=EXACT)["orders"]
    assert order["quantity"] == 10 + 2857
    # 2.857 x 7 = 19.999 winst, min 10 x 2 omdat de aankoopprijs van 17 na de terugkoop niet meer telt
    assert "€ 1.997,90" in order["why"][-2]
    assert "vervalt" in order["why"][-1] and "€ 17,0000" in order["why"][-1]


@pytest.mark.parametrize("historical, cost, reason", [
    (None, "10", "slotkoers van 31/12/2025"),
    (12, "12", "aankoopprijs van vóór 2026"),
    (20, None, "de aankoopprijs van vóór 2026 is hoger"),  # dan is er geen winst, maar ook geen verlies
])
def test_explanation_and_evidence_show_the_cost_that_was_used(client, historical, cost, reason):
    account = degiro_case(client, holdings=3000)
    account["trades"].append({"instrument": KEY, "date": "2026-03-01", "quantity": 2990, "price": 8})
    # 510 oude stukken: 500 verkocht aan 14 in mei, nu nog 10
    result = advise(client, [account], {KEY: {**PRICES[KEY], "historical": {"gemeenschappelijk": historical}}}, settings=EXACT)
    [order] = result["orders"]
    old = next(line for line in order["why"] if line.startswith("10 stuks van vóór 2026"))
    assert f"− € {cost or 15},0000" in old and reason in old
    [row] = csv.DictReader(io.StringIO(result["evidence_csv"]), delimiter=";")
    assert f"500 x {cost or 14}.0000" in row["berekening"] and reason in row["berekening"]
    assert row["aanschaffingswaarde_eur"] == f"{500 * int(cost or 14)},00"


def test_each_partner_has_their_own_historical_price(client):
    # de wet neemt het gemiddelde per belastingplichtige, dus niet per rekening (rn. 168)
    accounts = [{**degiro_case(client, ownership=owner), "id": owner} for owner in ("partner_a", "partner_b")]
    prices = {KEY: {**PRICES[KEY], "historical": {"partner_a": 12, "partner_b": 13}}}
    sales = advise(client, accounts, prices)["sales"]
    assert [float(s["gain"]) for s in sales] == [1000, 500]  # 500 x (14 - 12) en 500 x (14 - 13)


def test_headline_separates_profit_and_loss_of_different_partners(client):
    seller = degiro_case(client, holdings=0, ownership="partner_a")
    seller["trades"][0]["quantity"] = -3000  # 12.000 euro winst voor A: 2.000 belastbaar
    loser = {**seller, "id": "verlies", "label": "Verlies", "trades": [], "holdings": {"V": 1000},
             "instruments": {"V": {"key": "V", "name": "Verliezer ETF"}}}
    winner = {**degiro_case(client, ownership="partner_b"), "id": "winst", "label": "Winst", "trades": []}
    result = advise(client, [seller, loser, winner], {**PRICES, "V": {"year_end": 20, "now": 12}},
                    settings={**EXACT, "likelihood": 0.5})
    assert {o["kind"] for o in result["orders"]} == {"winst", "verlies"}
    assert "€ 2.000 verlies" in result["summary"] and "belasting met € 200" in result["summary"]
    assert "€ 10.000 winst" in result["summary"] and "tot € 1.000" in result["summary"]


def test_a_plan_that_is_not_proven_optimal_says_so(client, monkeypatch):
    solve = cp_model.CpSolver.solve
    assert "bewijzen" not in advise(client, [degiro_case(client)], PRICES)["summary"]
    monkeypatch.setattr(cp_model.CpSolver, "solve", lambda self, model: solve(self, model) and cp_model.FEASIBLE)
    assert "bewijzen" in advise(client, [degiro_case(client)], PRICES)["summary"]
    nothing = {KEY: {"year_end": 10, "now": 10}}
    assert "bewijzen" in advise(client, [degiro_case(client)], nothing)["summary"]


def test_an_assumed_fund_rate_is_flagged_on_the_order_with_its_consequence(client):
    # DEGIRO toont geen tarief. 2.000 x 15 = 30.000 euro: aan 1,32% kosten verkoop en terugkoop samen 792 euro.
    [order] = advise(client, [degiro_case(client)], PRICES, settings=EXACT)["orders"]
    assert "0,12%" in order["warning"] and "1,32%" in order["warning"] and "€ 792" in order["warning"]
    assert "loont" not in order["warning"]  # 1.000 euro besparing blijft meer dan 792 euro
    [order] = advise(client, [degiro_case(client)], {KEY: {"year_end": 12, "now": 15}}, settings=EXACT)["orders"]
    assert "loont dit order niet" in order["warning"]  # 2.000 x 3 = 6.000 winst bespaart 600 euro, minder dan 792


def test_a_known_rate_is_not_flagged(client):
    prices = {KEY: {**PRICES[KEY], "tob": "0.0012"}}
    assert advise(client, [degiro_case(client)], prices, settings=EXACT)["orders"][0]["warning"] is None


def test_stock_exchange_tax_overview(client):
    # issue 1: 2.000 x 15 = 30.000 euro, 0,12% bij verkoop en nog eens bij terugkoop
    tax = advise(client, [degiro_case(client)], PRICES, settings=EXACT)["stock_tax"]
    [row] = tax["rows"]
    assert [float(row[k]) for k in ("amount", "rate", "sale", "rebuy", "total")] == [30000, 0.0012, 36, 36, 72]
    assert row["withheld"] is True
    assert tax["to_declare"] == "0"


def test_stock_exchange_tax_to_declare_yourself(client):
    account = {**degiro_case(client), "platform": "Saxo NL", "label": "Spaarpot"}
    tax = advise(client, [account], PRICES, settings=EXACT)["stock_tax"]
    assert tax["rows"][0]["withheld"] is False
    assert (float(tax["to_declare"]), tax["deadline"]) == (72, "2027-02-26")


def test_a_locked_order_stays_and_the_next_plan_differs(client):
    accounts = [degiro_case(client), {**degiro_case(client), "id": "twee", "label": "Twee"}]
    first = advise(client, accounts, PRICES, settings=EXACT)
    [kept, other] = [{k: o[k] for k in ("account", "instrument", "quantity")} for o in first["orders"]]
    second = advise(client, accounts, PRICES, settings=EXACT, locked=[kept], shown=[[kept, other]])
    assert [{k: o[k] for k in kept} for o in second["orders"]] == [kept]
    assert float(second["totals"]["value"]) < float(first["totals"]["value"])
    nothing = advise(client, accounts, PRICES, settings=EXACT, shown=[[kept], [other], [kept, other]])
    assert nothing["orders"] == [] and "niets doen" in nothing["summary"]


@pytest.mark.parametrize("lock", [{"quantity": 2001}, {"account": "weg"}, {"instrument": "weg"}])
def test_a_lock_that_no_longer_fits_is_released(client, lock):
    account = degiro_case(client)
    lock = {"account": account["id"], "instrument": KEY, "quantity": 2000} | lock
    result = advise(client, [account], PRICES, settings=EXACT, locked=[lock])
    assert result["released"] == [lock]
    assert [o["quantity"] for o in result["orders"]] == [2000]


def test_a_locked_order_above_the_exemption_says_that_you_pay_tax(client):
    account = degiro_case(client)  # 500 x 4 verkocht + 2.000 x 10 vastgezet = 22.000 euro winst: elk 1.000 te veel
    lock = {"account": account["id"], "instrument": KEY, "quantity": 2000}
    result = advise(client, [account], {KEY: {"year_end": 10, "now": 20}}, settings=EXACT, locked=[lock])
    assert "€ 200 belasting" in result["summary"] and "belastingvrij" not in result["summary"]
    why = " ".join(result["orders"][0]["why"])
    assert "boven" in why and "past binnen" not in why


def test_a_loss_beside_a_locked_gain_never_lowers_the_tax_by_a_negative_amount(client):
    account = degiro_case(client, holdings=3000)  # elk 2.000 euro winst + 10.000 uit de vastgezette order
    loser = {**degiro_case(client), "id": "verlies", "label": "Verlies", "trades": [],
             "holdings": {"V": 50}, "instruments": {"V": {"key": "V", "name": "Verliezer ETF"}}}
    locked = [{"account": account["id"], "instrument": KEY, "quantity": 2000},
              {"account": "verlies", "instrument": "V", "quantity": 50}]
    prices = {KEY: {"year_end": 10, "now": 20}, "V": {"year_end": 20, "now": 12}}
    summary = advise(client, [account, loser], prices, locked=locked)["summary"]
    assert "€ 400 verlies nemen in 2026 kost" in summary and "dat kost in 2026 € 160 belasting" in summary


@pytest.mark.parametrize("places, expected", [
    ({}, "abc"),  # niets vast: in de volgorde van de rekeningen
    ({"c": 0}, "cab"), ({"c": 1}, "acb"), ({"a": 1}, "bac"), ({"a": 2}, "bca"),
    ({"b": 0, "c": 1}, "bca"), ({"a": 2, "c": 0}, "cba"), ({"a": 1, "b": 2}, "cab"),
    ({"b": 9}, "acb")])  # minder orders dan de plaats waar ze stond: dan zo laag mogelijk
def test_a_locked_order_stays_where_it_was_on_the_page(client, places, expected):
    accounts = [{**degiro_case(client, holdings=500), "id": name, "label": name, "trades": []} for name in "abc"]
    locked = [{"account": name, "instrument": KEY, "quantity": 500, "place": place} for name, place in places.items()]
    prices = {KEY: {"year_end": 5, "now": 15}}  # elke rekening 5.000 euro winst: alle drie verkopen
    result = advise(client, accounts, prices, settings=EXACT, locked=locked)
    assert "".join(o["account"] for o in result["orders"]) == expected
    assert [r["account_label"][-1] for r in result["stock_tax"]["rows"]] == list(expected)
