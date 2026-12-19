"use strict";
// Alles zit in het geheugen van deze pagina. Herladen = opnieuw beginnen, er wordt niets bewaard.
const state = { accounts: [], prices: {}, fees: {}, evidence: "",
  plans: [], at: 0, // de voorstellen die je al zag, en welk er op het scherm staat
  locks: [], loosened: [], inputs: {}, busy: false };
const $ = (id) => document.getElementById(id);
const PHOTO = "2025-12-31";

// ---------- hulpjes ----------
function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (value === true) node.setAttribute(name, "");
    else if (value !== false && value != null) node.setAttribute(name, value);
  }
  // Vaste spatie na het euroteken, zodat een bedrag niet over twee regels valt.
  node.append(...children.filter((c) => c != null).map((c) => typeof c === "string" ? c.replaceAll("€ ", "€\u00a0") : c));
  return node;
}

function parse(text) {
  // Aanvaardt 1.250,5 en 1250.5; "1.250" is duizend tweehonderdvijftig.
  let t = String(text).trim().replace(/[\s€]/g, "");
  if (t === "") return null;
  if (t.includes(",")) t = t.replace(/\./g, "").replace(",", ".");
  else if (/^[1-9]\d{0,2}(\.\d{3})+$/.test(t)) t = t.replace(/\./g, "");
  return /^-?\d*\.?\d+$|^-?\d+\.$/.test(t) ? Number(t) : NaN;
}
const format = (value, digits = 2, least = digits) =>
  Number(value).toLocaleString("nl-BE", { minimumFractionDigits: least, maximumFractionDigits: digits });
const units = (value) => format(value, 6, 0);
const euro = (value, digits = 2) => (value < 0 ? "-" : "") + "€\u00a0" + format(Math.abs(value), digits, Math.min(digits, 2));

async function post(url, body) {
  const options = body instanceof FormData ? { method: "POST", body }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const response = await fetch(url, options);
  if (!response.ok) throw new Error(`Fout ${response.status}`);
  return response.json();
}

// ---------- bestanden ----------
async function addFiles(list) {
  if (!list.length) return;
  const form = new FormData();
  for (const file of list) form.append("files", file);
  $("messages").replaceChildren(el("p", { class: "msg" }, "Bestanden lezen…"));
  let result;
  try {
    result = await post("/api/bestanden", form);
  } catch (error) {
    $("messages").replaceChildren(el("p", { class: "msg fout" }, `De bestanden konden niet gelezen worden (${error.message}).`));
    return;
  }
  state.fees = result.fees;
  const messages = result.messages;
  for (const account of result.accounts) messages.push(...merge(account));
  $("messages").replaceChildren(...messages.map((m) => el("p", { class: `msg ${m.level}` }, m.text)));
  drawAccounts();
  await fetchPrices();
}

function merge(account) {
  const same = JSON.stringify(account.trades);
  if (!account.holdings_known) {
    if (state.accounts.some((a) => a.platform === account.platform && a.original === same))
      return [{ level: "info", text: `${account.platform}: dit bestand had je al toegevoegd.` }];
    // Het eerste vrije nummer, ook als je tussendoor een rekening verwijderde.
    const numbered = (n) => n > 1 ? ` ${n}` : "";
    let number = 1;
    while (state.accounts.some((a) => a.id === account.id + numbered(number))) number++;
    account.id += numbered(number); account.label += numbered(number);
  }
  // Een order van vóór deze export is misschien al uitgevoerd: zet ze niet nog eens vast.
  const locks = state.locks.length;
  state.locks = state.locks.filter((lock) => lock.account !== account.id);
  const loose = state.locks.length < locks ? " De orders die je daar vastzette, staan weer los." : "";
  account.original = same;
  account.ownership = "gemeenschappelijk";
  [account.fixed_fee, account.percent_fee] = state.fees[account.platform] || ["0", "0"];
  const index = state.accounts.findIndex((a) => a.id === account.id);
  if (index >= 0) {
    account.ownership = state.accounts[index].ownership;
    state.accounts[index] = account;
    return [{ level: "info", text: `${title(account)}: vervangen door het nieuwe bestand.${loose}` }];
  }
  state.accounts.push(account);
  return [];
}

