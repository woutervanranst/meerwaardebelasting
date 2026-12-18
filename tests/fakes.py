"""Maakt verzonnen exports die er technisch uitzien als de echte. Bevat geen echte gegevens."""
import csv
import io

from reportlab.pdfgen.canvas import Canvas

BUX_COLUMNS = ["Transaction Time (CET)", "Transaction Category", "Transaction Type", "Transfer Type",
               "Transaction Amount", "Transaction Currency", "Cash Balance Amount", "Asset Id", "Asset Name",
               "Asset Quantity", "Asset Price", "Asset Currency", "Currency Pair", "Exchange Rate",
               "Profit And Loss Amount", "Profit And Loss Currency", "Dividend Currency",
               "Dividend Gross Amount", "Dividend Net Amount", "Dividend Tax Amount", "Transaction Description"]


def bux_csv(trades, tob="0.0012") -> bytes:
    out = io.StringIO()
    writer = csv.DictWriter(out, BUX_COLUMNS)
    writer.writeheader()
    writer.writerow({"Transaction Time (CET)": "2026-01-01 10:00:00.000000", "Transaction Category": "deposits",
                     "Transaction Type": "Sepa Deposit", "Transfer Type": "CASH_CREDIT",
                     "Transaction Amount": "1000.0", "Transaction Currency": "EUR"})
    for number, (day, side, isin, name, quantity, price, *order) in enumerate(trades):
        moment = day if " " in day else f"{day} 10:00:00.000000"
        amount = float(quantity) * float(price)
        cash = -amount if side == "BUY" else amount
        base = {"Transaction Time (CET)": moment, "Transaction Currency": "EUR",
                "Asset Id": isin, "Asset Name": name}
        trade = {"Transaction Category": "trades", "Asset Quantity": quantity, "Asset Price": price,
                 "Transaction Description": f"Order Partial Id: {order[0] if order else f'order-{number} - 1'}",
                 "Asset Currency": "EUR", "Transaction Type": "Buy Trade" if side == "BUY" else "Sell Trade"}
        writer.writerow({**base, **trade, "Transaction Amount": cash,
                         "Transfer Type": "CASH_DEBIT" if side == "BUY" else "CASH_CREDIT"})
        writer.writerow({**base, "Transaction Category": "tax", "Transaction Type": "Tob",
                         "Transfer Type": "CASH_DEBIT", "Transaction Amount": -round(amount * float(tob), 2)})
        writer.writerow({**base, **trade, "Transaction Amount": -cash, "Transfer Type": f"ASSET_TRADE_{side}"})
    return out.getvalue().encode()


IBKR_INSTRUMENT = ["ClientAccountID", "CurrencyPrimary", "FXRateToBase", "AssetClass", "Symbol",
                   "Description", "ISIN", "ListingExchange"]
IBKR_TRADES = IBKR_INSTRUMENT + ["DateTime", "TradeDate", "TransactionType", "Quantity", "TradePrice", "Taxes",
                                 "IBCommission", "Buy/Sell", "IBOrderID", "LevelOfDetail"]
IBKR_POSITIONS = IBKR_INSTRUMENT + ["ReportDate", "Quantity", "MarkPrice", "LevelOfDetail"]


def _ibkr_row(account, isin, name, columns) -> dict:
    return {"ClientAccountID": account, "CurrencyPrimary": "EUR", "FXRateToBase": "1.1", "AssetClass": "STK",
            "Symbol": "TEST", "Description": name, "ISIN": isin, "ListingExchange": "IBIS2", **columns}


def ibkr_trade(moment, side, quantity, price, isin="IE00TEST0001", name="TESTFONDS WERELD",
               account="U0000001", **columns) -> dict:
    """Eén uitvoering; `moment` is "2026-05-11" of "2026-05-11;153000". Extra argumenten overschrijven kolommen."""
    moment = moment if ";" in moment else f"{moment};100000"
    return _ibkr_row(account, isin, name, {
        "DateTime": moment, "TradeDate": moment[:10], "TransactionType": "ExchTrade",
        "Quantity": quantity if side == "BUY" else f"-{quantity}", "TradePrice": price, "Taxes": "-0.5",
        "IBCommission": "-1.25", "Buy/Sell": side, "LevelOfDetail": "EXECUTION", **columns})


