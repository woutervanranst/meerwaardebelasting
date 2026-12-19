"""Zoekt met OR-Tools (CP-SAT) welke verkoop-en-terugkoop het gezin het meeste oplevert.

Beslissing: hoeveel hele stuks verkoop je per positie, waarna je ze meteen terugkoopt.

Maximaliseer
    kans x 10% x (winst die je nu vastklikt)       belasting die je later uitspaart
  + kans x 10% x (extra vrijstelling volgend jaar)  vervalt als je dit jaar meer dan 1.000 euro gebruikt
  - 10% x (belastbaar deel dit jaar)
  - beurstaks, makelaarskosten en spread, telkens voor verkoop én terugkoop
  - een kleine drempel per order, zodat je geen vijf orders plaatst om één euro te besparen

Onder de voorwaarden
  - FIFO: een lot komt pas aan bod als alle oudere loten van die positie op zijn;
  - winst en verlies gaan naar de partner(s) die eigenaar zijn;
  - ook als de koers nog `margin` stijgt, blijft elke partner binnen de vrijstelling;
  - een order die je vastzette, zit er met precies dat aantal in;
  - van elk voorstel dat je al zag, ontbreekt minstens één order die niet vaststaat.

CP-SAT rekent met gehele getallen. We tellen in hele stuks en ronden de winst per stuk naar boven af, zodat een afronding nooit
tot een plan boven de vrijstelling leidt. Het resultaat wordt daarna exact herrekend met de gewone belastingregels, los van de
solver. Is het slechter dan niets doen, dan gebruiken we het niet.
"""
from dataclasses import dataclass, replace
from datetime import date
from decimal import ROUND_CEILING, Decimal

from ortools.sat.python import cp_model

from .ledger import Lot, consume
from .models import Ownership
from .tob import CAPS, tob_amount
from .tax import YEAR_2026, Assessment, TaxYear, assess, next_year_supplement, shares

# Houd deze klein: met te grote getallen noemt CP-SAT soms een slecht plan optimaal, of loopt het vol.
MONEY = 10_000  # euro per stuk tot op 4 decimalen
WEIGHT = 1_000  # kans x tarief tot op 3 decimalen
CENT = Decimal("0.01")


@dataclass
class Candidate:
    account: str
    instrument: str
    ownership: Ownership
    price: Decimal  # huidige koers in euro
    lots: list[Lot]  # oudste eerst
    tob: Decimal
    fixed_fee: Decimal = Decimal(0)  # per order
    percent_fee: Decimal = Decimal(0)  # deel van het orderbedrag

    @property
    def key(self) -> tuple[str, str]:
        return self.account, self.instrument


@dataclass(frozen=True)
class Settings:
    likelihood: Decimal = Decimal("0.75")  # kans dat je deze winst later wél belast zou zien
    margin: Decimal = Decimal("0.005")  # koersstijging tot aan de uitvoering die we opvangen
    spread: Decimal = Decimal("0.0005")  # halve spread per verrichting
    effort: Decimal = Decimal(0)  # zoveel moet een extra order minstens opleveren, in euro
    on: date = date(2026, 12, 31)


@dataclass
class Order:
    account: str
    instrument: str
    quantity: int
    price: Decimal
    amount: Decimal
    gain: Decimal
    tob: Decimal  # beurstaks, één keer voor de verkoop en nog eens voor de terugkoop
    costs: Decimal
    parts: list[tuple[Lot, Decimal]]

    @property
    def key(self) -> tuple[str, str]:
        return self.account, self.instrument

    @property
    def locked(self) -> Decimal:
        """Winst die je later niet meer belast ziet; minder dan `gain` als een hogere historische prijs vervalt."""
        return sum((taken * lot.locked_per_unit(self.price) for lot, taken in self.parts), Decimal(0))


@dataclass
class Plan:
    orders: list[Order]
    before: tuple[Assessment, Assessment]
    after: tuple[Assessment, Assessment]
    costs: Decimal
    saving: Decimal  # belasting die je later uitspaart als deze winst anders belast zou zijn
    lost_supplement: Decimal  # waarde van de extra vrijstelling die je volgend jaar misloopt
    value: Decimal  # waarde van de doelfunctie
    break_even: Decimal | None  # kans vanaf waar de verrichting loont
    proven: bool  # False: de solver kon niet bewijzen dat er niets beters bestaat