// ---------- rekeningen ----------
const title = (account) => account.label.startsWith(account.platform) ? account.label : `${account.platform} – ${account.label}`;
const names = () => [$("name-a").value.trim() || "Partner A", $("name-b").value.trim() || "Partner B"];
const single = () => $("situation").value === "single";
const owner = (account) => single() ? "partner_a" : account.ownership;

function inTodaysUnits(account, trade) {
  const splits = state.prices[trade.instrument]?.splits || [];
  return splits.reduce((q, s) => (trade.date < s.date ? q * Number(s.ratio) : q), Number(trade.quantity));
}
function movement(account, key, sign) {
  return account.trades.filter((t) => t.instrument === key && t.date > PHOTO && Math.sign(t.quantity) === sign)
    .reduce((sum, t) => sum + Math.abs(inTodaysUnits(account, t)), 0);
}
function opening(account, key) {
  const now = account.holdings[key] ?? (account.holdings_known ? 0 : null);
  if (now == null) return null;
  const start = Number(now) - movement(account, key, 1) + movement(account, key, -1);
  return Math.abs(start) < 1e-5 ? 0 : start;
}

function drawAccounts() {
  $("s-accounts").hidden = !state.accounts.length;
  $("accounts").replaceChildren(...state.accounts.map(drawAccount));
}

function drawAccount(account) {
  const [a, b] = names();
  const choice = single() ? null : el("fieldset", { class: "choice" }, el("legend", {}, `Van wie is ${account.label}?`),
    ...[["gemeenschappelijk", "Gemeenschappelijk (50/50)"], ["partner_a", `Eigen van ${a}`], ["partner_b", `Eigen van ${b}`]]
      .map(([value, text]) => el("label", {},
        el("input", { type: "radio", name: `own-${account.id}`, value, checked: account.ownership === value,
          onchange: () => { account.ownership = value; drawPrices(); calculate(); } }), el("span", {}, text))));
  const head = el("div", { class: "account-head" }, el("h3", {}, title(account)), choice,
    el("button", { type: "button", class: "quiet", onclick: () => {
      state.accounts = state.accounts.filter((other) => other !== account);
      drawAccounts(); drawPrices(); calculate();
    } }, "Verwijderen"));
  return el("div", { class: "account" }, head,
    account.holdings_known ? null : drawHoldings(account),
    ...account.warnings.map((text) => el("p", { class: "msg" }, text)), drawFees(account));
}

function drawHoldings(account) {
  const rows = Object.values(account.instruments).map((instrument) => {
    const result = el("td", { class: "num" });
    const show = () => {
      const start = opening(account, instrument.key);
      result.className = start < 0 ? "num bad-text" : "num";
      result.textContent = start == null ? "–" : start < 0 ? `${units(start)} kan niet` : units(start);
      input.classList.toggle("bad", start == null || start < 0);
    };
    const value = account.holdings[instrument.key];
    const input = el("input", { inputmode: "decimal", "aria-label": `Nu in bezit: ${instrument.name}`,
      value: value == null ? "" : units(value),
      oninput: () => {
        const number = parse(input.value);
        if (number == null || Number.isNaN(number)) delete account.holdings[instrument.key];
        else account.holdings[instrument.key] = number;
        show(); drawPrices(); calculate();
      } });
    show();
    return el("tr", {}, el("td", {}, instrument.name), el("td", { class: "num" }, units(movement(account, instrument.key, 1))),
      el("td", { class: "num" }, units(movement(account, instrument.key, -1))), el("td", { class: "num" }, input), result);
  });
  return el("div", {},
    el("p", { class: "hint" }, `Vul in hoeveel stuks je vandaag hebt. Je vindt dat in de app van ${account.platform}.`),
    el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Fonds"),
      el("th", { class: "num" }, "Gekocht in 2026"), el("th", { class: "num" }, "Verkocht"),
      el("th", { class: "num" }, "Nu in bezit"), el("th", { class: "num" }, "Dus op 31/12/2025"))), el("tbody", {}, ...rows))),
    el("details", {}, el("summary", {}, "Fonds toevoegen dat je in 2026 niet verhandeld hebt"), drawAddFund(account)));
}

