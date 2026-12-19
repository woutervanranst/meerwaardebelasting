from datetime import date
from decimal import Decimal as D
from itertools import permutations, product

import pytest

from meerwaarde import solver
from meerwaarde.ledger import Lot
from meerwaarde.models import Ownership
from meerwaarde.solver import Candidate, Settings, optimise
from meerwaarde.tax import assess, next_year_supplement, shares

FREE = Settings(likelihood=D(1), margin=D(0), spread=D(0))


def candidate(lots, price, account="r1", owner=Ownership.COMMON, tob="0.0012", fixed="0", percent="0"):
    return Candidate(account=account, instrument="X", ownership=owner, price=D(str(price)),
                     lots=[Lot(D(str(q)), D(str(c)), None) for q, c in lots],
                     tob=D(tob), fixed_fee=D(fixed), percent_fee=D(percent))


def sold(plan):
    return {(o.account, o.instrument): o.quantity for o in plan.orders}


def test_couple_with_common_property_fills_both_exemptions():
    plan = optimise([candidate([(10000, 10)], 20)], realised=[], settings=FREE)
    assert sold(plan) == {("r1", "X"): 2000}  # 2.000 x 10 euro winst = 2 x 10.000
    assert [p.taxable for p in plan.after] == [0, 0]


def test_earlier_sales_reduce_the_room():
    plan = optimise([candidate([(10000, 10)], 20)], realised=[(Ownership.COMMON, D(11000))], settings=FREE)
    assert sold(plan) == {("r1", "X"): 900}


def test_own_property_only_uses_the_exemption_of_the_owner():
    plan = optimise([candidate([(10000, 10)], 20, owner=Ownership.PARTNER_A)], realised=[], settings=FREE)
    assert sold(plan) == {("r1", "X"): 1000}


def test_no_orders_when_costs_exceed_the_benefit():
    plan = optimise([candidate([(10000, 100)], 102)], realised=[], settings=FREE)  # 2% winst, 0,24% kosten
    assert plan.orders == []


def test_prefers_the_position_with_most_gain_per_euro_traded():
    plan = optimise([candidate([(10000, 18)], 20, "klein"), candidate([(10000, 10)], 20, "groot")],
                    realised=[], settings=FREE)
    assert list(sold(plan)) == [("groot", "X")]


def test_fifo_cannot_skip_an_old_lot_with_a_loss():
    # 500 oude stukken met 2 euro verlies gaan voor de 5.000 stukken met 10 euro winst
    plan = optimise([candidate([(500, 22), (5000, 10)], 20)], realised=[], settings=FREE)
    assert sold(plan) == {("r1", "X"): 500 + 2100}


def test_losses_are_not_sold_while_exemption_is_left():
    plan = optimise([candidate([(100, 50)], 40)], realised=[], settings=FREE)
    assert plan.orders == []


def test_margin_keeps_room_for_a_rising_price():
    plan = optimise([candidate([(10000, 10)], 20)], realised=[],
                    settings=Settings(likelihood=D(1), margin=D("0.01"), spread=D(0)))
    assert sold(plan) == {("r1", "X"): 1960}  # 20.000 / (10 + 0,20), naar beneden in hele stuks


def test_keeping_next_years_supplement_can_beat_a_small_harvest():
    # 900 euro winst per persoon bespaart 180 euro maar kost 180 euro aan extra vrijstelling plus kosten
    plan = optimise([candidate([(180, 10)], 20)], realised=[], settings=FREE)
    assert plan.orders == []


def test_equal_accounts_always_give_the_same_order():
    # hetzelfde fonds met dezelfde winst per stuk op drie rekeningen: kies altijd de grootste positie
    equal = [candidate([(size, 10)], 20, name) for name, size in (("klein", 2500), ("groot", 9000), ("midden", 4000))]
    plans = [optimise(list(order), realised=[], settings=FREE) for order in permutations(equal)]
    assert [sold(plan) for plan in plans] == [{("groot", "X"): 2000}] * 6


def test_fixed_fee_avoids_useless_second_order():
    plan = optimise([candidate([(2500, 10)], 20, "a", fixed="3"), candidate([(2500, 10)], 20, "b", fixed="3")],
                    realised=[], settings=FREE)
    assert len(plan.orders) == 1