Realised = list[tuple[Ownership, Decimal]]
Quantities = dict[tuple[str, str], int]  # (rekening, effect) -> aantal stuks


def optimise(candidates: list[Candidate], realised: Realised, settings: Settings = Settings(), year: TaxYear = YEAR_2026,
             locked: Quantities | None = None, shown: list[Quantities] | None = None) -> Plan:
    """Beste plan met alle orders uit `locked`, dat verschilt van elk plan in `shown`."""
    locked = locked or {}
    candidates = [c for c in candidates if c.price > 0 and sum(lot.quantity for lot in c.lots) >= 1]
    minimum = [locked.get(c.key, 0) for c in candidates]
    quantities, proven = (_solve(candidates, realised, settings, year, locked, shown or [])
                          if candidates and locked not in (shown or []) else (minimum, True))
    plan, least = (_evaluate(candidates, q, realised, settings, year, proven) for q in (quantities, minimum))
    return plan if plan.value >= least.value else replace(least, proven=False)


def _whole_units(lots: list[Lot]) -> list[tuple[int, list[tuple[Lot, Decimal]]]]:
    """Hele stuks in FIFO-volgorde, als (aantal, wat elk stuk uit welk lot haalt).

    Binnen een lot zijn alle stukken gelijk. Enkel een stuk op de grens haalt zijn deel uit meerdere loten.
    """
    result, begun = [], []
    for lot in lots:
        left = lot.quantity
        if begun:
            part = min(left, 1 - sum(taken for _, taken in begun))
            begun.append((lot, part))
            left -= part
            if sum(taken for _, taken in begun) == 1:
                result.append((1, begun))
                begun = []
        if left >= 1:
            result.append((int(left), [(lot, Decimal(1))]))
            left -= int(left)
        if left:
            begun = [(lot, left)]
    return result


def _solve(candidates, realised, settings, year, locked: Quantities, shown: list[Quantities]) -> tuple[list[int], bool]:
    model = cp_model.CpModel()

    def money(amount: Decimal) -> int:
        return int((amount * MONEY).to_integral_value(ROUND_CEILING))

    net = [money(sum((shares(o)[p] * g for o, g in realised), Decimal(0))) for p in (0, 1)]
    start, fixed = list(net), [0, 0]  # fixed: winst van de vastgezette orders, ook als die boven de vrijstelling gaat
    net, stressed, objective = [[n] for n in net], [[n] for n in net], []
    future = int(settings.likelihood * year.rate * WEIGHT)
    largest = money(sum((sum(l.quantity for l in c.lots) * c.price for c in candidates), Decimal(0))
                    + sum((abs(g) for _, g in realised), Decimal(0)) + year.exemption)
    quantities, sells = [], {}
    # Zijn rekeningen gelijkwaardig, kies dan altijd de grootste positie (verschil: 0,0001 euro). Zo geeft dezelfde
    # invoer altijd hetzelfde plan.
    by_size = sorted(candidates, key=lambda c: (-c.price * sum(lot.quantity for lot in c.lots), c.account, c.instrument))

    for index, c in enumerate(candidates):
        higher = c.price * (1 + settings.margin)
        units = _whole_units(c.lots)
        previous, sold, to_fix = None, [], locked.get(c.key, 0)
        for number, (size, unit) in enumerate(units):
            part = model.new_int_var(0, size, f"deel_{index}_{number}")
            begun = model.new_bool_var(f"begonnen_{index}_{number}")
            model.add(part <= size * begun)
            if previous is None:
                used = begun
            else:  # FIFO: pas beginnen als het vorige deel op is
                model.add(previous[0] >= previous[1] * begun)
            previous = (part, size)
            sold.append(part)
            gain = sum(fraction * lot.gain_per_unit(c.price, settings.on) for lot, fraction in unit)
            worst = sum(fraction * lot.gain_per_unit(higher, settings.on) for lot, fraction in unit)
            saved = sum(fraction * lot.locked_per_unit(c.price) for lot, fraction in unit)
            from_fixed = min(size, to_fix)
            to_fix -= from_fixed
            for person, share in enumerate(shares(c.ownership)):
                if share:
                    net[person].append(part * money(gain * share))
                    stressed[person].append(part * money(worst * share))
                    fixed[person] += from_fixed * money(worst * share)
            objective.append(future * part * money(saved))
        variable = 2 * c.price * (c.percent_fee + settings.spread)
        per_order = money(2 * c.fixed_fee + settings.effort) + by_size.index(c)
        objective.append(-WEIGHT * (sum(sold) * money(variable) + used * per_order
                                    + _stock_tax(model, sum(sold), sum(size for size, _ in units), c, money)))
        quantities.append(sold)
        sells[c.key] = used
        if c.key in locked:
            model.add(sum(sold) == locked[c.key])

    for plan in shown:
        # Enkel zo is een volgend voorstel echt anders, en niet hetzelfde met één stuk minder of een order extra.
        if locked.items() <= plan.items() and plan.keys() <= sells.keys():
            loose = plan.keys() - locked.keys()
            model.add(sum(sells[key] for key in loose) <= len(loose) - 1)

    for person in (0, 1):
        model.add(sum(stressed[person]) <= max(money(year.exemption), start[person], start[person] + fixed[person]))
        taxable = model.new_int_var(0, largest, f"belastbaar_{person}")
        model.add(taxable >= sum(net[person]) - money(year.exemption))
        # De extra vrijstelling van volgend jaar blijft enkel over als je dit jaar minder dan 1.000 euro gebruikt.
        supplement = model.new_int_var(0, money(year.supplement), f"extra_{person}")
        keeps = model.new_bool_var(f"behoudt_{person}")
        model.add(supplement <= money(year.supplement) * keeps)
        model.add(supplement + sum(net[person]) <= money(year.supplement)).only_enforce_if(keeps)
        objective += [-int(year.rate * WEIGHT) * taxable, future * supplement]

    model.maximize(sum(objective))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 20
    solver.parameters.random_seed = 1
    solver.parameters.cp_model_presolve = False  # die stap kan een fout optimum geven of vastlopen
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError(f"De solver vond geen oplossing ({solver.status_name(status)}).")
    return [sum(solver.value(part) for part in sold) for sold in quantities], status == cp_model.OPTIMAL