function drawAddFund(account) {
  const name = el("input", { autocomplete: "off" }), isin = el("input", { autocomplete: "off", size: "14" }),
    quantity = el("input", { inputmode: "decimal", size: "10" }), error = el("p", { class: "bad-text", role: "status" });
  return el("div", {}, el("div", { class: "row" }, el("label", {}, "Naam", name), el("label", {}, "ISIN", isin),
    el("label", {}, "Nu in bezit", quantity), el("button", { type: "button", onclick: async () => {
      const key = isin.value.trim().toUpperCase(), number = parse(quantity.value);
      if (!/^[A-Z]{2}[A-Z0-9]{9}\d$/.test(key)) { error.textContent = "Een ISIN heeft 12 tekens, bv. IE00B4L5Y983."; return; }
      if (!(number > 0)) { error.textContent = "Vul een aantal groter dan nul in."; return; }
      account.instruments[key] = { key, isin: key, name: name.value.trim() || key, currency: "EUR" };
      account.holdings[key] = number;
      drawAccounts(); await fetchPrices();
    } }, "Toevoegen")), error);
}

function drawFees(account) {
  const field = (label, property, factor) => {
    const input = el("input", { inputmode: "decimal", size: "6", value: format(account[property] * factor, 3, 0),
      oninput: () => {
        const number = parse(input.value);
        const valid = number != null && !Number.isNaN(number) && number >= 0;
        input.classList.toggle("bad", !valid);
        if (valid) { account[property] = String(number / factor); calculate(); }
      } });
    return el("label", {}, label, input);
  };
  return el("details", {}, el("summary", {}, "Kosten per order"), el("div", { class: "row" },
    field("Vast bedrag (€)", "fixed_fee", 1), field("Deel van het bedrag (%)", "percent_fee", 100)),
    el("p", { class: "hint" }, "Dit is een schatting. Kijk het tarief van je eigen rekening na."));
}

// ---------- koersen ----------
function needed() {
  // Enkel effecten waarvan een koers het resultaat beïnvloedt.
  const result = new Map();
  for (const account of state.accounts) for (const instrument of Object.values(account.instruments)) {
    const row = result.get(instrument.key) || { instrument, yearEnd: false, now: false, split: false, owners: new Set() };
    const start = opening(account, instrument.key);
    if (start == null || start > 0) { row.yearEnd = true; row.owners.add(owner(account)); }
    const now = account.holdings[instrument.key] ?? (account.holdings_known ? 0 : null);
    row.now ||= now == null || Number(now) > 0;
    row.split ||= instrument.key in account.split_dates;
    if (row.yearEnd || row.now || row.split) result.set(instrument.key, row);
  }
  return [...result.values()];
}

function knownPrices() {
  const expected = {}, early = {}, today = new Date().toISOString().slice(0, 10);
  for (const account of state.accounts) {
    const trades = [...account.trades].sort((x, y) => x.date.localeCompare(y.date));
    for (const trade of trades) {
      if (account.split_dates[trade.instrument]) continue;
      const known = { price: trade.price, date: trade.date };
      if (trade.date > PHOTO && trade.date < "2026-02-01") early[trade.instrument] ??= known;
      expected[trade.instrument] = known;
    }
    for (const [key, price] of Object.entries(account.last_prices)) expected[key] = { price, date: today };
  }
  return { expected, early };
}

