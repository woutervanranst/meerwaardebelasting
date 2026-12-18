"""Taks op de beursverrichtingen (TOB, "beurstaks"): tarief, plafond, en wie ze aangeeft.

Bron: https://financien.belgium.be/nl/experten_partners/investeerders/taks-op-beursverrichtingen
"""
import re
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal

FUND = Decimal("0.0012")  # fondsen uit de EER, ook kapitaliserende die niet in België geregistreerd zijn
OTHER = Decimal("0.0035")  # aandelen, turbo's en al de rest
REGISTERED_FUND = Decimal("0.0132")  # kapitaliserende fondsen die wel in België geregistreerd zijn
CAPS = {FUND: Decimal(1300), OTHER: Decimal(1600), REGISTERED_FUND: Decimal(4000)}  # per verrichting
# Uitgevers die enkel fondsen hebben; DEGIRO laat "ETF" soms weg uit de naam.
FUND_NAME = re.compile(r"\b(ETF|UCITS|ISHARES|VANGUARD|SPDR|XTRACKERS|LYXOR|VANECK)\b", re.I)
# Deze platformen houden de beurstaks zelf in, en bij de tweede groep geef je ze altijd zelf aan.
# Staat een platform nergens, dan vraagt de toepassing om het na te kijken.
WITHHELD_BY = {"Saxo BE", "DEGIRO", "BUX"}
NOT_WITHHELD_BY = {"IBKR"}


def tob_amount(amount: Decimal, rate: Decimal) -> Decimal:
    """Taks op één verkoop of één aankoop, op het bedrag zonder makelaarskosten."""
    return min(amount * rate, CAPS.get(rate, amount)).quantize(Decimal("0.01"))


def deadline(traded: date) -> date:
    """Wie zelf aangeeft, doet dat ten laatste op de laatste werkdag van de tweede maand na de verrichting."""
    year, month = divmod(traded.year * 12 + traded.month - 1 + 2, 12)
    last = date(year, month + 1, monthrange(year, month + 1)[1])
    return last - timedelta(days=max(0, last.weekday() - 4))