def test_break_even_likelihood():
    plan = optimise([candidate([(10000, 10)], 20)], realised=[], settings=FREE)
    assert plan.costs == D("96.00")  # 2 x 0,12% van 40.000 euro
    assert plan.saving == D("2000.00")
    assert plan.lost_supplement == D("200.00")  # 2 x 1.000 euro extra vrijstelling van volgend jaar
    assert round(plan.break_even, 4) == D("0.0533")  # 96 / (2.000 - 200)


def test_break_even_is_never_negative():
    # A neemt verlies en bespaart daar dit jaar al 800 euro mee: dan loont het plan bij elke kans
    loss = candidate([(1000, 20)], 12, "verlies", Ownership.PARTNER_A)
    gain = candidate([(10000, 10)], 20, "winst", Ownership.PARTNER_B)
    plan = optimise([loss, gain], [(Ownership.PARTNER_A, D(20000))], Settings(likelihood=D("0.5"), margin=D(0), spread=D(0)))
    assert (len(plan.orders), plan.break_even) == (2, 0)


def test_selling_gives_up_a_higher_historical_price():
    # 100 oude stukken: waarde 100, ooit gekocht aan 300. Verkopen aan 150 is belastingvrij, maar later verkopen aan 400
    # geeft dan 250 winst per stuk in plaats van 100. Dat weegt niet op tegen 100 nieuwe stukken met 100 winst.
    old = Lot(D(100), D(100), None, historical=D(300))
    new = Lot(D(100), D(50), date(2026, 3, 1))
    plan = optimise([Candidate("r1", "X", Ownership.COMMON, D(150), [old, new], D("0.0012"))], [], FREE)
    assert plan.orders == []


def test_saving_counts_from_the_historical_price():
    # waarde 10, ooit gekocht aan 14, nu 20: vastgeklikt is 6 per stuk
    lot = Lot(D(10000), D(10), None, historical=D(14))
    plan = optimise([Candidate("r1", "X", Ownership.COMMON, D(20), [lot], D("0.0012"))], [], FREE)
    assert (sold(plan), plan.saving) == ({("r1", "X"): 3333}, D("1999.80"))
    lot = Lot(D(100), D(10), None, historical=D(30))  # nu minder waard dan ooit betaald: niets vast te klikken
    assert lot.locked_per_unit(D(20)) == -10


@pytest.mark.parametrize("price, lots, margin", [
    ("10.00004", [(30000, 9)], "0"),  # 1,00004 winst per stuk: afgerond op 1 zou je 0,40 euro te ver gaan
    ("10.00004", [(30000, 9)], "0.005"),
    ("500", [("0.00009", 10), (3000, 400)], "0"),  # een lot kleiner dan 0,0001 stuk, met meer winst dan het volgende
])
def test_rounding_never_exceeds_the_exemption(price, lots, margin):
    settings = Settings(likelihood=D(1), margin=D(margin), spread=D(0))
    plan = optimise([candidate(lots, price)], realised=[], settings=settings)
    [order] = plan.orders
    higher = sum((taken * (order.price * (1 + D(margin)) - lot.cost) for lot, taken in order.parts), D(0))
    assert higher <= 20000
    assert all(p.taxable == 0 for p in plan.after)


def test_fractions_that_add_up_to_a_whole_unit_can_be_sold():
    lots = [("0.50005", 1000), ("0.49995", 1000)]
    plan = optimise([candidate(lots, 30000)], realised=[(Ownership.COMMON, D(-12000))], settings=FREE)
    assert sold(plan) == {("r1", "X"): 1}


def test_finds_the_best_plan_with_fractions_and_a_historical_price():
    # kwam echt voor: CP-SAT noemde 26 stuks optimaal (409 euro verlies) omdat de getallen in het model te groot waren
    lots = [Lot(D(12), D(400), None, historical=D(720)), Lot(D("10.00009"), D(2300), date(2026, 3, 1)),
            Lot(D("3.99999"), D(2800), date(2026, 3, 1))]
    plan = optimise([Candidate("r1", "X", Ownership.PARTNER_A, D(2000), lots, D("0.0132"))], [],
                    Settings(likelihood=D(1), margin=D("0.005"), spread=D("0.0005")))
    assert (sold(plan), plan.value) == ({("r1", "X"): 7}, D("612.40"))