async function fetchPrices() {
  const instruments = needed().map((row) => row.instrument);
  if (instruments.length) {
    $("s-prices").hidden = false;
    $("price-status").textContent = "Koersen opzoeken…";
    try {
      const quotes = await post("/api/koersen", { instruments, ...knownPrices() });
      for (const [key, quote] of Object.entries(quotes)) {
        const old = state.prices[key] || {};
        state.prices[key] = { ...old, now: quote.now ?? old.now, splits: quote.splits, source: quote.source,
          year_end: old.typed ? old.year_end : quote.year_end };
      }
      $("price-status").textContent = `Bijgewerkt om ${new Date().toLocaleTimeString("nl-BE", { hour: "2-digit", minute: "2-digit" })}.`;
    } catch {
      $("price-status").textContent = "Opzoeken is niet gelukt. Vul de koersen zelf in.";
    }
  }
  for (const account of state.accounts) for (const [key, price] of Object.entries(account.last_prices)) {
    state.prices[key] ??= {};
    if (state.prices[key].now == null) Object.assign(state.prices[key], { now: price, source: "je Saxo-rapport" });
  }
  drawAccounts(); drawPrices(); calculate();
}

function drawPrices() {
  const rows = needed();
  $("s-prices").hidden = !rows.length;
  const field = (key, property, label, short, price = (state.prices[key] ??= {})) => {
    const value = price[property];
    const factor = property === "tob" ? 100 : 1;
    const input = el("input", { inputmode: "decimal", class: short ? "short" : "", "aria-label": label,
      "data-tob": property === "tob" ? key : null,
      value: value == null ? "" : format(value * factor, 4, short ? 0 : 2),
      onchange: () => {
        const number = parse(input.value);
        price[property] = number == null || Number.isNaN(number) ? null : number / factor;
        if (property === "year_end") price.typed = number != null;
        drawPrices(); calculate();
      } });
    if (value == null && ["year_end", "now"].includes(property)) input.classList.add("bad");
    return input;
  };
  const who = { gemeenschappelijk: "Gemeenschappelijk", partner_a: names()[0], partner_b: names()[1] };
  // De wet neemt het gemiddelde per belastingplichtige (rn. 168), dus één veld per eigenaar.
  const historicalFields = ({ instrument: { key, name }, owners }) => [...owners].map((person) => {
    const input = field(key, person, `Gemiddelde aankoopprijs vóór 2026 van ${name}, ${who[person]}`, false,
      (state.prices[key] ??= {}).historical ??= {});
    return owners.size > 1 ? el("label", {}, who[person], input) : input;
  });
  const splitField = (row) => {
    const key = row.instrument.key, splits = state.prices[key]?.splits || [];
    if (splits.length) return el("span", { class: "source" }, splits.map((s) => `split ${format(s.ratio, 4, 0)} voor 1`).join(", "));
    if (!row.split) return null;
    const day = state.accounts.map((a) => a.split_dates[key]).find(Boolean);
    const input = el("input", { class: "short bad", inputmode: "decimal", "aria-label": "Nieuwe stukken per oud stuk", onchange: () => {
      const number = parse(input.value);
      if (number > 0) { (state.prices[key] ??= {}).splits = [{ date: day, ratio: number }]; drawAccounts(); drawPrices(); calculate(); }
    } });
    return el("span", {}, "nieuwe stukken per oud stuk ", input);
  };
  $("prices").replaceChildren(
    el("thead", {}, el("tr", {}, el("th", {}, "Effect"), el("th", { class: "num" }, "31/12/2025"), el("th", { class: "num" }, "Nu"),
      el("th", { class: "num" }, "Beurstaks %"), el("th", { class: "num" }, "Aankoopprijs vóór 2026"), el("th", {}, "Bron"))),
    el("tbody", {}, ...rows.map((row) => {
      const { key, name } = row.instrument;
      return el("tr", {}, el("td", {}, name),
        el("td", { class: "num" }, row.yearEnd ? field(key, "year_end", `Slotkoers 31/12/2025 van ${name}`) : "niet nodig"),
        el("td", { class: "num" }, row.now ? field(key, "now", `Huidige koers van ${name}`) : "verkocht"),
        el("td", { class: "num" }, row.now ? field(key, "tob", `Beurstaks in procent van ${name}`, true) : ""),
        el("td", { class: "num" }, ...historicalFields(row)),
        el("td", { class: "source" }, state.prices[key]?.source || "zelf in te vullen", " ", splitField(row) || ""));
    })));
}

