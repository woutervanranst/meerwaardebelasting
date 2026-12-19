"""Voegt rekeningen, koersen en regels samen tot één berekening met uitleg."""
import csv
import io
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from . import tob
from .ledger import Ledger, LedgerError, Lot, Reference, replay
from .models import Account, Ownership, Split
from .solver import Candidate, Order, Plan, Settings, optimise
from .tax import YEAR_2026, shares

# Vaste kost per order en deel van het orderbedrag. Aanpasbaar in de webpagina.
DEFAULT_FEES = {
    "DEGIRO": (Decimal("3.00"), Decimal(0)),
    "BUX": (Decimal("0.99"), Decimal(0)),
    "Saxo BE": (Decimal("2.00"), Decimal("0.0008")),
    "Saxo NL": (Decimal(0), Decimal("0.0005")),
}
CURRENCY_FEE = {"Saxo BE": Decimal("0.0025")}  # wisselkosten per order buiten de euro; komt boven op de kosten hierboven
FOREIGN = ("DEGIRO", "BUX", "Saxo NL")


class OwnedAccount(Account):
    ownership: Ownership = Ownership.COMMON
    fixed_fee: Decimal | None = None
    percent_fee: Decimal | None = None


class Price(BaseModel):
    year_end: Decimal | None = None
    now: Decimal | None = None
    historical: dict[Ownership, Decimal | None] = Field(default_factory=dict)  # gemiddelde per belastingplichtige, rn. 168
    tob: Decimal | None = None
    splits: list[Split] = Field(default_factory=list)


class Preferences(BaseModel):
    likelihood: Decimal = Field(Settings.likelihood, ge=0, le=1)
    margin: Decimal = Field(Settings.margin, ge=0, le=Decimal("0.2"))
    spread: Decimal = Field(Settings.spread, ge=0, le=Decimal("0.05"))
    effort: Decimal = Field(Decimal(10), ge=0)


class Choice(BaseModel):
    """Een order uit een voorstel dat de gebruiker al zag."""
    account: str
    instrument: str
    quantity: int = Field(ge=1)
    place: int = Field(0, ge=0)  # plaats op de pagina toen de gebruiker de order vastzette

    @property
    def key(self) -> tuple[str, str]:
        return self.account, self.instrument


class Request(BaseModel):
    accounts: list[OwnedAccount]
    prices: dict[str, Price] = Field(default_factory=dict)
    locked: list[Choice] = Field(default_factory=list)  # orders die de gebruiker vastzette
    shown: list[list[Choice]] = Field(default_factory=list)  # eerdere voorstellen; het volgende moet anders zijn
    settings: Preferences = Field(default_factory=Preferences)
    partner_names: tuple[str, str] = ("Partner A", "Partner B")