def test_a_tiny_lot_does_not_break_fifo():
    # het lot met winst zit achter 20 stuks met verlies en een kruimel
    plan = optimise([candidate([(20, 2500), ("0.00001", 1500), (40, 1000)], 2000)], realised=[], settings=FREE)
    assert sold(plan) == {("r1", "X"): 20 + 30}  # 20 x -500 + 30 x 1.000 = 20.000


def test_a_very_large_portfolio_can_be_calculated():
    plan = optimise([candidate([(10_000_000, 50)], 100)], realised=[], settings=FREE)  # 1 miljard euro
    assert sold(plan) == {("r1", "X"): 400}


def test_the_cap_on_stock_tax_makes_a_large_loss_worth_taking():
    # 2 miljoen euro aan 0,35% is zonder plafond 2 x 7.000 euro taks, met plafond 2 x 1.600. Het verlies bespaart 10.000 euro.
    now = Settings(likelihood=D(0), margin=D(0), spread=D(0))
    plan = optimise([candidate([(20000, 105)], 100, owner=Ownership.PARTNER_A, tob="0.0035")],
                    [(Ownership.PARTNER_A, D(200000))], now)
    assert (sold(plan), plan.costs) == ({("r1", "X"): 20000}, D("3200.00"))


def test_a_plan_worse_than_doing_nothing_is_never_shown(monkeypatch):
    monkeypatch.setattr(solver, "_solve", lambda *_: ([500], True))
    plan = optimise([candidate([(10000, 100)], 102)], realised=[], settings=FREE)
    assert (plan.orders, plan.proven) == ([], False)


def brute_force(candidates, realised, allowed=lambda quantities: True, locked=None, likelihood=D(1)):
    """Probeert elke toegelaten combinatie. Zelfde grens als de solver: nooit (verder) boven de vrijstelling gaan dan met
    de verkopen en vastgezette orders die er al zijn."""
    def net(results, person):
        return sum((shares(o)[person] * g for o, g in results), D(0))

    def outcome(quantities):
        results, costs = list(realised), D(0)
        for c, quantity in zip(candidates, quantities):
            left, gain = D(quantity), D(0)
            for lot in c.lots:
                taken = min(left, lot.quantity)
                gain += taken * (c.price - lot.cost)
                left -= taken
            results.append((c.ownership, gain))
            costs += 2 * quantity * c.price * c.tob + (2 * c.fixed_fee if quantity else 0)
        return results, costs

    fixed, _ = outcome([(locked or {}).get(c.key, 0) for c in candidates])

    def value(quantities):
        results, costs = outcome(quantities)
        if any(net(results, p) > max(D(10000), net(realised, p), net(fixed, p)) for p in (0, 1)):
            return D("-Infinity")
        harvested = sum((g for _, g in results[len(realised):]), D(0))
        total = likelihood * harvested * D("0.1") - costs
        for person in (0, 1):
            a = assess([shares(o)[person] * g for o, g in results])
            total += -a.tax + likelihood * next_year_supplement(a.exempt) * D("0.1")
        return total
    return max(value(q) for q in product(*[range(0, int(sum(l.quantity for l in c.lots)) + 1) for c in candidates])
               if allowed(q))


@pytest.mark.parametrize("owner_a, owner_b, realised", [
    (Ownership.COMMON, Ownership.COMMON, 0), (Ownership.PARTNER_A, Ownership.COMMON, 3000),
    (Ownership.PARTNER_A, Ownership.PARTNER_B, 9000), (Ownership.COMMON, Ownership.PARTNER_B, 21000)])
def test_matches_exhaustive_search(owner_a, owner_b, realised):
    candidates = [candidate([(10, 900), (25, 700)], 1000, "a", owner_a, fixed="3"),
                  candidate([(15, 1100), (25, 500)], 1000, "b", owner_b, fixed="2")]
    earlier = [(Ownership.COMMON, D(realised))]
    assert float(optimise(candidates, earlier, FREE).value) == pytest.approx(float(brute_force(candidates, earlier)), abs=0.02)