// ---------- berekening ----------
let timer, run = 0;
function calculate() {
  clearTimeout(timer); run++; state.busy = true;
  timer = setTimeout(calculateNow, 250);
}

async function calculateNow() {
  $("s-advice").hidden = !state.accounts.length;
  if (!state.accounts.length) return;
  const percent = (id) => { const n = parse($(id).value); return n >= 0 ? n / 100 : 0; };
  const missing = state.accounts.flatMap((account) => account.holdings_known ? [] : Object.values(account.instruments)
    .filter((i) => account.holdings[i.key] == null).map((i) => `${i.name} (${account.label}): vul in hoeveel stuks je nu hebt.`));
  if (missing.length) return drawProblems(missing);
  const prices = Object.fromEntries(Object.entries(state.prices).map(([key, p]) =>
    [key, { year_end: p.year_end, now: p.now, historical: p.historical, tob: p.tob, splits: p.splits || [] }]));
  const accounts = state.accounts.map((a) => ({ ...a, ownership: owner(a) }));
  state.inputs = { accounts, prices, partner_names: names(), settings: {
    likelihood: $("likelihood").value / 100, margin: percent("margin"), spread: percent("spread"), effort: parse($("effort").value) || 0 } };
  await search([]);
}

async function search(shown) {
  const current = ++run;
  state.busy = true;
  try {
    const result = await post("/api/berekening",
      { ...state.inputs, locked: state.locks.map((lock) => ({ ...choice(lock), place: lock.place })), shown: shown.map((plan) => plan.orders.map(choice)) });
    if (current !== run) return;
    if (result.problems.length) return drawProblems(result.problems);
    for (const lock of state.locks.filter((l) => result.released.some((r) => samePosition(l, r))))
      state.loosened.push(`${lock.title} staat niet meer vast: zoveel stuks heb je daar niet meer.`);
    state.locks = state.locks.filter((l) => !result.released.some((r) => samePosition(l, r)));
    state.plans = [...shown, result];
    drawPlan(shown.length);
  } catch (error) {
    if (current !== run) return;
    if (!shown.length) return drawProblems([`Berekenen is niet gelukt (${error.message}). Kijk de ingevulde waarden na.`]);
    state.busy = false;
    $("plan-note").textContent = `Zoeken is niet gelukt (${error.message}). Probeer opnieuw.`;
  }
}

// ---------- voorstellen ----------
const choice = ({ account, instrument, quantity }) => ({ account, instrument, quantity });
const samePosition = (a, b) => a.account === b.account && a.instrument === b.instrument;
const has = (orders, order) => orders.some((o) => samePosition(o, order) && o.quantity === order.quantity);

function toggleLock(order) {
  const locked = has(state.locks, order);
  state.locks = state.locks.filter((lock) => !samePosition(lock, order));
  if (!locked) state.locks.push({ ...choice(order), place: state.plans[state.at].orders.indexOf(order),
    title: `${units(order.quantity)} stuks ${order.name} op ${order.account_label}` });
  state.loosened = [];
  state.plans.length = state.at + 1; // wat hierna kwam, hield nog geen rekening met deze keuze
  if (state.busy) calculate(); else drawBrowse();
}

function browse(step) {
  if (state.busy) return;
  if (state.plans[state.at + step]) return drawPlan(state.at + step);
  $("plan-note").textContent = "Zoeken…";
  search(state.plans);
}

function drawPlan(index) {
  state.at = index;
  $("print").hidden = false;
  drawAdvice(state.plans[index]);
  drawBrowse();
}

