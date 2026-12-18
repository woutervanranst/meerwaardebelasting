"""Interactive Brokers (IBKR): Activity Flex Query als csv, met header- en trailerrecords en sectiecodes.

Elke rij begint met een recordtype. HEADER geeft de kolomnamen van een sectie, DATA is één regel ervan;
in beide staat de sectiecode in de tweede cel. We lezen de kolommen op naam, niet op plaats.
"""
import csv
import io
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

from ..models import Account, Instrument, Trade
from .base import NotNeeded, UnknownFile, Upload, warn

SIDES = {"BUY": 1, "SELL": -1}
REQUIRED = {"POST": "Open Positions", "TRNT": "Trades", "RATE": "Conversion Rates"}
EXCHANGES = {  # ListingExchange bij IBKR -> beurscode om koersen op te zoeken
    "IBIS": "xetr", "IBIS2": "xetr", "AEB": "xams", "SBF": "xpar", "ENEXT.BE": "xbru", "BVME": "xmil",
    "BVME.ETF": "xmil", "LSE": "xlon", "LSEETF": "xlon", "NYSE": "xnys", "NASDAQ": "xnas"}


def matches(upload: Upload) -> bool:
    flex_query = upload.text.lstrip('"').startswith("BOF") and "ClientAccountID" in upload.text
    return flex_query or _is_activity_statement(upload)


def _is_activity_statement(upload: Upload) -> bool:
    return upload.text.startswith("Statement,Header")


class _NoRate(ValueError):
    """Een bedrag in een vreemde munt, maar geen enkele koers naar euro."""


def read(upload: Upload) -> list[Account]:
    try:
        return _read(upload)
    except _NoRate:
        raise UnknownFile(f"{upload.name}: er is een bedrag in een vreemde munt, maar de wisselkoers naar EUR "
                          "ontbreekt in Conversion Rates. Vink die sectie aan in de Flex Query en neem er "
                          "de euro in mee; de README legt uit hoe.") from None


def _read(upload: Upload) -> list[Account]:
    if _is_activity_statement(upload):
        raise NotNeeded(f"{upload.name}: dit Activity Statement is niet nodig. Download in de plaats de "
                        "Activity Flex Query in csv; in de README staat hoe.")
    sections = _sections(upload.content.decode("utf-8-sig"))
    if missing := [label for code, label in REQUIRED.items() if code not in sections]:
        raise UnknownFile(f"{upload.name}: in deze Flex Query ontbreekt: {', '.join(missing)}. "
                          "Kijk in de README welke secties je moet aanvinken.")
    if sections["TRNT"] and all(row.get("LevelOfDetail", "EXECUTION") != "EXECUTION" for row in sections["TRNT"]):
        raise UnknownFile(f"{upload.name}: de Trades in deze Flex Query staan niet op uitvoeringsniveau. "
                          "Vink bij Trades het niveau Uitvoeringen (Executions) aan; de README legt uit hoe.")
    rates = _eur_rates(sections["RATE"])
    accounts: dict[str, Account] = {}
    orders: defaultdict[tuple[str, str], list[Trade]] = defaultdict(list)  # (rekening, order) -> uitvoeringen
    for row in sections["POST"]:
        # Lot-regels zijn een uitsplitsing van de samenvatting: ze zouden de positie dubbel tellen.
        if row.get("LevelOfDetail", "SUMMARY") != "SUMMARY":
            continue
        account = _account(accounts, row)  # ook een rekening met enkel geld of opties blijft een rekening
        if not _is_stock(account, row):
            continue
        key = _instrument(account, row).key
        account.holdings[key] = account.holdings.get(key, Decimal(0)) + Decimal(row["Quantity"])
        account.last_prices[key] = _euro(row["MarkPrice"], row, date.fromisoformat(row["ReportDate"]), rates)
    for row in sections["TRNT"]:
        # Een query kan ook order- of samenvattingsregels hebben: die zouden dubbel tellen.
        if row.get("LevelOfDetail", "EXECUTION") != "EXECUTION":
            continue
        account = _account(accounts, row)
        if not _is_stock(account, row):
            continue
        instrument = _instrument(account, row)
        account.holdings.setdefault(instrument.key, Decimal(0))  # geen open positie: alles verkocht
        trade = _trade(row, instrument, rates, upload.name)
        orders[account.id, row["IBOrderID"]].append(trade)
        if instrument.currency != "EUR" and (used := _rate_date(trade.date, rates)) > trade.date:
            warning = (f"{instrument.name}: geen wisselkoers op of vóór {trade.date:%d/%m/%Y}, "
                       f"dus omgerekend met die van {used:%d/%m/%Y}. Kijk die verrichting na.")
            warn(account, warning)  # niet per uitvoering herhalen
    for (account_id, _), executions in orders.items():
        accounts[account_id].trades.append(_merge(executions))
    for account in accounts.values():
        account.trades.sort(key=lambda t: (t.date, t.at))  # FIFO neemt de oudste stukken eerst
    if len(accounts) > 1:
        for account in accounts.values():
            account.label = f"{account.label} {account.id}"
    return list(accounts.values())