def _stock_tax(model, quantity, most: int, c: Candidate, money):
    """Beurstaks op verkoop en terugkoop samen, met het plafond als de positie groot genoeg is om het te bereiken."""
    per_unit, cap = money(2 * c.price * c.tob), CAPS.get(c.tob)
    if cap is None or most * c.price * c.tob <= cap:
        return quantity * per_unit
    cap = money(2 * cap)
    tax, capped = model.new_int_var(0, cap, "taks"), model.new_bool_var("plafond")
    model.add(tax >= quantity * per_unit - (most * per_unit) * capped)
    model.add(tax >= cap * capped)
    return tax


def _evaluate(candidates, quantities, realised, settings, year, proven) -> Plan:
    orders, results = [], list(realised)
    for c, quantity in zip(candidates, quantities):
        if not quantity:
            continue
        lots = [Lot(lot.quantity, lot.cost, lot.acquired, lot.historical) for lot in c.lots]
        gain, parts = consume(lots, Decimal(quantity), c.price, settings.on)
        amount = quantity * c.price
        tob = tob_amount(amount, c.tob)
        costs = 2 * (tob + amount * (c.percent_fee + settings.spread) + c.fixed_fee)
        orders.append(Order(c.account, c.instrument, quantity, c.price, amount, gain, tob, costs.quantize(CENT), parts))
        results.append((c.ownership, gain))

    def people(items):
        return tuple(assess([shares(o)[p] * g for o, g in items if shares(o)[p]], year) for p in (0, 1))

    before, after = people(realised), people(results)
    supplement = [sum((next_year_supplement(a.exempt, year) for a in state), Decimal(0)) for state in (before, after)]
    costs = sum((o.costs for o in orders), Decimal(0))
    saving = sum((o.locked for o in orders), Decimal(0)) * year.rate
    lost = (supplement[0] - supplement[1]) * year.rate
    tax = sum(a.tax for a in after)
    extra_tax = tax - sum(a.tax for a in before)
    value = settings.likelihood * (saving + supplement[1] * year.rate) - costs - tax
    break_even = max(Decimal(0), (costs + extra_tax) / (saving - lost)) if orders and saving > lost else None
    return Plan(orders, before, after, costs, saving.quantize(CENT), lost.quantize(CENT), value, break_even, proven)