def test_prefers_one_order_over_crumbs_that_save_almost_nothing():
    candidates = [candidate([(2500, 10)], 20, "groot"), candidate([(40, 9)], 20, "kruimel")]
    assert len(optimise(candidates, realised=[], settings=FREE).orders) == 2
    effort = Settings(likelihood=D(1), margin=D(0), spread=D(0), effort=D(10))
    plan = optimise(candidates, realised=[], settings=effort)
    assert list(sold(plan)) == [("groot", "X")]
    assert plan.costs == D("96.00")  # moeite is geen kost


GAINS = [candidate([(10, 600)], 1000, "a", fixed="3"), candidate([(12, 700)], 1000, "b", Ownership.PARTNER_A, fixed="2"),
         candidate([(4, 1200), (8, 500)], 1000, "c", fixed="1")]
LOSSES = [candidate([(6, 1400)], 1000, "a", fixed="3"), candidate([(10, 1250)], 1000, "b", Ownership.PARTNER_A, fixed="2"),
          candidate([(4, 1200), (8, 500)], 1000, "c", fixed="1")]


@pytest.mark.parametrize("candidates, realised, likelihood, plans", [
    (GAINS, 17000, 1, {None: 5, 0: 2, 1: 3}), (LOSSES, 25000, 0.3, {None: 8, 0: 4, 1: 4})])
@pytest.mark.parametrize("keep", [None, 0, 1])  # zet na het eerste voorstel niets vast, of één van de orders
def test_each_next_plan_is_the_best_one_left(candidates, realised, likelihood, plans, keep):
    earlier, locked, shown = [(Ownership.COMMON, D(realised))], {}, []
    settings = Settings(likelihood=D(str(likelihood)), margin=D(0), spread=D(0))

    def allowed(quantities):
        plan = {c.key: q for c, q in zip(candidates, quantities) if q}
        return (locked.items() <= plan.items()
                and not any(locked.items() <= old.items() and old.keys() <= plan.keys() for old in shown))

    while True:
        plan = optimise(candidates, earlier, settings, locked=locked, shown=shown)
        assert allowed([sold(plan).get(c.key, 0) for c in candidates])
        best = brute_force(candidates, earlier, allowed, locked, settings.likelihood)
        assert float(plan.value) == pytest.approx(float(best), abs=0.02)
        assert plan.proven
        shown.append(sold(plan))
        if sold(plan) == locked:
            break
        if len(shown) == 1 and keep is not None:
            locked = dict([list(sold(plan).items())[keep]])
    assert len(shown) == plans[keep]


def test_a_locked_order_keeps_its_quantity():
    candidates = [candidate([(10000, 10)], 20, "a"), candidate([(10000, 12)], 20, "b")]
    assert sold(optimise(candidates, [], FREE)) == {("a", "X"): 2000}
    assert sold(optimise(candidates, [], FREE, locked={("b", "X"): 500})) == {("a", "X"): 1600, ("b", "X"): 500}


def test_a_locked_order_stays_when_the_price_rose_past_the_exemption():
    # 2.000 stuks vastgezet aan 20 euro. Aan 21 euro is dat 22.000 winst: elk 1.000 boven de vrijstelling.
    plan = optimise([candidate([(10000, 10)], 21, "a"), candidate([(10000, 10)], 21, "b")], [], FREE, locked={("a", "X"): 2000})
    assert sold(plan) == {("a", "X"): 2000}
    assert [p.taxable for p in plan.after] == [1000, 1000]


def test_no_plan_is_left_when_every_order_is_locked():
    locked = {("r1", "X"): 2000}
    assert sold(optimise([candidate([(10000, 10)], 20)], [], FREE, locked=locked, shown=[locked])) == locked


def test_a_combination_you_saw_does_not_return_with_another_quantity():
    # gezien: a met 1 stuk c. Zet je daarna 2 stuks c vast, dan is a met 2 stuks c geen nieuw voorstel.
    earlier, seen = [(Ownership.COMMON, D(17000))], {("a", "X"): 8, ("c", "X"): 1}
    assert ("a", "X") not in sold(optimise(GAINS, earlier, FREE, locked={("c", "X"): 2}, shown=[seen]))
    # stond c er alleen in, met een ander aantal, dan blijven er wel nog voorstellen over
    assert ("a", "X") in sold(optimise(GAINS, earlier, FREE, locked={("c", "X"): 2}, shown=[{("c", "X"): 1}]))
