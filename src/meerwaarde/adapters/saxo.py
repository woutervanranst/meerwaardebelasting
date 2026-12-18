"""Saxo België en Nederland (ook ex-BinckBank): het "Transactie- en saldorapport" als pdf.

De tabellen hebben dunne lijnen rond elke cel. Daarmee lezen we cellen met meerdere regels
betrouwbaar uit, zonder te gokken op de plaats van de tekst.
"""
import io
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal

import pdfplumber

from .. import tob
from ..models import Account, Instrument, Trade
from .base import NotNeeded, Upload, number
from .base import warn as _warn

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"], 1)}
TITLE = re.compile(r"^(Posities|Transacties|Gesloten posities)\s*-\s*(.+?)\s*\((\d+/\w+)\)", re.M)
ISIN = re.compile(r"\(ISIN:\s*([A-Z]{2}[A-Z0-9]{9}\d)\s*\)")
IGNORED = ("dividend", "lending", "coupon", "servicefee", "storting", "opname", "overigegebeurtenis", "rente")


def matches(upload: Upload) -> bool:
    return "Saxo Bank" in upload.text and (
        "saldorapport" in upload.text or "Portefeuillerapport" in upload.text)


def read(upload: Upload) -> list[Account]:
    if "Portefeuillerapport" in upload.text:
        raise NotNeeded(f"{upload.name}: dit portefeuillerapport is niet nodig. "
                        "Het Transactie- en saldorapport van dezelfde rekening volstaat.")
    branch = "NL" if "NL Branch" in upload.text else "BE"
    tables: dict[tuple[str, str], dict[str, list]] = defaultdict(lambda: defaultdict(list))
    with pdfplumber.open(io.BytesIO(upload.content)) as pdf:
        for page in pdf.pages:
            if title := TITLE.search(page.extract_text(x_tolerance=1.5) or ""):
                section, label, account_id = title.groups()
                tables[account_id, label][section].extend(_rows(page))
    return [_account(account_id, label, branch, sections["Posities"], sections["Transacties"])
            for (account_id, label), sections in tables.items()]


def _rows(page) -> list[list[str]]:
    """Alle tabelrijen van een pagina; elke rij is een lijst met de tekst per cel."""
    lines = defaultdict(set)  # op een vervolgpagina staat de bovenste lijn er dubbel
    for rect in page.rects:
        if rect["height"] < 2.5 and rect["width"] > 3 and rect["x0"] > 20:
            lines[round(rect["top"])].add((round(rect["x0"]), round(rect["x1"])))
    tops = sorted(top for top, cells in lines.items() if len(cells) >= 10)
    words = page.extract_words(x_tolerance=1)
    rows = []
    for top, bottom in zip(tops, tops[1:]):
        row = []
        for left, right in sorted(lines[top]):
            inside = [w for w in words if left <= (w["x0"] + w["x1"]) / 2 < right
                      and top <= (w["top"] + w["bottom"]) / 2 < bottom]
            row.append(" ".join(w["text"] for w in sorted(inside, key=lambda w: (round(w["top"]), w["x0"]))))
        rows.append(row)
    return rows


def _date(text: str) -> date | None:
    if found := re.fullmatch(r"(\d\d)-([a-z]{3})-(\d{4})", text):
        return date(int(found[3]), MONTHS[found[2]], int(found[1]))
    return None


