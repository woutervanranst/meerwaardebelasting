"""IBKR. Alle gegevens zijn verzonnen."""
from datetime import date, time
from decimal import Decimal as D

import pytest
from fakes import ibkr_csv, ibkr_position, ibkr_trade
from meerwaarde.adapters import NotNeeded, UnknownFile, read_file


def test_ibkr_reads_eur_executions_without_costs():
    [account] = read_file("ibkr.csv", ibkr_csv([
        ibkr_trade("2026-01-02;093005", "BUY", "10", "101.25"),
        ibkr_trade("2026-05-11;153000", "SELL", "4", "120.5"),
    ]))
    assert (account.id, account.platform, account.label) == ("U0000001", "IBKR", "Interactive Brokers")
    instrument = account.instruments["IE00TEST0001"]
    assert (instrument.isin, instrument.name, instrument.currency) == ("IE00TEST0001", "TESTFONDS WERELD", "EUR")
    assert [(t.instrument, t.date, t.at, t.quantity, t.price) for t in account.trades] == [
        ("IE00TEST0001", date(2026, 1, 2), time(9, 30, 5), D(10), D("101.25")),
        ("IE00TEST0001", date(2026, 5, 11), time(15, 30), D(-4), D("120.5"))]


def test_ibkr_takes_holdings_from_the_open_positions():
    [account] = read_file("ibkr.csv", ibkr_csv(
        trades=[ibkr_trade("2026-01-02", "BUY", "5", "100"),
                ibkr_trade("2026-02-02", "BUY", "3", "50", isin="IE00TEST0002", name="VERKOCHT FONDS"),
                ibkr_trade("2026-03-02", "SELL", "3", "55", isin="IE00TEST0002", name="VERKOCHT FONDS")],
        positions=[ibkr_position("12"),
                   ibkr_position("7.5", isin="IE00TEST0003", name="OUD FONDS")]))
    assert account.holdings_known is True
    assert account.holdings == {"IE00TEST0001": D(12), "IE00TEST0002": D(0), "IE00TEST0003": D("7.5")}
    assert account.instruments["IE00TEST0003"].name == "OUD FONDS"


def test_ibkr_gives_one_account_per_account_id():
    accounts = read_file("ibkr.csv", ibkr_csv(
        trades=[ibkr_trade("2026-01-02", "BUY", "5", "100"),
                ibkr_trade("2026-01-05", "BUY", "2", "101", account="U0000002")],
        positions=[ibkr_position("5"), ibkr_position("2", account="U0000002")]))
    assert [(a.id, a.label) for a in accounts] == [
        ("U0000001", "Interactive Brokers U0000001"), ("U0000002", "Interactive Brokers U0000002")]
    assert [a.holdings["IE00TEST0001"] for a in accounts] == [D(5), D(2)]
    assert [[t.quantity for t in a.trades] for a in accounts] == [[D(5)], [D(2)]]


def test_ibkr_extra_sections_change_nothing():
    trades = [ibkr_trade("2026-01-02", "BUY", "5", "100")]
    positions = [ibkr_position("5")]
    assert (read_file("ibkr.csv", ibkr_csv(trades, positions, extra_sections=True))
            == read_file("ibkr.csv", ibkr_csv(trades, positions)))


def test_ibkr_counts_only_execution_rows():
    [account] = read_file("ibkr.csv", ibkr_csv([
        ibkr_trade("2026-01-02;093005", "BUY", "10", "101.25", IBOrderID="1", LevelOfDetail="ORDER"),
        ibkr_trade("2026-01-02;093005", "BUY", "10", "101.25", IBOrderID="1"),
    ]))
    assert [(t.quantity, t.price) for t in account.trades] == [(D(10), D("101.25"))]


def test_ibkr_counts_one_order_as_one_trade():
    [account] = read_file("ibkr.csv", ibkr_csv([
        ibkr_trade("2026-03-02;153000", "SELL", "1", "112", IBOrderID="7"),
        ibkr_trade("2026-03-02;152958", "SELL", "3", "108", IBOrderID="7"),
        ibkr_trade("2026-03-02;160000", "SELL", "2", "110", IBOrderID="8"),
    ]))
    assert [(t.date, t.at, t.quantity, t.price) for t in account.trades] == [
        (date(2026, 3, 2), time(15, 29, 58), D(-4), D(109)),
        (date(2026, 3, 2), time(16), D(-2), D(110))]