function drawBrowse() {
  const { plans, at, locks } = state, plan = plans[at];
  const done = plans.some(({ orders }) => orders.length === locks.length && orders.every((order) => has(locks, order)));
  const last = done && at === plans.length - 1, missing = locks.filter((lock) => !has(plan.orders, lock));
  state.busy = false;
  $("browse").hidden = !plans[0].orders.length;
  $("previous").disabled = at === 0;
  $("next").disabled = last;
  $("plan-number").textContent = `Voorstel ${at + 1}`;
  $("plan-note").classList.toggle("no-print", !at && !missing.length); // enkel uitleg over de knoppen
  $("plan-note").textContent = [at ? compare(plan, plans[0]) : last ? "" : "Zet vast wat je wilt uitvoeren. Met → zoek je het beste voorstel voor de rest.",
    missing.length ? `Niet in dit voorstel, wel vastgezet: ${missing.map((lock) => lock.title).join(", ")}.` : "",
    last ? "Er is geen ander voorstel meer." : ""].filter(Boolean).join(" ");
}

function compare(plan, first) {
  const money = Math.round(plan.totals.value - first.totals.value), orders = plan.orders.length - first.orders.length;
  const size = Math.abs(orders), more = orders > 0 ? "meer" : "minder";
  return `Brengt ${money ? `${euro(Math.abs(money), 0)} ${money > 0 ? "meer" : "minder"} op dan` : "evenveel op als"} voorstel 1`
    + `${size ? `, met ${size} ${size > 1 ? "orders" : "order"} ${more}` : ""}.`
    + (money > 0 && orders > 0 ? ` Het staat lager omdat elke order minstens ${euro(state.inputs.settings.effort, 0)} moet opleveren.` : "");
}

// ---------- afdrukken ----------
let opened = [];
window.addEventListener("beforeprint", () => {
  const { settings } = state.inputs, people = single() ? names().slice(0, 1) : names();
  if (!settings) return;
  $("print-info").textContent = `${people.join(" en ")}, berekend op ${new Date().toLocaleDateString("nl-BE")}. Aannames: `
    + `${format(settings.likelihood * 100, 0)}% kans dat de winst later belast zou zijn, koersmarge ${format(settings.margin * 100, 2, 0)}%, `
    + `spread ${format(settings.spread * 100, 2, 0)}%, een order moet minstens ${euro(settings.effort, 0)} opleveren.`;
  opened = [...document.querySelectorAll("#advice details:not([open])")];
  for (const details of opened) details.open = true;
});
window.addEventListener("afterprint", () => { for (const details of opened) details.open = false; });

function drawProblems(problems) {
  state.plans = []; state.busy = false;
  $("browse").hidden = $("print").hidden = true;
  $("advice").replaceChildren(el("p", {}, "Nog even aanvullen, dan volgt de berekening:"),
    ...problems.map((text) => el("p", { class: "msg fout" }, text)));
}

function drawAdvice(result) {
  state.evidence = result.evidence_csv;
  const people = single() ? result.partners.slice(0, 1) : result.partners;
  const parts = [...state.loosened.map((text) => el("p", { class: "msg" }, text)), el("p", { class: "headline" }, result.summary)];
  parts.push(...result.orders.map(drawOrder));
  if (result.orders.length) {
    const even = result.totals.break_even;
    if (even != null && result.orders.every((o) => o.kind === "winst")) parts.push(el("p", {},
      `Dit loont als de kans minstens ${format(even * 100, 0)}% is dat je deze winst later wél belast zou zien.`));
    parts.push(el("p", { class: "hint" }, "De transactiedatum telt, niet de vereffening. Handelen kan dus tot en met 30 december; Xetra sluit die dag al om 14\u00a0uur. "
      + "De circulaire zegt dat de vrijstelling optimaal benutten geen misbruik is (randnummer 101), maar zegt niets over meteen terugkopen."));
  }
  if (result.orders.length) parts.push(...drawStockTax(result.stock_tax));
  parts.push(el("h3", { class: "sub" }, "Gebruik van de vrijstelling"), ...people.map(drawMeter),
    el("p", { class: "hint" }, el("span", { class: "key", style: "background:var(--used)" }), "al gerealiseerd  ",
      el("span", { class: "key", style: "background:var(--accent)" }), "na deze orders"));
  parts.push(el("h3", { class: "sub" }, `Voor je aangifte in ${result.tax_return.assessment_year}`), drawReturn(people, result.orders.length > 0), drawComeBack(),
    el("ul", {}, ...result.tax_return.notes.map((note) => el("li", {}, note))),
    el("button", { type: "button", onclick: download }, "Bewijsdossier downloaden (csv)"),
    el("p", { class: "hint no-print" }, "Het bewijsdossier bevat de verkopen uit je exports. Maak het na je laatste order opnieuw, met nieuwe exports."));
  parts.push(el("details", {}, el("summary", {}, "Alle verkopen van 2026"), drawSales(result.sales)),
    el("details", {}, el("summary", {}, "Alle posities en hun latente winst"), drawPositions(result.positions)));
  $("advice").replaceChildren(...parts);
  // Toon het gebruikte tarief waar de gebruiker er zelf geen invulde.
  for (const input of document.querySelectorAll("[data-tob]")) {
    const position = result.positions.find((p) => p.instrument === input.dataset.tob);
    if (position) input.placeholder = format(position.tob * 100, 2);
  }
}

