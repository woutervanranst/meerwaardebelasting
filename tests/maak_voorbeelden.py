"""Schrijft verzonnen exports naar voorbeelden/, om de toepassing mee uit te proberen.

De fondsen bestaan echt (zodat koersen opzoeken werkt); aantallen, prijzen en rekeningen zijn verzonnen.
Gebruik: uv run python tests/maak_voorbeelden.py
"""
from pathlib import Path

from fakes import bux_csv, degiro_pdf, ibkr_csv, ibkr_position, ibkr_trade, saxo_pdf

WORLD = ("Vanguard FTSE All-World\nUCITS ETF", "IE00BK5BQT80", "VWCE:xetr", "EUR")
FOLDER = Path(__file__).parent.parent / "voorbeelden"


def ibkr_example() -> bytes:
    """Een rekening met basismunt USD: een order in twee uitvoeringen, een verkoop in USD en de open posities."""
    account = "U0000000"
    vwce = {"isin": "IE00BK5BQT80", "name": "VANG FTSE AW USDA", "account": account, "Symbol": "VWCE"}
    vusd = {"isin": "IE00B3XXRP09", "name": "VANG S&P500 USDD", "account": account, "Symbol": "VUSD",
            "ListingExchange": "LSEETF", "CurrencyPrimary": "USD", "FXRateToBase": "1"}
    order = {**vwce, "FXRateToBase": "1.16", "IBOrderID": "1"}
    return ibkr_csv(
        trades=[ibkr_trade("2026-03-04;100412", "BUY", "6", "140.10", **order),
                ibkr_trade("2026-03-04;100415", "BUY", "4", "140.20", **order),
                ibkr_trade("2026-06-15;160233", "SELL", "20", "135.50", IBOrderID="2", **vusd)],
        positions=[ibkr_position("80", "155.00", FXRateToBase="1.17", **vwce),
                   ibkr_position("120", "145.00", **vusd)],
        rates=[("2026-03-04", "EUR", "1.16"), ("2026-06-15", "EUR", "1.15"), ("2026-12-16", "EUR", "1.17")])


def examples() -> dict[str, bytes]:
    return {
        "voorbeeld-saxo-belgie.pdf": saxo_pdf("Spaarpot", "11111/2222222EUR", [
            (*WORLD, "02-nov-2026", "900", "1,0000", "120,0000", "155,0000", "*")], [
            ("02-nov-2026", "ETF", WORLD[0], "EUR", "Koop 20\n@ 152,00 EUR", "20", "152,000", "1,0000", "-3.045,65", "-5,65"),
            ("15-jun-2026", "ETF", WORLD[0], "EUR", "Verkoop -100\n@ 150,00 EUR", "-100", "150,000", "1,0000", "14.980,00", "-20,00"),
            ("12-mei-2026", "MiniFuture", "Voorbeeldbedrijf\nTurbo Long 50", "EUR", "Aflossing op\neindvervaldag", "-", "0,000", "-", "20,00", "0"),
            ("04-mrt-2026", "MiniFuture", "Voorbeeldbedrijf\nTurbo Long 50", "EUR", "Koop 100\n@ 3,00 EUR", "100", "3,000", "1,0000", "-303,05", "-3,05")]),
        "voorbeeld-degiro.pdf": degiro_pdf([
            ("10-08-2026", "ISHARES CORE S&P 500", "IE00B5BMR087", 5, "640,0000"),
            ("11-05-2026", "ISHARES CORE S&P 500", "IE00B5BMR087", -8, "620,0000")]),
        "voorbeeld-bux.csv": bux_csv([
            ("2026-01-05", "BUY", "IE00B4ND3602", "iShares Physical Gold", "3.5", "72"),
            ("2026-04-07", "BUY", "IE00BK5BQT80", "Vanguard FTSE All-World", "2.25", "144"),
            ("2026-09-07", "SELL", "IE00BK5BQT80", "Vanguard FTSE All-World", "1", "151")]),
        "voorbeeld-ibkr.csv": ibkr_example(),
    }


def main() -> None:
    FOLDER.mkdir(exist_ok=True)
    for name, content in examples().items():
        (FOLDER / name).write_bytes(content)
        print(f"voorbeelden/{name}")


if __name__ == "__main__":
    main()