def advise(request: Request, today: date | None = None) -> dict:
    today = today or date.today()
    closed = today.year > YEAR_2026.income_year  # dan tellen enkel nog de verkopen van 2026, voor de aangifte
    ledgers, problems = _replay_all(request, closed)
    if problems:
        return {"problems": problems, "orders": [], "partners": [], "positions": [], "sales": []}

    candidates, realised = [], []
    for account, ledger in ledgers:
        fixed, percent = DEFAULT_FEES.get(account.platform, (Decimal(0), Decimal(0)))
        for key, lots in ledger.lots.items():
            price = request.prices.get(key, Price())
            if lots and price.now:
                abroad = account.instruments[key].currency != "EUR"
                exchange = CURRENCY_FEE.get(account.platform, Decimal(0)) if abroad else Decimal(0)
                candidates.append(Candidate(
                    account.id, key, account.ownership, price.now, lots,
                    _tob(key, price, request.accounts)[0],
                    fixed if account.fixed_fee is None else account.fixed_fee,
                    (percent if account.percent_fee is None else account.percent_fee) + exchange))
        realised += [(account.ownership, sale.gain) for sale in ledger.sales]

    settings = Settings(request.settings.likelihood, request.settings.margin, request.settings.spread,
                        request.settings.effort, today)
    owned = {c.key: sum((lot.quantity for lot in c.lots), Decimal(0)) for c in candidates}
    released = [choice for choice in request.locked if choice.quantity > owned.get(choice.key, 0)]
    locked = {choice.key: choice.quantity for choice in request.locked if choice not in released}
    shown = [{choice.key: choice.quantity for choice in plan} for plan in request.shown]
    plan = optimise([] if closed else candidates, realised, settings, locked=locked, shown=shown)
    plan.orders = _keep_places(plan.orders, request.locked)
    accounts = {account.id: account for account, _ in ledgers}
    return {
        "problems": [],
        "released": [choice.model_dump(exclude={"place"}) for choice in released],
        "orders": [_order(order, accounts[order.account], request.partner_names, today, plan)
                   | {"warning": _tob_warning(order, request)} for order in plan.orders],
        "stock_tax": _stock_tax(plan.orders, accounts, request, today),
        "partners": [{"name": name, "before": vars(before), "after": vars(after)}
                     for name, before, after in zip(request.partner_names, plan.before, plan.after)],
        "totals": {"costs": plan.costs, "saving": plan.saving, "lost_supplement": plan.lost_supplement,
                   "break_even": plan.break_even, "value": plan.value},
        "summary": _summary(plan, closed, bool(shown)),
        "positions": _positions(candidates, plan, accounts, settings),
        "sales": [_sale(sale, account) for account, ledger in ledgers for sale in ledger.sales],
        "opening": {account.id: ledger.opening for account, ledger in ledgers},
        "tax_return": _tax_return(request.accounts),
        "evidence_csv": _evidence(ledgers),
    }


def _keep_places(orders: list[Order], locked: list[Choice]) -> list[Order]:
    """Een vastgezette order blijft staan waar ze stond; de andere orders vullen de plaatsen ertussen."""
    places = {choice.key: choice.place for choice in locked}
    result = [order for order in orders if order.key not in places]
    for order in sorted((o for o in orders if o.key in places), key=lambda o: places[o.key]):
        result.insert(places[order.key], order)
    return result


def _tob(key: str, price: Price, accounts: list[OwnedAccount]) -> tuple[Decimal, bool]:
    """Tarief, en of het zeker is: ingevuld of uit de kosten van een platform. Anders een aanname op basis van de naam."""
    same = [account.instruments[key] for account in accounts if key in account.instruments]
    known = [rate for rate in (price.tob, *(i.tob for i in same)) if rate is not None]
    if known:
        return known[0], True
    return (tob.FUND if any(tob.FUND_NAME.search(i.name) for i in same) else tob.OTHER), False


def _tob_warning(order: Order, request: Request) -> str | None:
    rate, certain = _tob(order.instrument, request.prices[order.instrument], request.accounts)
    if certain:
        return None
    worst = 2 * tob.tob_amount(order.amount, tob.REGISTERED_FUND)
    pays = order.locked * YEAR_2026.rate * request.settings.likelihood > order.costs - 2 * order.tob + worst
    assumption = ("Voor dit fonds neem ik 0,12% beurstaks aan. Een kapitaliserend fonds dat in België geregistreerd is, betaalt 1,32%"
                  if rate == tob.FUND else "Ik neem 0,35% beurstaks aan, het tarief voor aandelen. Is dit een fonds, dan is het 0,12% of "
                  "soms 1,32%")
    return (f"{assumption}. Aan 1,32% betaal je samen {euro(worst, 0)} beurstaks in plaats van {euro(2 * order.tob, 0)}"
            f"{'' if pays or order.gain < 0 else ', en dan loont dit order niet'}. "
            "Kijk het tarief na op een vorig borderel en vul het in bij Koersen.")