def ibkr_position(quantity, price="100", isin="IE00TEST0001", name="TESTFONDS WERELD",
                  account="U0000001", **columns) -> dict:
    return _ibkr_row(account, isin, name, {
        "ReportDate": "2026-12-16", "Quantity": quantity, "MarkPrice": price, "LevelOfDetail": "SUMMARY", **columns})


def ibkr_csv(trades=(), positions=(), rates=(), base="USD", extra_sections=False, without=(),
             position_level=True) -> bytes:
    """Activity Flex Query met header- en trailerrecords. rates: (datum, munt, koers naar de basismunt)"""
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    accounts = list(dict.fromkeys(row["ClientAccountID"] for row in [*positions, *trades]))

    def section(code, label, columns, rows):
        if code in without:
            return
        writer.writerow(["BOS", code, label])
        writer.writerow(["HEADER", code, *columns])
        for number, row in enumerate(rows):
            row = {"IBOrderID": f"{1000 + number}", **row}
            writer.writerow(["DATA", code, *(row.get(column, "") for column in columns)])
        writer.writerow(["EOS", code, len(rows)])

    writer.writerow(["BOF", accounts[0], "Voorbeeld", "AF"])
    for account in accounts:
        writer.writerow(["BOA", account])
        section("POST", "Position; trade date basis",
                IBKR_POSITIONS if position_level else IBKR_POSITIONS[:-1],
                [row for row in positions if row["ClientAccountID"] == account])
        section("TRNT", "Trades; trade date basis", IBKR_TRADES,
                [row for row in trades if row["ClientAccountID"] == account])
        section("RATE", "Conversion Rates", ["Date/Time", "FromCurrency", "ToCurrency", "Rate"],
                [{"Date/Time": day, "FromCurrency": currency, "ToCurrency": base, "Rate": rate}
                 for day, currency, rate in rates])
        if extra_sections:
            other = [_ibkr_row(account, "IE00TEST0009", "ANDER FONDS", {"Quantity": "1", "Amount": "12.5"})]
            section("CTRN", "Cash Transactions", IBKR_INSTRUMENT + ["Quantity", "Amount", "Type"], other)
            section("SECU", "Security Information", IBKR_INSTRUMENT[1:], other)
        writer.writerow(["EOA", account])
    writer.writerow(["EOF", accounts[0]])
    return out.getvalue().encode()


def _canvas(size):
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=size)
    canvas.setTitle("VOORBEELD - verzonnen gegevens")
    return buffer, canvas


def _text(canvas, height, x, top, text, size=6):
    canvas.setFont("Helvetica", size)
    canvas.drawString(x, height - top - size, str(text))


def degiro_pdf(trades) -> bytes:
    width, height = 802, 565
    buffer, canvas = _canvas((width, height))
    _text(canvas, height, 20, 40, "VOORBEELD - verzonnen gegevens", 9)
    _text(canvas, height, 20, 60, "Transacties van 01-01-2026 t/m 16-12-2026", 9)
    top = 110
    columns = [20, 60, 85, 200, 260, 290, 340, 380, 440, 500, 550, 590, 640]
    for x, title in zip(columns, ["Datum", "Tijd", "Product", "ISIN", "Beurs", "Plaats", "Aantal", "Koers",
                                  "Lokale waarde", "Waarde EUR", "Wisselkoers", "Kosten", "Totaal EUR"]):
        _text(canvas, height, x, 90, title)
    for day, name, isin, quantity, price, *time in trades:
        cells = [day, *(time or ["12:55"]), name, isin, "XET", "XETA", quantity, f"{price} EUR", "1,00 EUR", "1,00",
                 "0,0000", "-3,00", "1,00"]
        for x, cell in zip(columns, cells):
            _text(canvas, height, x, top, cell)
        _text(canvas, height, 85, top + 8, "UCITS ETF (ACC)")
        top += 22
    _text(canvas, height, 20, 520, "flatexDEGIRO Bank Dutch Branch, handelend onder de naam DEGIRO")
    canvas.save()
    return buffer.getvalue()


