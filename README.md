# Meerwaardebelasting

Sinds 1 januari 2026 betaal je in België 10% belasting op de winst bij verkoop van aandelen, ETF's en andere financiële
activa. Per persoon en per jaar is € 10.000 winst vrijgesteld. Wat je van die vrijstelling niet gebruikt, ben je
grotendeels kwijt.

Deze toepassing berekent voor je hele gezin welke winst je nog vóór 31 december belastingvrij kunt vastklikken: wat je
verkoopt, op welke rekening, hoeveel stuks, wat het kost en wat je daarna moet aangeven. Ze draait volledig op je eigen
computer.

![Voorbeeld van de berekening, met fictieve cijfers](docs/voorbeeld.png)

> Dit is een berekening op basis van je eigen gegevens en aannames, geen beleggingsadvies en geen fiscaal advies. Je beslist zelf
> of je een order plaatst. Controleer de cijfers en vraag bij twijfel raad aan een fiscalist.

## Starten

Je hebt enkel [uv](https://docs.astral.sh/uv/getting-started/installation/) nodig.

```sh
git clone https://github.com/woutervanranst/meerwaardebelasting.git && cd meerwaardebelasting
uv run meerwaarde
```

Je browser opent op <http://127.0.0.1:8026>. Sleep je exports op de pagina en vul aan wat ontbreekt; de berekening past zich
meteen aan. Eerst eens proberen? Gebruik de verzonnen bestanden in [`voorbeelden/`](voorbeelden) en vul bij
DEGIRO 120 stuks in. Bij het IBKR-voorbeeld (`voorbeeld-ibkr.csv`) hoef je niets in te vullen.

**Privacy.** Je bestanden worden nergens opgeslagen en verlaten je computer niet. Alleen de ISIN, naam of beurscode van een
effect gaat naar Yahoo Finance, om de koers op te zoeken. Je aantallen en bedragen gaan niet mee.

## Welke exports heb je nodig?

Neem telkens **1 januari 2026 tot vandaag**, voor alle rekeningen van beide partners. Een export vanaf de opening van de
rekening werkt ook.

| Platform | Nodig | Zelf in te vullen | Niet nodig |
|---|---|---|---|
| Saxo België, Saxo Nederland | Transactie- en saldorapport (pdf), één per rekening | niets | Portefeuillerapport |
| DEGIRO | Transacties (pdf) | huidig aantal per fonds | Rekeningoverzicht |
| BUX | Transaction history (csv) | huidig aantal per fonds | |
| IBKR (Interactive Brokers) | [Activity Flex Query](#ibkr-de-activity-flex-query-maken) (csv) | niets | Activity Statement |

Het aantal op 31 december 2025 rekent de toepassing terug uit je huidige aantal en je verrichtingen van 2026. Je hebt dus geen
schermafdruk van eind 2025 nodig, en ook niet de totale waarde van je portefeuille toen. Wat telt, is de slotkoers per
effect op die dag. De toepassing zoekt die op en je kunt ze aanpassen.

### IBKR: de Activity Flex Query maken

Het standaard Activity Statement werkt niet: daarin ontbreken onder meer de wisselkoersen en de ISIN per verrichting. Je maakt
één keer een **Activity Flex Query**, die je daarna telkens opnieuw kunt uitvoeren.

1. Vink drie secties aan, en selecteer in elke sectie alle velden:

   | Sectie | Detailniveau |
   |---|---|
   | Open Positions | enkel Summary, niet per lot |
   | Trades | enkel Executions |
   | Currency Conversion Rate (in het bestand heet ze Conversion Rates) | |

   Andere secties mag je laten staan; de toepassing slaat ze over.
2. Stel het formaat in:
   - csv, met header- en trailerrecords, kolomkoppen en sectiecodes (*header and trailer records, column headers, section codes*);
   - datum als `yyyy-MM-dd`, tijd als `HHmmss`, met `;` ertussen.
3. Voer de query uit voor **1 januari 2026 tot vandaag** (in 2026 is dat *Year to Date*) en sleep het csv-bestand op de pagina.

IBKR stopt bij de laatste afgesloten beursdag. Een verrichting van vandaag staat er pas morgen in: voer de query dan opnieuw uit.

Opties, futures, CFD's en andere effecten die geen aandeel of ETF zijn, rekent de toepassing niet mee. Je krijgt er een melding
van en rekent ze zelf na.

## De redenering

Verkoop je een fonds met winst en koop je het meteen terug, dan blijf je belegd maar ligt je nieuwe aankoopprijs hoger.
Over de winst tot die koers betaal je later geen belasting meer. Dat kost wel twee keer beurstaks, makelaarskosten en
spread. Het loont dus **alleen als je verwacht later in één jaar meer winst te nemen dan je vrijstelling**. Verkoop je later
rustig gespreid, dan bespaar je niets en ben je de kosten kwijt. Daarom toont de berekening vanaf welke kans het loont.

```mermaid
flowchart TD
    A["Begin december: verzamel de exports<br/>van beide partners"] --> B{"Normaal beheer van privévermogen,<br/>zonder bijzonder regime?"}
    B -- "Nee of onzeker" --> Z["Niet optimaliseren.<br/>Vraag raad aan een fiscalist"]
    B -- "Ja" --> C["Winst per verkoop: FIFO per effectenrekening.<br/>Aankoopprijs = slotkoers 31/12/2025,<br/>of de echte prijs als je kocht vanaf 2026"]
    C --> D{"Van wie is de rekening?"}
    D -- "Gemeenschappelijk" --> E["Elk de helft,<br/>op wiens naam ze ook staat"]
    D -- "Eigen goed" --> F["Volledig voor die partner.<br/>Vrijstelling is niet overdraagbaar"]
    E --> G["Per partner: winst − verlies van 2026"]
    F --> G
    G --> H{"Boven € 10.000?"}

    H -- "Ja" --> I{"Heb je posities met verlies,<br/>en weegt 10% op tegen de kosten?"}
    I -- "Ja" --> J["Neem verlies vóór 31 december.<br/>Het is niet overdraagbaar naar 2027"]
    I -- "Nee" --> K["Betaal 10% op het deel boven € 10.000.<br/>Stel verdere verkopen uit tot januari"]

    H -- "Nee" --> L["Neem geen verlies om fiscale redenen:<br/>het levert nu niets op en is niet overdraagbaar"]
    L --> M{"Verwacht je later in één jaar<br/>meer winst dan je vrijstelling?"}
    M -- "Nee" --> N["Doe niets"]
    M -- "Ja" --> O{"Verwachte besparing groter dan<br/>2 × (beurstaks + kosten + spread)<br/>+ verloren extra vrijstelling van 2027?"}
    O -- "Nee" --> N
    O -- "Ja" --> P["Verkoop tot net onder de vrijstelling,<br/>eerst waar de winst per verhandelde euro het grootst is.<br/>Koop terug als je belegd wilt blijven"]

    J --> Q["Bewaar je bewijsstukken<br/>en doe aangifte in 2027"]
    K --> Q
    N --> Q
    P --> Q
```

Wat hier anders is dan in de meeste schema's die je online vindt:

- **FIFO loopt per effectenrekening**, niet over al je rekeningen samen. Je kiest dus mee welke stukken je verkoopt.
- **De overdracht van € 1.000 telt pas vanaf inkomsten 2027.** Voor 2026 is de vrijstelling exact € 10.000. Gebruik je in
  2026 meer dan € 1.000, dan neem je niets mee naar 2027.
- **Verlies gaat eerst van je winst af**, en dan pas komt de vrijstelling. Verlies nemen terwijl je nog vrijstelling hebt,
  levert niets op. Een turbo die waardeloos afloopt, telt ook als verlies.
- **Kosten en beurstaks zijn niet aftrekbaar.**
- **Een hogere aankoopprijs van vóór 2026 vervalt als je verkoopt.** Die mag je tot eind 2030 gebruiken, maar niet meer voor
  stukken die je verkocht en terugkocht. De toepassing trekt dat af van het voordeel. Vul het gemiddelde per persoon in, over al
  je rekeningen samen.
- **Alleen Belgische banken** houden de meerwaardebelasting in of melden ze aan de fiscus. Bij DEGIRO, BUX, IBKR en Saxo Nederland
  doe je dat zelf.

### Beurstaks

Je betaalt beurstaks bij de verkoop en nog eens bij de terugkoop. Vaak is dat de grootste kost.

| Tarief | Plafond per verrichting | Voor |
|---|---|---|
| 0,12% | € 1.300 | Fondsen uit de EER, behalve de groep hieronder |
| 1,32% | € 4.000 | Kapitaliserende fondsen die in België geregistreerd zijn |
| 0,35% | € 1.600 | Aandelen en de meeste andere effecten |

**Kijk het tarief van je fonds na.** Aan 1,32% loont verkopen en terugkopen zelden. De toepassing haalt het tarief uit de kosten die
BUX en Saxo België aanrekenden. Kent ze het niet, dan neemt ze 0,12% aan voor een fonds, meldt ze dat bij het order en toont ze wat
1,32% zou kosten.

Saxo België, DEGIRO en BUX houden de beurstaks zelf in. IBKR houdt ze niet in. In de rapporten van Saxo Nederland staat geen beurstaks: kijk dat na op je
borderel. Wordt ze niet ingehouden, dan geef je ze zelf aan en betaal je ze uiterlijk op de laatste werkdag van de tweede maand
na de verrichting. De toepassing toont het bedrag en de datum voor de berekende orders, niet voor je vroegere verrichtingen.

## Het model

[`solver.py`](src/meerwaarde/solver.py) gebruikt CP-SAT uit [Google OR-Tools](https://developers.google.com/optimization).

- **Beslissing:** hoeveel hele stuks je per positie verkoopt en terugkoopt.
- **Doel:** de kans dat je deze winst later belast zou zien × 10% × de vastgeklikte winst, min de belasting van dit jaar,
  alle kosten en de waarde van de extra vrijstelling die in 2027 vervalt.
- **Voorwaarden:** oudste stukken eerst, elke partner binnen de eigen vrijstelling, en een marge voor koersstijging tot aan
  je order.

Beide partners zitten in één model, dus het resultaat is het optimum voor het gezin en niet per persoon. Dat optimum geldt voor
2026 en voor de aannames hieronder. Het is geen plan over meerdere jaren: wat je later bespaart, hangt af van wanneer en aan welke
koers je dan verkoopt. Het model rekent ook geen rente: de kosten betaal je nu, de besparing komt misschien pas over vele jaren.
Ligt je verkoop nog ver weg, zet de kans dan lager. Vindt de solver binnen 20 seconden geen bewezen optimum, dan staat dat bij het
resultaat.

Het resultaat wordt daarna exact herrekend buiten de solver. Een plan dat slechter is dan niets doen, wordt niet getoond. De tests
vergelijken de solver met een berekening die alle combinaties probeert.

De kans (75%), de koersmarge (0,5%), de spread (0,05%) en de kosten per order zijn schattingen. Je past ze aan op de pagina.
Bij Saxo België komt daar 0,25% wisselkosten per order bij voor effecten in een andere munt dan de euro.
Het standaardbedrag voor IBKR is voorlopig en nog niet nagekeken in de tarievenlijst van IBKR: vul je eigen tarief in.

## De regels en hun bron

"rn." is het randnummer in circulaire 2026/C/74.

| Regel | Bron |
|---|---|
| 10% op de nettowinst boven € 10.000 per persoon | rn. 92 |
| Gemeenschappelijk goed: elke partner geeft de helft aan. Eigen goed: enkel de eigenaar | rn. 15 |
| De transactiedatum bepaalt het jaar, niet de vereffening | rn. 18 |
| Laatste volle beursdag van 2026 in Brussel, Amsterdam en Parijs: 30 december. Op 31 december is het een halve dag | [Euronext](https://www.euronext.com/en/trade/trading-hours-holidays) |
| Laatste beursdag van 2026 op Xetra: 30 december, slotveiling om 14 uur. Op 24 en 31 december is Xetra dicht | [Deutsche Börse](https://www.cashmarket.deutsche-boerse.com/resource/blob/5673886/22764993c4b1617c5f465186066344e6/data/Final%20trading%20session%202026.pdf) |
| Extra vrijstelling van hoogstens € 1.000 per jaar, voor het eerst te gebruiken voor inkomsten 2027 | rn. 93-97 |
| Je kiest vrij wanneer je winst neemt; de vrijstellingen optimaal benutten is geen misbruik | rn. 101 |
| Kosten en beurstaks zijn niet aftrekbaar | rn. 130, 171 |
| FIFO per effectenrekening | rn. 144 |
| Een aankoopprijs die je niet kunt bewijzen, telt als nul | rn. 148 |
| Effecten van vóór 2026: waarde op 31/12/2025, voor beursgenoteerde effecten de slotkoers | rn. 156-158 |
| Vreemde munt: wisselkoers bij aankoop, bij verkoop en op 31/12/2025 | rn. 129, 166 |
| Tot eind 2030 mag je een hogere historische aankoopprijs gebruiken, maar niet om verlies te maken. Het gemiddelde telt, per belastingplichtige | rn. 167-168 |
| Verlies telt enkel in hetzelfde jaar, bij dezelfde persoon en in dezelfde categorie | rn. 174 |
| Beurstaks: plafonds, aangifte en uiterste datum | [FOD Financiën](https://financien.belgium.be/nl/experten_partners/investeerders/taks-op-beursverrichtingen) |
| Beurstaks: welk tarief voor welk fonds | [Test-Aankoop](https://www.test-aankoop.be/invest/beleggen/fiscaliteit-and-rechten/dossiers/beurstaks-tob/beurstaks-etf-tob-belgie), geen officiële bron |
| Beurstaks: wie ze inhoudt | [BUX](https://bux.com/nl/kennis/nieuwsfeatures/belgische-belasting-bij-bux/) zelf; voor DEGIRO [Test-Aankoop](https://www.test-aankoop.be/invest/fiscaliteit-en-wetgeving/belastingheffing/news/2022/12/buitenlandse-brokers-verplichting-trade-republic-bux-mexem) |

**Wat onzeker blijft.** De circulaire zegt niets over meteen terugkopen. Er staat geen wachttijd in, maar ook geen
uitdrukkelijke goedkeuring. [Decostere](https://www.decostere.be/updates/fiscale-optimalisatie-ingevolge-de-nieuwe-meerwaardebelasting)
beschrijft deze aanpak, met terugkoop van dezelfde effecten, zonder voorbehoud. De
[Vlaamse Federatie van Beleggers](https://www.vfb.be/artikel/slim-beleggen-voor-de-jaarwisseling-voorkom-een-dubbele-taks-en-verzilver-minderwaarde)
raadt bij verkopen rond het jaareinde wel aan om antimisbruikrisico's mee af te wegen. Geen van beide is een officiële bron.

Geraadpleegd in december 2026:

- [Wet van 6 april 2026](https://www.ejustice.just.fgov.be/eli/wet/2026/04/06/2026002780/justel), Belgisch Staatsblad
- [Circulaire 2026/C/74](https://www.minfin.fgov.be/myminfin-web/pages/public/fisconet/document/7f6b62c6-1baa-487a-8f59-c883dd5485c4),
  ook te lezen op de [blog van OECCBB](https://blog.oeccbb.be/nl/article/circulaire-2026c74-over-de-belasting-op-meerwaarden-op-financiele-activa-in-de-personenbelasting/31950)
- [FOD Financiën: meerwaardebelasting](https://fin.belgium.be/nl/particulieren/belastingaangifte/inkomsten/meerwaardebelasting)
- Saxo: [alle informatie op een rij](https://www.help.saxo/hc/nl-be/articles/28777959799965-Meerwaardebelasting-alle-informatie-op-een-rij),
  [bijkomende overzichten](https://www.help.saxo/hc/nl-be/articles/37225132878493-Meerwaardebelasting-en-bijkomende-overzichten) en
  [campagnepagina](https://www.home.saxo/nl-be/campaigns/meerwaardebelasting-arizona-regering)
- [Delen Private Bank](https://www.delen.bank/nl-be/blog/belasting-op-meerwaarden-wat-verandert-er-voor-uw-beleggingen)
- [BUX](https://bux.com/nl/kennis/nieuwsfeatures/belgische-belasting-bij-bux/)

## Je aangifte in 2027

Bij een opt-out geef je de meerwaarden zelf aan, ook als ze volledig vrijgesteld zijn. De toepassing toont nu al per partner de
meerwaarden, de minderwaarden, het vrijgestelde deel en de belasting. In welke vakken en codes je die invult, was in december 2026
nog niet gepubliceerd.

**Kom daarom in het voorjaar van 2027 terug.** Haal de nieuwste versie op met `git pull` en laad nieuwe exports op, van 1 januari 2026
tot die dag. Je ziet dan de bedragen tegen de koersen waaraan je echt verkocht hebt. Verkopen uit 2027 tellen niet mee.

## Wat de toepassing niet doet

- Andere regimes: aanmerkelijk belang, interne meerwaarden, speculatie, beroepsmatig beheer en obligatiefondsen die onder de
  roerende voorheffing van art. 19bis vallen.
- De aangifte zelf invullen: je krijgt de bedragen, maar [de vakken en codes zijn nog niet bekend](#je-aangifte-in-2027).
- Een effectenrekening van een minderjarig kind meerekenen. Het kind is dan zelf belastingplichtig, met een eigen vrijstelling.
- Een aandelensplitsing bij DEGIRO of BUX herkennen zonder koersbron. Vindt de toepassing geen koers en was er in 2026 een splitsing,
  dan klopt de winst van dat effect niet. Kijk altijd na of het berekende aantal op 31/12/2025 juist is.
- Een afgelopen turbo bij Saxo juist berekenen als je die deels vóór 2026 kocht. Het rapport toont niet hoeveel stuks afliepen; je
  krijgt daar een melding van.
- De opzoeking van koersen garanderen. Yahoo Finance is geen officiële bron en bevat soms fouten. Onwaarschijnlijke
  jaareindekoersen laat de toepassing leeg, zodat je ze zelf invult.

## Een platform toevoegen

Schrijf een module in [`adapters/`](src/meerwaarde/adapters) met twee functies en zet ze in de lijst `ADAPTERS`:

```python
def matches(upload: Upload) -> bool: ...        # herken je dit bestand?
def read(upload: Upload) -> list[Account]: ...  # vertaal het naar rekeningen met verrichtingen
```

De rest van de toepassing verandert niet. Houdt het platform de Belgische beurstaks in, zet het dan ook in `WITHHELD_BY` in
[`tob.py`](src/meerwaarde/tob.py). Voeg een verzonnen bestand toe in [`tests/fakes.py`](tests/fakes.py), nooit een echte
export: `.gitignore` en een test houden die tegen.

```sh
uv run pytest
```

Commits volgen [Arlo's Commit Notation](https://github.com/RefactoringCombos/ArlosCommitNotation), met één functie of fix per commit.

## Licentie

[MIT](LICENSE): je mag de code vrij gebruiken, aanpassen en verspreiden, zonder garantie.