def _normal(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _tob(row, branch: str) -> Decimal | None:
    """Het rapport toont enkel de totale kosten. Is dat minder dan 1,32%, dan betaalt een fonds zeker het lage tarief."""
    if not row[3].startswith("ETF"):
        return tob.OTHER
    if branch != "BE" or not row[6].startswith(("Koop", "Verkoop")):
        return None
    amount, costs = abs(number(row[8]) * number(row[9]) * number(row[10])), abs(number(row[13]))
    low, high = (tob.tob_amount(amount, rate) * Decimal("0.95") for rate in (tob.FUND, tob.REGISTERED_FUND))
    return tob.FUND if costs and low <= costs < high else None


def _account(account_id, label, branch, positions, transactions) -> Account:
    account = Account(id=account_id, platform=f"Saxo {branch}", label=label, holdings_known=True)
    keys: dict[str, str] = {}  # genormaliseerde naam -> sleutel
    received: dict[str, list] = defaultdict(list)

    totals, read = [], Decimal(0)
    for row in positions:
        if len(row) == 12 and row[0] == "Totaal" and row[11] != "-":
            totals.append(number(row[11]))
        if len(row) != 12 or not (opened := _date(row[4])):
            continue
        read += number(row[11])
        name = re.sub(r"\s+", " ", ISIN.sub("", row[0]).replace("*", "")).strip()
        isin = found[1] if (found := ISIN.search(row[0])) else None
        key = keys.setdefault(_normal(name), isin or _normal(name))
        quantity, fx = number(row[5]), number(row[6])
        account.instruments.setdefault(key, Instrument(
            key=key, isin=isin, name=name, symbol=row[1].replace(" ", ""), currency=row[3], tob=None))
        account.holdings[key] = account.holdings.get(key, Decimal(0)) + quantity
        account.last_prices[key] = number(row[8]) * fx
        received[key].append((opened, number(row[7]) * fx, "*" in row[0]))
    if totals and abs(sum(totals) - read) > 1:
        _warn(account, f"Volgens het rapport zijn je posities samen € {sum(totals):.0f} waard, maar ik lees er voor € {read:.0f}. "
                       "Kijk na welke positie ontbreekt; de berekening klopt anders niet.")

    expired, reinvested = [], defaultdict(list)
    for row in transactions:
        if len(row) != 15 or not (day := _date(row[0])) or row[3] in ("Kas", "Cash"):
            continue
        name, kind = row[4], row[6]
        compact = kind.lower().replace(" ", "")  # Saxo breekt lange woorden af: "Aandelensplitsin g"
        key = keys.setdefault(_normal(name), _normal(name))
        instrument = account.instruments.setdefault(key, Instrument(key=key, name=name, currency=row[5]))
        instrument.tob = instrument.tob or _tob(row, branch)
        if kind.startswith(("Koop", "Verkoop")):
            account.trades.append(Trade(instrument=key, date=day, quantity=number(row[8]), price=_price(row)))
        elif kind.startswith("Aflossing"):
            expired.append((key, day, number(row[12])))
        elif compact.startswith(("stocksplit", "aandelensplitsing")):
            account.split_dates[key] = day
        elif compact.startswith("herbeleggingsdividend"):
            reinvested[key].append(day)
        elif compact.startswith("kapitaaluitkering"):
            _warn(account, f"{name}: er was een kapitaaluitkering. De circulaire zegt niet of die je aankoopprijs verlaagt. "
                           "Ik reken daar niet mee.")
        elif kind.startswith("Afsplitsing"):
            _warn(account, f"{name}: er was een afsplitsing. Kijk de aankoopprijs zelf na.")
        elif not any(word in compact for word in IGNORED):
            _warn(account, f"{name}: onbekende verrichting '{kind}' op {day:%d/%m/%Y}. Kijk die zelf na.")

    account.trades.reverse()  # het rapport begint met de nieuwste verrichting en toont geen uur
    for key, day, proceeds in expired:
        quantity = sum((t.quantity for t in account.trades if t.instrument == key), Decimal(0))
        if quantity > 0:
            account.trades.append(Trade(instrument=key, date=day, quantity=-quantity,
                                        price=proceeds / quantity, note="afgelopen of uitgestopt"))
            _warn(account, f"{account.instruments[key].name}: afgelopen op {day:%d/%m/%Y}. Het rapport toont niet hoeveel stuks "
                           f"dat waren. Ik tel de {quantity.normalize():f} stuks die je in 2026 kocht; had je er ook van vóór 2026, "
                           "dan klopt dit resultaat niet.")
        else:
            _warn(account, f"{account.instruments[key].name}: afgelopen op {day:%d/%m/%Y}, maar de aankoop "
                           "staat niet in het rapport. Deze verrichting telt niet mee.")

    for key, days in reinvested.items():
        _warn(account, f"{account.instruments[key].name}: op {', '.join(f'{day:%d/%m/%Y}' for day in sorted(days))} werd dividend "
                       "herbelegd in extra stukken. Het rapport toont niet hoeveel, dus ik tel ze bij de stukken van vóór 2026.")
    _add_received_units(account, received, reinvested)
    return account


def _price(row) -> Decimal:
    """Prijs per stuk in euro zonder kosten. De getoonde koers is afgerond, het geboekte bedrag niet;
    bij sommige rekeningen zitten de kosten in dat bedrag, bij andere niet."""
    quantity, fx = number(row[8]), number(row[10])
    rounded = abs(quantity) * number(row[9]) * fx
    booked, costs = number(row[12]), abs(number(row[13]))
    exact = min((abs(booked), abs(booked - costs), abs(booked + costs)), key=lambda a: abs(a - rounded))
    total = exact if abs(exact - rounded) <= rounded / 1000 else rounded
    return total / abs(quantity)


def _add_received_units(account: Account, received, reinvested) -> None:
    """Stukken die in 2026 binnenkwamen zonder aankoop, bv. na een afsplitsing.

    Koop je bij, dan geeft Saxo de hele positie soms de datum van die aankoop. Dan zijn het oude stukken.
    """
    for key, lots in received.items():
        if key in account.split_dates:
            continue  # de extra stukken komen uit de splitsing
        bought = sum((t.quantity for t in account.trades if t.instrument == key), Decimal(0))
        missing = account.holdings[key] - bought
        grown = {t.date for t in account.trades if t.instrument == key and t.quantity > 0} | set(reinvested[key])
        if missing > 0 and all(opened.year >= 2026 and not merged and opened not in grown for opened, _, merged in lots):
            opened, price, _ = lots[0]
            account.trades.append(Trade(instrument=key, date=opened, quantity=missing, price=price,
                                        note="ontvangen zonder aankoop"))
            _warn(account, f"{account.instruments[key].name}: {missing.normalize():f} stuks ontvangen zonder "
                           "aankoop. Ik gebruik de openingskoers van Saxo als aankoopprijs; kijk die na.")