def _stock_tax(orders: list[Order], accounts: dict[str, OwnedAccount], request: Request, today: date) -> dict:
    """Beurstaks per order, en wat je zelf aangeeft als je platform ze niet inhoudt."""
    rows = [{"account_label": _title(accounts[o.account]), "name": accounts[o.account].instruments[o.instrument].name,
             "amount": o.amount, "rate": _tob(o.instrument, request.prices[o.instrument], request.accounts)[0],
             "sale": o.tob, "rebuy": o.tob, "total": 2 * o.tob, "platform": accounts[o.account].platform,
             "withheld": accounts[o.account].platform in tob.WITHHELD_BY} for o in orders]
    return {"rows": rows, "to_declare": sum((r["total"] for r in rows if not r["withheld"]), Decimal(0)),
            "deadline": tob.deadline(today)}


def _replay_all(request: Request, closed: bool) -> tuple[list[tuple[OwnedAccount, Ledger]], list[str]]:
    """Speelt elke positie apart af, zodat alle problemen in één keer zichtbaar zijn."""
    ledgers, problems = [], []
    for account in request.accounts:
        total = Ledger({}, [], {})
        for key, instrument in account.instruments.items():
            price = request.prices.get(key, Price())
            if key in account.split_dates and not price.splits:
                problems.append(f"{instrument.name} ({account.label}): er was een split op "
                                f"{account.split_dates[key]:%d/%m/%Y}. Vul in hoeveel nieuwe stukken je per oud stuk kreeg.")
                continue
            single = account.model_copy(update={"instruments": {key: instrument}})
            try:
                part = replay(single, {key: Reference(price.year_end, price.historical.get(account.ownership), price.splits)})
            except LedgerError as error:
                problems.append(str(error))
                continue
            if part.lots[key] and not price.now and not closed:
                problems.append(f"{instrument.name} ({account.label}): de huidige koers ontbreekt.")
            total.opening |= part.opening
            total.lots |= part.lots
            total.sales += part.sales
        total.sales = sorted((s for s in total.sales if s.date.year == YEAR_2026.income_year), key=lambda s: s.date)
        ledgers.append((account, total))
    return ledgers, problems


def euro(amount: Decimal, digits: int = 2) -> str:
    text = f"{abs(amount):,.{digits}f}".replace(",", " ").replace(".", ",").replace(" ", ".")
    return f"{'-' if amount < 0 else ''}€ {text}"


def count(quantity: Decimal | int) -> str:
    text = f"{Decimal(quantity):,.4f}".rstrip("0").rstrip(".")
    return text.replace(",", " ").replace(".", ",").replace(" ", ".")


def price_text(price: Decimal) -> str:
    return f"€ {price:.4f}".replace(".", ",")


def _title(account: OwnedAccount) -> str:
    if account.label.startswith(account.platform):
        return account.label
    return f"{account.platform} – {account.label}"


def _calculation(what: str, quantity: Decimal, price: Decimal, cost: Decimal, basis: str) -> str:
    return (f"{what}: {count(quantity)} × ({price_text(price)} − {price_text(cost)}, {basis}) "
            f"= {euro(quantity * (price - cost))}.")


def _old_cost(lot: Lot, price: Decimal, on: date) -> tuple[Decimal, str]:
    """Aankoopprijs waarmee een stuk van vóór 2026 echt gerekend is, en waar die vandaan komt."""
    cost = price - lot.gain_per_unit(price, on)
    if cost == lot.cost:
        return cost, "slotkoers van 31/12/2025"
    if cost == lot.historical:
        return cost, "aankoopprijs van vóór 2026"
    return cost, "verkoopprijs: de aankoopprijs van vóór 2026 is hoger, dus geen winst"