def test_ibkr_orders_trades_by_date_and_time():
    [account] = read_file("ibkr.csv", ibkr_csv([
        ibkr_trade("2026-05-11;100000", "SELL", "4", "120"),
        ibkr_trade("2026-01-02;160000", "BUY", "2", "101", isin="IE00TEST0002"),
        ibkr_trade("2026-01-02;093000", "BUY", "10", "100"),
    ]))
    assert [(t.date, t.at) for t in account.trades] == [
        (date(2026, 1, 2), time(9, 30)), (date(2026, 1, 2), time(16)), (date(2026, 5, 11), time(10))]


@pytest.mark.parametrize("listing, exchange", [
    ("IBIS", "xetr"), ("IBIS2", "xetr"), ("AEB", "xams"), ("SBF", "xpar"), ("ENEXT.BE", "xbru"),
    ("BVME", "xmil"), ("BVME.ETF", "xmil"), ("LSE", "xlon"), ("LSEETF", "xlon"),
    ("NYSE", "xnys"), ("NASDAQ", "xnas")])
def test_ibkr_gives_the_ticker_of_the_listing_exchange(listing, exchange):
    [account] = read_file("ibkr.csv", ibkr_csv([ibkr_trade("2026-01-02", "BUY", "5", "100", ListingExchange=listing)]))
    assert account.instruments["IE00TEST0001"].symbol == f"TEST:{exchange}"


def test_ibkr_leaves_ticker_and_beurstaks_open_for_an_unknown_exchange():
    [account] = read_file("ibkr.csv", ibkr_csv([ibkr_trade("2026-01-02", "BUY", "5", "100", ListingExchange="ONBEKEND")]))
    instrument = account.instruments["IE00TEST0001"]
    assert (instrument.symbol, instrument.tob) == (None, None)


def test_ibkr_converts_usd_trades_at_the_eur_rate_of_the_day_and_keeps_eur_prices():
    [account] = read_file("ibkr.csv", ibkr_csv(
        trades=[ibkr_trade("2026-03-02", "BUY", "5", "110", CurrencyPrimary="USD", FXRateToBase="1"),
                ibkr_trade("2026-03-03", "BUY", "5", "101.25")],
        rates=[("2026-03-02", "EUR", "1.1"), ("2026-03-02", "GBP", "1.35"), ("2026-03-03", "EUR", "1.3")]))
    assert [t.price for t in account.trades] == [D(100), D("101.25")]


def test_ibkr_needs_no_eur_rate_with_eur_as_base_currency():
    [account] = read_file("ibkr.csv", ibkr_csv(
        trades=[ibkr_trade("2026-03-02", "BUY", "5", "110", CurrencyPrimary="USD", FXRateToBase="0.9")],
        rates=[("2026-03-02", "USD", "0.9")], base="EUR"))
    assert [t.price for t in account.trades] == [D(99)]


def test_ibkr_uses_the_latest_earlier_rate_for_a_day_without_one():
    [account] = read_file("ibkr.csv", ibkr_csv(
        trades=[ibkr_trade("2026-03-07", "BUY", "5", "110", CurrencyPrimary="USD", FXRateToBase="1")],
        rates=[("2026-03-05", "EUR", "1.25"), ("2026-03-06", "EUR", "1.1"), ("2026-03-09", "EUR", "1.3")]))
    assert [t.price for t in account.trades] == [D(100)]
    assert account.warnings == []


def test_ibkr_warns_when_the_rate_comes_from_a_later_date():
    usd = dict(CurrencyPrimary="USD", FXRateToBase="1")
    [account] = read_file("ibkr.csv", ibkr_csv(
        trades=[ibkr_trade("2026-01-01;100000", "BUY", "5", "110", **usd),
                ibkr_trade("2026-01-01;110000", "BUY", "5", "121", **usd),
                ibkr_trade("2026-01-01;120000", "BUY", "5", "7", isin="IE00TEST0002", name="EUROFONDS")],
        rates=[("2026-01-05", "EUR", "1.3"), ("2026-01-02", "EUR", "1.1")]))
    assert [t.price for t in account.trades] == [D(100), D(110), D(7)]
    assert account.warnings == [
        "TESTFONDS WERELD: geen wisselkoers op of vóór 01/01/2026, dus omgerekend met die van 02/01/2026. "
        "Kijk die verrichting na."]


def test_ibkr_passes_its_latest_prices_on_in_euro():
    [account] = read_file("ibkr.csv", ibkr_csv(
        positions=[ibkr_position("5", "110", CurrencyPrimary="USD", FXRateToBase="1"),
                   ibkr_position("2", "101.25", isin="IE00TEST0002", name="EUROFONDS")],
        rates=[("2026-12-16", "EUR", "1.1")]))
    assert account.last_prices == {"IE00TEST0001": D(100), "IE00TEST0002": D("101.25")}