POSITION_X = [26, 106, 163, 231, 291, 351, 403, 489, 558, 627, 689, 749, 822]
TRADE_X = [26, 73, 120, 163, 209, 280, 333, 388, 439, 481, 532, 600, 650, 703, 752, 801]


def _grid(canvas, height, columns, rows, top, continued=False):
    """Tekent een tabel zoals Saxo: cellen met meerdere regels, gescheiden door dunne lijnen.
    Op een vervolgpagina staat de bovenste lijn er dubbel."""
    def line(y):
        for left, right in zip(columns, columns[1:]):
            canvas.rect(left, height - y - 0.2, right - left, 0.2, stroke=0, fill=1)
    line(top)
    if continued:
        line(top)
    for row in rows:
        size = 12 * max(str(cell).count("\n") + 1 for cell in row) + 6
        for left, cell in zip(columns, row):
            lines = str(cell).split("\n")
            offset = (size - 12 * len(lines)) / 2
            for index, text in enumerate(lines):
                _text(canvas, height, left + 2, top + offset + 12 * index + 3, text, 5)
        top += size
        line(top)


def saxo_pdf(name, account_id, positions, transactions, branch="BE", per_page=9, total=None) -> bytes:
    """positions: (naam, isin, symbool, munt, datum, aantal, wisselkoers, openingskoers, koers[, ster]), elk 1 euro waard
    transactions: (datum, product, naam, munt, type, aantal, koers, wisselkoers, boeking, kosten)"""
    width, height = 842, 595
    buffer, canvas = _canvas((width, height))

    def page(title):
        _text(canvas, height, 26, 20, title, 14)
        _text(canvas, height, 23, 560, f"Saxo Bank A/S {branch} Branch / Voorbeeldstraat 1", 6)
        _text(canvas, height, 528, 575, f"Rekening(en): {name} {account_id}", 6)

    _text(canvas, height, 200, 100, "Transactie- en saldorapport", 14)
    _text(canvas, height, 200, 130, "VOORBEELD - verzonnen gegevens", 10)
    _text(canvas, height, 200, 150, "Verslagperiode: 01-jan-2026 - 15-dec-2026", 10)
    page("Voorbeeld Belegger")
    canvas.showPage()

    rows = []
    for title, isin, symbol, currency, day, quantity, fx, opened, price, *star in positions:
        rows.append([f"{title}\n(ISIN: {isin}){' *' if star else ''}", symbol, "1000000001", currency, day,
                     quantity, fx, opened, price, "1,00%", "1,00", "1,00"])
    rows.append(["Totaal"] + ["-"] * 10 + [f"{len(positions) if total is None else total},00"])
    for start in range(0, len(rows), per_page):
        page(f"Posities - {name} ({account_id}), EUR")
        _grid(canvas, height, POSITION_X, rows[start:start + per_page], 170 if start else 240, continued=start > 0)
        canvas.showPage()

    page(f"Transacties - {name} ({account_id}), EUR")
    rows = [["Totaal"] + ["-"] * 14]
    for day, product, title, currency, kind, quantity, price, fx, booked, costs in transactions:
        rows.append([day, day, "2000000001", product, title, currency, kind, "-", quantity, price, fx, "-",
                     booked, costs, costs])
    _grid(canvas, height, TRADE_X, rows, 190)
    canvas.save()
    return buffer.getvalue()


def saxo_portfolio_pdf() -> bytes:
    buffer, canvas = _canvas((842, 595))
    _text(canvas, 595, 200, 100, "Portefeuillerapport", 14)
    _text(canvas, 595, 23, 560, "Saxo Bank A/S BE Branch", 6)
    canvas.save()
    return buffer.getvalue()