def _order(order: Order, account: OwnedAccount, names, on: date, plan: Plan) -> dict:
    name = account.instruments[order.instrument].name
    why = [f"FIFO loopt per rekening: deze verkoop neemt altijd de oudste stukken op {account.label} eerst."]
    recent = [(lot, taken) for lot, taken in order.parts if lot.acquired]
    for lot, taken in order.parts:
        if lot.acquired is None:
            why.append(_calculation(f"{count(taken)} stuks van vóór 2026", taken, order.price, *_old_cost(lot, order.price, on)))
    if recent:
        total = sum((taken for _, taken in recent), Decimal(0))
        average = sum((lot.cost * taken for lot, taken in recent), Decimal(0)) / total
        origin = (f"gekocht op {recent[0][0].acquired:%d/%m/%Y}" if len(recent) == 1
                  else f"gekocht sinds 2026, in {len(recent)} aankopen")
        why.append(_calculation(f"{count(total)} stuks {origin}", total, order.price, average,
                                "je aankoopprijs" if len(recent) == 1 else "je gemiddelde aankoopprijs"))
    own = shares(account.ownership)
    owner = names[0] if own[0] else names[1]
    result = {"account": account.id, "instrument": order.instrument, "account_label": _title(account), "name": name,
              "isin": account.instruments[order.instrument].isin, "quantity": order.quantity, "price": order.price,
              "amount": order.amount, "gain": order.gain, "costs": order.costs, "why": why,
              "kind": "winst" if order.gain >= 0 else "verlies"}
    if order.gain < 0:
        whom = (f"{names[0]} en {names[1]}, elk voor de helft" if account.ownership is Ownership.COMMON else owner)
        why.append(f"Samen {euro(-order.gain)} verlies voor {whom}. Dat gaat af van de winst van dit jaar. "
                   "Verlies meenemen naar volgend jaar kan niet.")
        return result
    # Een vastgezette order kan boven de vrijstelling komen, bijvoorbeeld door een hogere koers.
    above = any(share and person.taxable for share, person in zip(own, plan.after))
    if account.ownership is Ownership.COMMON:
        why.append(f"Samen {euro(order.gain)} winst. De rekening is gemeenschappelijk, dus {names[0]} en {names[1]} "
                   f"krijgen elk de helft: {euro(order.gain / 2)}. "
                   + ("Daarmee kom je boven de vrijstelling." if above else "Dat past binnen jullie vrijstellingen."))
    else:
        why.append(f"Samen {euro(order.gain)} winst, volledig voor {owner}. "
                   + ("Daarmee kom je boven de vrijstelling." if above else "Dat past binnen die vrijstelling."))
    why.append(f"Na de terugkoop kosten deze stukken fiscaal {price_text(order.price)}. Over de winst tot die koers "
               f"betaal je later geen belasting meer: dat scheelt tot {euro(order.locked * YEAR_2026.rate)}.")
    if lost := next((lot for lot, _ in order.parts if lot.historical and lot.historical > lot.cost), None):
        why.append(f"Je hogere aankoopprijs van vóór 2026 ({price_text(lost.historical)}) vervalt door deze verkoop. Bij een "
                   "verkoop tot eind 2030 had je die nog mogen gebruiken; dat is hierboven al verrekend.")
    return result


def _summary(plan: Plan, closed: bool, browsing: bool) -> str:
    if closed:
        return "2026 is voorbij: winst vastklikken voor dat jaar kan niet meer. Hieronder staan je bedragen voor de aangifte."
    unproven = "" if plan.proven else " De solver kon niet bewijzen dat dit het beste plan is: misschien bestaat er een beter."
    if not plan.orders:
        if browsing:
            return "Het laatste voorstel is niets doen: geen orders, geen kosten."
        if any(a.taxable > 0 for a in plan.before):
            return ("Er is al meer winst gerealiseerd dan de vrijstelling. Nog winst vastklikken bespaart niets. Een positie "
                    "met verlies die je toch al kwijt wilt, verlaagt de belasting als je ze nog vóór 31 december verkoopt." + unproven)
        return "Geen orders: de kosten zijn hoger dan het voordeel, of er is geen winst om vast te klikken." + unproven
    winners, losers = [o for o in plan.orders if o.gain >= 0], [o for o in plan.orders if o.gain < 0]
    total = lambda values: sum(values, Decimal(0))
    text = ""
    less_tax = total(a.tax for a in plan.before) - total(a.tax for a in plan.after)
    if losers:
        lowers = f"verlaagt je belasting met {euro(less_tax, 0)} en " if less_tax > 0 else ""
        text = (f"{euro(-total(o.gain for o in losers), 0)} verlies nemen in 2026 {lowers}kost ongeveer "
                f"{euro(total(o.costs for o in losers), 0)}. Let op: koop je terug, dan ligt "
                "je nieuwe aankoopprijs lager en kan je later meer winst hebben. ")
    if winners:
        free = "" if less_tax < 0 else "belastingvrij "
        text += (f"{euro(total(o.gain for o in winners), 0)} winst {free}vastklikken kost ongeveer "
                 f"{euro(total(o.costs for o in winners), 0)} en bespaart later tot "
                 f"{euro(total(o.locked for o in winners) * YEAR_2026.rate, 0)}. ")
    if less_tax < 0:
        text += f"Met je vastgezette orders ga je boven de vrijstelling: dat kost in 2026 {euro(-less_tax, 0)} belasting. "
    return text.strip() + unproven