@pytest.mark.parametrize("code, section", [
    ("POST", "Open Positions"), ("TRNT", "Trades"), ("RATE", "Conversion Rates")])
def test_ibkr_names_a_missing_section(code, section):
    content = ibkr_csv([ibkr_trade("2026-01-02", "BUY", "5", "100")], [ibkr_position("5")], without=[code])
    with pytest.raises(UnknownFile, match=f"ibkr.csv.*ontbreekt: {section}\\. .*README"):
        read_file("ibkr.csv", content)


def test_ibkr_names_every_missing_section():
    content = ibkr_csv([ibkr_trade("2026-01-02", "BUY", "5", "100")], without=["POST", "RATE"])
    with pytest.raises(UnknownFile, match="ontbreekt: Open Positions, Conversion Rates\\."):
        read_file("ibkr.csv", content)


def test_ibkr_accepts_sections_without_data():
    [account] = read_file("ibkr.csv", ibkr_csv([ibkr_trade("2026-01-02", "BUY", "5", "100")]))
    assert account.holdings == {"IE00TEST0001": D(0)}


def test_ibkr_activity_statement_is_not_needed():
    content = ('Statement,Header,Field Name,Field Value\n'
               'Statement,Data,BrokerName,Interactive Brokers\n'
               'Statement,Data,Title,Activity Statement\n').encode("utf-8-sig")
    with pytest.raises(NotNeeded, match="activiteit.csv.*Flex Query"):
        read_file("activiteit.csv", content)


def test_ibkr_skips_currency_conversions_silently():
    [account] = read_file("ibkr.csv", ibkr_csv([
        ibkr_trade("2026-01-02", "BUY", "5", "100"),
        ibkr_trade("2026-01-05", "SELL", "500", "1.1", isin="", name="EUR.USD", AssetClass="CASH"),
    ]))
    assert [t.instrument for t in account.trades] == ["IE00TEST0001"]
    assert list(account.instruments) == ["IE00TEST0001"]
    assert account.warnings == []


def test_ibkr_warns_once_per_instrument_about_option_trades():
    option = {"isin": "", "name": "TEST 20MAR26 100 C", "AssetClass": "OPT"}
    [account] = read_file("ibkr.csv", ibkr_csv([
        ibkr_trade("2026-01-02", "BUY", "1", "2.5", **option),
        ibkr_trade("2026-03-20", "SELL", "1", "0", TransactionType="BookTrade", **option),
        ibkr_trade("2026-04-01", "BUY", "1", "3", isin="", name="TEST 19JUN26 90 P", AssetClass="OPT"),
    ]))
    assert (account.trades, account.instruments, account.holdings) == ([], {}, {})
    assert account.warnings == [
        "TEST 20MAR26 100 C: dit is geen aandeel of ETF (OPT), dus ik reken het niet mee. Reken dit zelf na.",
        "TEST 19JUN26 90 P: dit is geen aandeel of ETF (OPT), dus ik reken het niet mee. Reken dit zelf na."]


def test_ibkr_warns_about_an_open_option_position():
    option = {"isin": "", "name": "TEST 18DEC26 100 C", "AssetClass": "OPT"}
    [account] = read_file("ibkr.csv", ibkr_csv(
        trades=[ibkr_trade("2026-01-02", "BUY", "1", "2.5", **option)],
        positions=[ibkr_position("1", **option)]))
    assert (account.instruments, account.holdings) == ({}, {})
    assert [w.split(":")[0] for w in account.warnings] == ["TEST 18DEC26 100 C"]


def test_ibkr_shows_the_warning_for_an_account_with_only_an_option_position():
    [account] = read_file("ibkr.csv", ibkr_csv(
        positions=[ibkr_position("1", isin="", name="TEST 18DEC26 100 C", AssetClass="OPT")]))
    assert (account.id, account.holdings) == ("U0000001", {})
    assert [w.split(":")[0] for w in account.warnings] == ["TEST 18DEC26 100 C"]