def _sections(text: str) -> defaultdict[str, list[dict[str, str]]]:
    """De regels per sectiecode. Secties die we niet nodig hebben, gebruikt niemand."""
    columns: dict[str, list[str]] = {}
    sections: defaultdict[str, list] = defaultdict(list)
    for row in csv.reader(io.StringIO(text)):
        if row and row[0] in ("BOS", "HEADER"):
            if row[0] == "HEADER":
                columns[row[1]] = row[2:]
            sections.setdefault(row[1], [])  # een sectie zonder HEADER- of DATA-regels is er ook
        elif row and row[0] == "DATA":
            sections[row[1]].append(dict(zip(columns[row[1]], row[2:])))
    return sections


def _eur_rates(rows: list[dict[str, str]]) -> dict[date, Decimal]:
    """Wat 1 euro per dag waard is in de basismunt van de rekening (de ToCurrency)."""
    if any(row["ToCurrency"] == "EUR" for row in rows):
        return {date.min: Decimal(1)}  # de basismunt is de euro
    return {date.fromisoformat(row["Date/Time"]): Decimal(row["Rate"])
            for row in rows if row["FromCurrency"] == "EUR"}


def _rate_date(day: date, rates: dict[date, Decimal]) -> date:
    """De laatste dag met een koers tot en met `day` (IBKR slaat o.a. zaterdagen over), anders de eerste erna."""
    return max((known for known in rates if known <= day), default=min(rates))


def _euro(price: str, row: dict[str, str], day: date, rates: dict[date, Decimal]) -> Decimal:
    """Omgerekend tegen de koers van die dag (rn. 129): eerst naar de basismunt, dan naar euro."""
    if row["CurrencyPrimary"] == "EUR":
        return Decimal(price)  # niet heen en terug rekenen: de prijs blijft exact
    if not rates:
        raise _NoRate
    return Decimal(price) * Decimal(row["FXRateToBase"]) / rates[_rate_date(day, rates)]


def _account(accounts: dict[str, Account], row: dict[str, str]) -> Account:
    account_id = row["ClientAccountID"]
    return accounts.setdefault(account_id, Account(
        id=account_id, platform="IBKR", label="Interactive Brokers", holdings_known=True))


def _is_stock(account: Account, row: dict[str, str]) -> bool:
    """Aandeel of ETF. Geld (ook een wisselverrichting) slaan we stil over, al de rest met een waarschuwing.

    Eén waarschuwing per effect, op de omschrijving, want een optie heeft geen ISIN."""
    if row["AssetClass"] == "STK":
        return True
    if row["AssetClass"] != "CASH":
        warn(account, f"{row['Description']}: dit is geen aandeel of ETF ({row['AssetClass']}), "
                      "dus ik reken het niet mee. Reken dit zelf na.")
    return False


def _instrument(account: Account, row: dict[str, str]) -> Instrument:
    key = row["ISIN"]
    exchange = EXCHANGES.get(row.get("ListingExchange"))
    plain = " " not in row["Symbol"] and "." not in row["Symbol"]  # "BRK B" of "BP." is geen Yahoo-ticker
    symbol = f"{row['Symbol']}:{exchange}" if exchange and plain else None  # anders zoekt de app op ISIN
    return account.instruments.setdefault(key, Instrument(
        key=key, isin=key, name=row["Description"], currency=row["CurrencyPrimary"], symbol=symbol))


def _trade(row: dict[str, str], instrument: Instrument, rates: dict[date, Decimal], name: str) -> Trade:
    try:
        moment = datetime.strptime(row["DateTime"], "%Y-%m-%d;%H%M%S")
    except ValueError:
        raise UnknownFile(f"{name}: ik kan de datum en het uur '{row['DateTime']}' niet lezen. Kies in de Flex "
                          "Query als Date/Time Format yyyy-MM-dd en als Time Format HHmmss met ; als scheiding "
                          "(yyyy-MM-dd;HHmmss). De README legt uit hoe.") from None
    quantity = SIDES[row["Buy/Sell"]] * abs(Decimal(row["Quantity"]))
    return Trade(instrument=instrument.key, date=moment.date(), at=moment.time(), quantity=quantity,
                 price=_euro(row["TradePrice"], row, moment.date(), rates))


def _merge(executions: list[Trade]) -> Trade:
    """Alle uitvoeringen van één order zijn samen één verrichting (rn. 145)."""
    first = min(executions, key=lambda t: (t.date, t.at))
    quantity = sum(t.quantity for t in executions)
    price = sum(t.quantity * t.price for t in executions) / quantity
    return first.model_copy(update={"quantity": quantity, "price": price})