def _positions(candidates, plan, accounts, settings) -> list[dict]:
    chosen = {(o.account, o.instrument): o.quantity for o in plan.orders}
    rows = []
    for c in candidates:
        quantity = sum((lot.quantity for lot in c.lots), Decimal(0))
        gain = sum((lot.quantity * lot.gain_per_unit(c.price, settings.on) for lot in c.lots), Decimal(0))
        value = quantity * c.price
        rows.append({
            "instrument": c.instrument, "account_label": _title(accounts[c.account]),
            "name": accounts[c.account].instruments[c.instrument].name, "quantity": quantity, "value": value,
            "tob": c.tob, "gain": gain, "gain_share": gain / value if value else Decimal(0),
            "sell": chosen.get((c.account, c.instrument), 0)})
    return sorted(rows, key=lambda r: -r["gain"])


def _sale(sale, account) -> dict:
    return {"account_label": _title(account), "name": account.instruments[sale.instrument].name,
            "date": sale.date, "quantity": sale.quantity, "price": sale.price, "gain": sale.gain,
            "ownership": account.ownership}


def _tax_return(accounts) -> dict:
    year = YEAR_2026.assessment_year
    foreign = sorted({a.platform for a in accounts if a.platform in FOREIGN})
    notes = [f"Inkomsten van {YEAR_2026.income_year} geef je in {year} aan (aanslagjaar {year}).",
             "Kosten en beurstaks mag je niet aftrekken.",
             "Geef de meerwaarden ook aan als ze volledig vrijgesteld zijn: bij een opt-out doe je dat zelf."]
    if foreign:
        notes.append(f"Buitenlandse rekeningen ({', '.join(foreign)}) moet je ook als rekening aangeven, en eenmalig melden "
                     "bij het Centraal Aanspreekpunt van de Nationale Bank.")
    return {"assessment_year": year, "notes": notes}


def _evidence(ledgers) -> str:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\n")
    writer.writerow(["datum", "rekening", "effect", "isin", "aantal", "verkoopprijs_eur", "aanschaffingswaarde_eur",
                     "meerwaarde_eur", "eigendom", "berekening"])
    for account, ledger in ledgers:
        for sale in ledger.sales:
            instrument = account.instruments[sale.instrument]
            proceeds = sale.quantity * sale.price
            costs = [(taken, *((lot.cost, lot.acquired) if lot.acquired else _old_cost(lot, sale.price, sale.date)))
                     for lot, taken in sale.parts]
            detail = " + ".join(f"{count(taken)} x {cost:.4f} ({origin})" for taken, cost, origin in costs)
            writer.writerow([sale.date, f"{account.platform} {account.label}", instrument.name, instrument.isin or "",
                             count(sale.quantity), _plain(proceeds), _plain(proceeds - sale.gain), _plain(sale.gain),
                             account.ownership.value, detail])
    return out.getvalue()


def _plain(amount: Decimal) -> str:
    return f"{amount:.2f}".replace(".", ",")