@pytest.mark.parametrize("asset_class", ["FUT", "CFD", "WAR", "BOND"])
def test_ibkr_warns_about_every_other_asset_class(asset_class):
    other = {"name": "TEST ANDERS", "AssetClass": asset_class}
    [account] = read_file("ibkr.csv", ibkr_csv(
        trades=[ibkr_trade("2026-01-02", "BUY", "1", "10", **other),
                ibkr_trade("2026-02-02", "BUY", "1", "11", **other)],
        positions=[ibkr_position("2", **other)]))
    assert (account.trades, account.instruments, account.holdings) == ([], {}, {})
    assert account.warnings == [
        f"TEST ANDERS: dit is geen aandeel of ETF ({asset_class}), dus ik reken het niet mee. Reken dit zelf na."]


def test_ibkr_counts_only_summary_rows_of_the_open_positions():
    [account] = read_file("ibkr.csv", ibkr_csv(positions=[
        ibkr_position("5", LevelOfDetail="LOT"), ibkr_position("7", LevelOfDetail="LOT"),
        ibkr_position("12")]))
    assert account.holdings == {"IE00TEST0001": D(12)}


def test_ibkr_counts_open_positions_without_level_of_detail_as_summary():
    [account] = read_file("ibkr.csv", ibkr_csv(positions=[ibkr_position("12")], position_level=False))
    assert account.holdings == {"IE00TEST0001": D(12)}


def test_ibkr_names_trades_that_are_not_at_execution_level():
    content = ibkr_csv([ibkr_trade("2026-01-02", "BUY", "5", "100", LevelOfDetail="ORDER")])
    with pytest.raises(UnknownFile, match="ibkr.csv.*Uitvoeringen.*Executions.*README"):
        read_file("ibkr.csv", content)


def test_ibkr_names_a_date_time_format_it_cannot_read():
    content = ibkr_csv([ibkr_trade("20260102;093005", "BUY", "5", "100")])
    with pytest.raises(UnknownFile, match=r"ibkr.csv.*20260102;093005.*yyyy-MM-dd;HHmmss.*README"):
        read_file("ibkr.csv", content)


def test_ibkr_counts_a_section_with_only_begin_and_end_as_present():
    lines = ibkr_csv([ibkr_trade("2026-01-02", "BUY", "5", "100")]).decode().splitlines()
    content = "\n".join(line for line in lines if not line.startswith('"HEADER","POST"')).encode()
    [account] = read_file("ibkr.csv", content)
    assert account.holdings == {"IE00TEST0001": D(0)}


@pytest.mark.parametrize("symbol", ["BRK B", "BP."])
def test_ibkr_gives_no_ticker_for_a_symbol_that_is_not_plain(symbol):
    [account] = read_file("ibkr.csv", ibkr_csv([ibkr_trade("2026-01-02", "BUY", "5", "100", Symbol=symbol,
                                                           ListingExchange="NYSE")]))
    assert account.instruments["IE00TEST0001"].symbol is None  # dan zoekt de app op ISIN


def test_ibkr_keeps_an_account_with_only_cash_rows():
    accounts = read_file("ibkr.csv", ibkr_csv(
        trades=[ibkr_trade("2026-01-02", "BUY", "5", "100", account="U0000002"),
                ibkr_trade("2026-01-05", "SELL", "500", "1.1", isin="", name="EUR.USD", AssetClass="CASH")],
        positions=[ibkr_position("5", account="U0000002"),
                   ibkr_position("900", isin="", name="EUR", AssetClass="CASH")]))
    assert [(a.id, a.label) for a in accounts] == [
        ("U0000002", "Interactive Brokers U0000002"), ("U0000001", "Interactive Brokers U0000001")]


def test_ibkr_reads_a_file_with_only_cash_rows():
    [account] = read_file("ibkr.csv", ibkr_csv(
        positions=[ibkr_position("900", isin="", name="EUR", AssetClass="CASH")]))
    assert (account.id, account.holdings, account.trades, account.warnings) == ("U0000001", {}, [], [])


@pytest.mark.parametrize("rates", [[], [("2026-03-02", "GBP", "1.35")]])
def test_ibkr_names_a_missing_eur_conversion_rate(rates):
    content = ibkr_csv(trades=[ibkr_trade("2026-03-02", "BUY", "5", "110", CurrencyPrimary="USD")], rates=rates)
    with pytest.raises(UnknownFile, match="ibkr.csv.*wisselkoers naar EUR.*Conversion Rates.*README"):
        read_file("ibkr.csv", content)


def test_ibkr_names_a_missing_eur_conversion_rate_for_a_position():
    content = ibkr_csv(positions=[ibkr_position("5", CurrencyPrimary="USD")])
    with pytest.raises(UnknownFile, match="ibkr.csv.*wisselkoers naar EUR"):
        read_file("ibkr.csv", content)