function drawOrder(order) {
  const harvest = order.kind === "winst";
  const title = `${order.account_label}: ${units(order.quantity)} stuks ${order.name} verkopen${harvest ? " en terugkopen" : ""}`;
  const lock = el("button", { type: "button", class: "lock", onclick: () => { toggleLock(order); show(); } });
  const show = () => {
    const locked = has(state.locks, order);
    lock.textContent = locked ? "Vastgezet" : "Vastzetten";
    lock.setAttribute("aria-pressed", locked);
    card.classList.toggle("locked", locked);
  };
  const card = el("article", { class: "order" }, el("div", { class: "order-head" }, el("h3", {}, title), lock),
    harvest ? null : el("p", {}, "Terugkopen hoeft alleen als je de positie wilt houden."),
    el("dl", {}, ...[["Koers", `± ${euro(order.price, 4)}`], ["Bedrag", euro(order.amount, 0)],
      [harvest ? "Winst" : "Verlies", euro(Math.abs(order.gain), 0)],
      ["Geschatte kosten", euro(order.costs, 0)]].map(([term, value]) => el("div", {}, el("dt", {}, term), el("dd", {}, value)))),
    order.warning ? el("p", { class: "msg" }, order.warning) : null,
    el("details", {}, el("summary", {}, "Waarom?"), el("ul", {}, ...order.why.map((line) => el("li", {}, line)))));
  show();
  return card;
}

function drawStockTax(tax) {
  const open = [...new Set(tax.rows.filter((row) => !row.withheld).map((row) => row.platform))];
  return [el("h3", { class: "sub" }, "Beurstaks op deze orders"),
    table(["Effect", "Rekening", "Bedrag", "Tarief", "Verkoop", "Terugkoop", "Samen"], tax.rows.map((r) =>
      [r.name, r.account_label, euro(r.amount, 0), `${format(r.rate * 100, 2)}%`, euro(r.sale), euro(r.rebuy), euro(r.total)])),
    el("p", {}, "Deze taks zit al in de geschatte kosten. ", open.length
      ? `Kijk op je borderel of ${open.join(" en ")} ze inhoudt. Zo niet, dan geef je zelf ${euro(tax.to_declare)} aan en betaal je die `
        + `uiterlijk op ${tax.deadline.split("-").reverse().join("/")}, via MyMinfin: Mijn aangifte, Diverse taksen.`
      : "Je platform houdt ze in en stort ze door, dus je hoeft ze niet zelf aan te geven.")];
}

function drawMeter(person) {
  const limit = 10000, clamp = (n) => Math.max(0, Math.min(100, (n / limit) * 100));
  const before = clamp(person.before.net), after = clamp(person.after.net);
  return el("div", { class: "meter" }, el("div", { class: "meter-head" }, el("strong", {}, person.name),
    el("span", {}, `${euro(Math.max(0, person.before.net), 0)} → ${euro(Math.max(0, person.after.net), 0)} van ${euro(limit, 0)}`)),
  el("div", { class: "bar" }, el("i", { class: "before", style: `width:${Math.min(before, after)}%` }),
    el("i", { class: "added", style: `width:${Math.max(0, after - before)}%` })));
}

// Vervang dit door de codes zodra de FOD Financiën de aangifte voor aanslagjaar 2027 publiceert.
function drawComeBack() {
  return el("p", {}, "In welke vakken en codes je deze bedragen invult, is nog niet bekend. Kom daarvoor in het voorjaar van 2027 terug naar ",
    el("a", { href: "https://github.com/woutervanranst/meerwaardebelasting#je-aangifte-in-2027", target: "_blank", rel: "noreferrer" },
      "github.com/woutervanranst/meerwaardebelasting"),
    ". Laad dan nieuwe exports op: zo reken je met de koersen waaraan je echt verkocht hebt.");
}

function drawReturn(people, estimate) {
  const lines = [["Meerwaarden", "gains"], ["Minderwaarden", "losses"], ["Netto", "net"], ["Vrijgesteld", "exempt"],
    ["Belastbaar", "taxable"], ["Belasting (10%)", "tax"]];
  return el("div", { class: "scroll" }, el("table", {},
    el("thead", {}, el("tr", {}, el("th", {}, estimate ? "Raming als je deze orders uitvoert" : "Verkocht in 2026"), ...people.map((p) => el("th", { class: "num" }, p.name)))),
    el("tbody", {}, ...lines.map(([label, key]) => el("tr", {}, el("td", {}, label),
      ...people.map((p) => el("td", { class: "num" }, euro(p.after[key]))))))));
}

function table(headers, rows) {
  return el("div", { class: "scroll" }, el("table", {},
    el("thead", {}, el("tr", {}, ...headers.map((h, i) => el("th", { class: i > 1 ? "num" : "" }, h)))),
    el("tbody", {}, ...rows.map((row) => el("tr", {}, ...row.map((cell, i) => el("td", { class: i > 1 ? "num" : "" }, cell)))))));
}
const drawSales = (sales) => table(["Effect", "Rekening", "Datum", "Aantal", "Koers", "Meerwaarde"], sales.map((s) =>
  [s.name, s.account_label, s.date.split("-").reverse().join("/"), units(s.quantity), euro(s.price, 4), euro(s.gain)]));
const drawPositions = (positions) => table(["Effect", "Rekening", "Waarde", "Latente winst", "Deel van de waarde", "Verkoop in de berekening"],
  positions.map((p) => [p.name, p.account_label, euro(p.value, 0), euro(p.gain, 0), `${format(p.gain_share * 100, 1)}%`, units(p.sell)]));

function download() {
  const link = el("a", { href: URL.createObjectURL(new Blob(["\ufeff" + state.evidence], { type: "text/csv" })),
    download: "bewijsdossier-meerwaarden-2026.csv" });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

// ---------- start ----------
const drop = $("drop");
$("files").addEventListener("change", (event) => { addFiles([...event.target.files]); event.target.value = ""; });
for (const type of ["dragover", "dragenter"]) document.addEventListener(type, (event) => { event.preventDefault(); drop.classList.add("over"); });
document.addEventListener("dragleave", (event) => { if (!event.relatedTarget) drop.classList.remove("over"); });
document.addEventListener("drop", (event) => { event.preventDefault(); drop.classList.remove("over"); addFiles([...event.dataTransfer.files]); });
$("refresh").addEventListener("click", fetchPrices);
$("print").addEventListener("click", () => window.print());
$("previous").addEventListener("click", () => browse(-1));
$("next").addEventListener("click", () => browse(1));
for (const id of ["name-a", "name-b"]) $(id).addEventListener("change", () => { drawAccounts(); drawPrices(); calculate(); });
$("situation").addEventListener("change", () => {
  document.querySelectorAll(".couple-only").forEach((node) => { node.hidden = single(); });
  drawAccounts(); drawPrices(); calculate();
});
for (const id of ["margin", "spread", "effort"]) $(id).addEventListener("input", calculate);
$("likelihood").addEventListener("input", () => { $("likelihood-out").textContent = `${$("likelihood").value}%`; calculate(); });
