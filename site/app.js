"use strict";

// Jours numérotés comme date_part('dow') de PostgreSQL : 0 = dimanche
const WEEKDAYS = ["Dimanche", "Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi"];
// Ordre d'affichage, du lundi au dimanche
const WEEKDAY_ORDER = [1, 2, 3, 4, 5, 6, 0];
const TIME_GROUP_LABELS = {
  "08-11": "8 h – 11 h",
  "11-16": "11 h – 16 h",
  "16-19": "16 h – 19 h",
  "19-22": "19 h – 22 h",
  "22-08": "22 h – 8 h",
};
const SOURCES = {
  "github-actions": "GitHub Actions",
  codespaces: "GitHub Codespaces",
  local: "Poste local",
};
const PAGE_SIZE = 50;

const numberFormat = new Intl.NumberFormat("fr-FR");
const percentFormat = new Intl.NumberFormat("fr-FR", { style: "percent", maximumFractionDigits: 0 });
const dateFormat = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeStyle: "short" });
const monthFormat = new Intl.DateTimeFormat("fr-FR", { month: "long", year: "numeric", timeZone: "UTC" });
const dayFormat = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeZone: "UTC" });
const shortDateFormat = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium", timeStyle: "short" });

const state = {
  rows: [],
  timeGroups: [],
  filters: { weekday: "", timeGroup: "", borough: "", minTrips: 1, query: "", zoneId: null },
  sort: { key: "start", direction: 1 },
  limit: PAGE_SIZE,
};

const $ = (selector) => document.querySelector(selector);

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name === "className") node.className = value;
    else node.setAttribute(name, value);
  }
  for (const child of children) {
    if (child === null || child === undefined) continue;
    node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

function formatDuration(seconds) {
  const total = Math.round(seconds);
  if (total >= 3600) {
    const hours = Math.floor(total / 3600);
    const minutes = Math.round((total % 3600) / 60);
    return `${hours} h ${String(minutes).padStart(2, "0")} min`;
  }
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  if (minutes === 0) return `${rest} s`;
  return `${minutes} min ${String(rest).padStart(2, "0")} s`;
}

function plural(count, singular, pluralForm) {
  return `${numberFormat.format(count)} ${count > 1 ? pluralForm : singular}`;
}

function normalize(text) {
  return text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}

function buildRows(data, zones) {
  const zone = (id) => zones[id] || [`Zone ${id}`, "Inconnu"];
  return data.cells.map(([start, end, weekday, timeGroup, bikeTrips, bikeSeconds, taxiTrips, taxiSeconds]) => {
    const bike = bikeSeconds / bikeTrips;
    const taxi = taxiSeconds / taxiTrips;
    const [startName, startBorough] = zone(start);
    const [endName, endBorough] = zone(end);
    return {
      start,
      end,
      startName,
      startBorough,
      endName,
      endBorough,
      weekday,
      timeGroup,
      bike,
      bikeTrips,
      taxi,
      taxiTrips,
      winner: bike < taxi ? "bike" : taxi < bike ? "taxi" : "tie",
      gap: Math.abs(bike - taxi),
      search: normalize(`${startName} ${endName}`),
    };
  });
}

function filteredRows({ ignoreTimeGroup = false } = {}) {
  const { weekday, timeGroup, borough, minTrips, query, zoneId } = state.filters;
  const needle = normalize(query.trim());
  return state.rows.filter((row) =>
    (weekday === "" || row.weekday === Number(weekday)) &&
    (ignoreTimeGroup || timeGroup === "" || row.timeGroup === Number(timeGroup)) &&
    (borough === "" || row.startBorough === borough) &&
    row.bikeTrips >= minTrips &&
    row.taxiTrips >= minTrips &&
    (zoneId === null || row.start === zoneId || row.end === zoneId) &&
    (needle === "" || row.search.includes(needle))
  );
}

function sortRows(rows) {
  const { key, direction } = state.sort;
  const weekdayRank = (row) => WEEKDAY_ORDER.indexOf(row.weekday);
  const value = {
    start: (row) => row.startName,
    end: (row) => row.endName,
    weekday: weekdayRank,
    timeGroup: (row) => row.timeGroup,
    bike: (row) => row.bike,
    taxi: (row) => row.taxi,
    gap: (row) => row.gap,
  }[key];
  const tieBreak = (a, b) =>
    a.startName.localeCompare(b.startName, "fr") ||
    a.endName.localeCompare(b.endName, "fr") ||
    weekdayRank(a) - weekdayRank(b) ||
    a.timeGroup - b.timeGroup;
  return [...rows].sort((a, b) => {
    const va = value(a);
    const vb = value(b);
    const order = typeof va === "string" ? va.localeCompare(vb, "fr") : va - vb;
    return order * direction || tieBreak(a, b);
  });
}

function renderTiles(rows, runs) {
  const bikeWins = rows.filter((row) => row.winner === "bike").length;
  const bikeTrips = rows.reduce((sum, row) => sum + row.bikeTrips, 0);
  const taxiTrips = rows.reduce((sum, row) => sum + row.taxiTrips, 0);
  const lastRun = runs.length ? runs[runs.length - 1] : null;
  const tiles = [
    {
      label: "Combinaisons comparées",
      value: numberFormat.format(rows.length),
      detail: rows.length === state.rows.length ? "trajet, jour et tranche horaire" : `sur ${numberFormat.format(state.rows.length)} au total`,
    },
    {
      label: "Citi Bike plus rapide",
      value: rows.length ? percentFormat.format(bikeWins / rows.length) : "–",
      detail: rows.length ? `${plural(bikeWins, "combinaison", "combinaisons")} sur ${numberFormat.format(rows.length)}` : "aucune combinaison",
    },
    {
      label: "Trajets pris en compte",
      value: numberFormat.format(bikeTrips + taxiTrips),
      detail: `${numberFormat.format(bikeTrips)} Citi Bike · ${numberFormat.format(taxiTrips)} taxi`,
    },
    {
      label: "Collectes d'Airflow",
      value: numberFormat.format(runs.length),
      detail: lastRun ? `dernière le ${shortDateFormat.format(new Date(lastRun.last_dag_run))}` : "la première est à venir",
    },
  ];
  $("#tiles").replaceChildren(
    ...tiles.map((tile) =>
      el("div", { className: "tile" },
        el("p", { className: "tile-label" }, tile.label),
        el("p", { className: "tile-value" }, tile.value),
        el("p", { className: "tile-detail" }, tile.detail)
      )
    )
  );
}

function showTooltip(html, x, y) {
  const tooltip = $("#tooltip");
  tooltip.innerHTML = html;
  tooltip.hidden = false;
  const { width, height } = tooltip.getBoundingClientRect();
  const left = Math.min(x + 14, window.innerWidth - width - 8);
  const top = y + 14 + height > window.innerHeight ? y - height - 14 : y + 14;
  tooltip.style.left = `${Math.max(8, left)}px`;
  tooltip.style.top = `${Math.max(8, top)}px`;
}

function hideTooltip() {
  $("#tooltip").hidden = true;
}

function renderChart() {
  const rows = filteredRows({ ignoreTimeGroup: true });
  const selected = state.filters.timeGroup;
  const groups = state.timeGroups
    .map((code, index) => ({ code, index }))
    .filter(({ index }) => selected === "" || index === Number(selected));

  const segmentsOf = (groupRows) => [
    { kind: "bike", label: "Citi Bike plus rapide", count: groupRows.filter((r) => r.winner === "bike").length },
    { kind: "tie", label: "Égalité", count: groupRows.filter((r) => r.winner === "tie").length },
    { kind: "taxi", label: "Taxi plus rapide", count: groupRows.filter((r) => r.winner === "taxi").length },
  ];

  $("#chart").replaceChildren(
    ...groups.map(({ code, index }) => {
      const label = TIME_GROUP_LABELS[code] || code;
      const groupRows = rows.filter((row) => row.timeGroup === index);
      const total = groupRows.length;
      let bar;
      if (total === 0) {
        bar = el("div", { className: "bar-empty" }, "Pas encore de données");
      } else {
        bar = el("div", { className: "bar", role: "group", "aria-label": label });
        for (const segment of segmentsOf(groupRows)) {
          if (segment.count === 0) continue;
          const share = segment.count / total;
          const text = `${segment.label} : ${plural(segment.count, "combinaison", "combinaisons")} sur ${numberFormat.format(total)} (${percentFormat.format(share)})`;
          const labeled = share >= 0.12;
          const node = el("div", {
            className: `segment segment-${segment.kind}${labeled ? " segment-labeled" : ""}`,
            style: `flex: ${segment.count} 1 0`,
            tabindex: "0",
            "aria-label": `${label}, ${text}`,
          }, labeled ? percentFormat.format(share) : "");
          const html = `<strong>${label}</strong><br>${text}`;
          node.addEventListener("mousemove", (event) => showTooltip(html, event.clientX, event.clientY));
          node.addEventListener("mouseleave", hideTooltip);
          node.addEventListener("focus", () => {
            const rect = node.getBoundingClientRect();
            showTooltip(html, rect.left, rect.bottom);
          });
          node.addEventListener("blur", hideTooltip);
          bar.append(node);
        }
      }
      return el("div", { className: "bar-row" },
        el("span", { className: "bar-label" }, label),
        bar,
        el("span", { className: "bar-count" }, total ? plural(total, "combinaison", "combinaisons") : "")
      );
    })
  );
}

function cellDuration(seconds, trips, isWinner) {
  return el("td", { className: "num" },
    el("span", { className: isWinner ? "winner" : "" }, formatDuration(seconds)),
    el("span", { className: "sub" }, plural(trips, "trajet", "trajets"))
  );
}

function renderTable(rows) {
  const sorted = sortRows(rows);
  const visible = sorted.slice(0, state.limit);
  $("#table tbody").replaceChildren(
    ...visible.map((row) => {
      const winnerCell =
        row.winner === "tie"
          ? el("span", { className: "chip" }, el("span", { className: "dot dot-tie", "aria-hidden": "true" }), "Égalité")
          : el("span", { className: "chip" },
              el("span", { className: `dot dot-${row.winner}`, "aria-hidden": "true" }),
              `${row.winner === "bike" ? "Citi Bike" : "Taxi"}, de ${formatDuration(row.gap)}`
            );
      return el("tr", {},
        el("td", {}, row.startName, el("span", { className: "sub" }, row.startBorough)),
        el("td", {}, row.endName, el("span", { className: "sub" }, row.endBorough)),
        el("td", {}, WEEKDAYS[row.weekday]),
        el("td", {}, TIME_GROUP_LABELS[state.timeGroups[row.timeGroup]] || ""),
        cellDuration(row.bike, row.bikeTrips, row.winner === "bike"),
        cellDuration(row.taxi, row.taxiTrips, row.winner === "taxi"),
        el("td", {}, winnerCell)
      );
    })
  );
  $("#table-count").textContent = rows.length
    ? `${plural(visible.length, "ligne affichée", "lignes affichées")} sur ${numberFormat.format(rows.length)}`
    : "";
  $("#table-empty").hidden = rows.length > 0;
  $("#more").hidden = visible.length >= rows.length;

  for (const th of document.querySelectorAll("#table th[data-sort]")) {
    if (th.dataset.sort === state.sort.key) {
      th.setAttribute("aria-sort", state.sort.direction === 1 ? "ascending" : "descending");
    } else {
      th.removeAttribute("aria-sort");
    }
  }
}

function renderRuns(runs) {
  $("#runs tbody").replaceChildren(
    ...[...runs].reverse().map((run) =>
      el("tr", {},
        el("td", {}, run.day ? `Journée du ${dayFormat.format(new Date(`${run.day}T00:00:00Z`))}` : "Temps réel"),
        el("td", {}, shortDateFormat.format(new Date(run.last_dag_run))),
        el("td", {}, SOURCES[run.source] || run.source),
        el("td", { className: "num" }, numberFormat.format(run.dag_runs)),
        el("td", { className: "num" }, numberFormat.format(run.rides.citibike || 0)),
        el("td", { className: "num" }, numberFormat.format(run.rides.taxi || 0))
      )
    )
  );
  $("#runs-section").hidden = runs.length === 0;
}

function render(runs) {
  const rows = filteredRows();
  renderTiles(rows, runs);
  renderChart();
  renderTable(rows);
}

function setupControls(runs) {
  const timeGroupSelect = $("#filters [name=timeGroup]");
  state.timeGroups.forEach((code, index) => {
    timeGroupSelect.append(el("option", { value: String(index) }, TIME_GROUP_LABELS[code] || code));
  });

  const boroughSelect = $("#filters [name=borough]");
  const boroughs = [...new Set(state.rows.map((row) => row.startBorough))].sort((a, b) => a.localeCompare(b, "fr"));
  for (const borough of boroughs) boroughSelect.append(el("option", { value: borough }, borough));

  $("#filters").addEventListener("input", (event) => {
    const { name, value } = event.target;
    state.filters[name] = name === "minTrips" ? Number(value) : value;
    if (name === "query") state.filters.zoneId = null; // une recherche remplace la zone choisie sur la carte
    state.limit = PAGE_SIZE;
    render(runs);
  });
  $("#filters").addEventListener("submit", (event) => event.preventDefault());

  for (const th of document.querySelectorAll("#table th[data-sort]")) {
    th.querySelector("button").addEventListener("click", () => {
      const key = th.dataset.sort;
      state.sort = { key, direction: state.sort.key === key ? -state.sort.direction : 1 };
      render(runs);
    });
  }

  $("#more").addEventListener("click", () => {
    state.limit += PAGE_SIZE;
    render(runs);
  });
}

async function main() {
  const status = $("#status");
  let data;
  let zones;
  try {
    const [resultsResponse, zonesResponse] = await Promise.all([fetch("data/results.json"), fetch("data/zones.json")]);
    if (!resultsResponse.ok || !zonesResponse.ok) throw new Error("HTTP");
    [data, zones] = await Promise.all([resultsResponse.json(), zonesResponse.json()]);
  } catch (error) {
    status.textContent = "Impossible de charger les résultats. Rechargez la page dans quelques instants.";
    return;
  }

  $("#generated").textContent = `Page générée le ${dateFormat.format(new Date(data.generated_at))}.`;
  const { runs, initial } = data;
  renderRuns(runs);

  if (runs.length === 0 && !initial) {
    status.textContent =
      "Aucune collecte n'a encore été publiée. La prochaine collecte automatique alimentera cette page.";
    return;
  }

  state.timeGroups = data.time_groups;
  state.rows = buildRows(data, zones);
  const parts = [];
  if (initial) {
    const rides = (initial.rides.citibike || 0) + (initial.rides.taxi || 0);
    parts.push(`Données initiales : ${numberFormat.format(rides)} trajets de ${monthFormat.format(new Date(`${initial.month}-01T00:00:00Z`))}`);
  }
  if (runs.length > 0) {
    const last = dateFormat.format(new Date(runs[runs.length - 1].last_dag_run));
    parts.push(`${plural(runs.length, "collecte", "collectes")} d'Airflow, dont la dernière le ${last}`);
  } else {
    parts.push("les collectes d'Airflow les compléteront");
  }
  const period = parts.join(" ; ");

  if (state.rows.length === 0) {
    status.textContent =
      `${period}. Aucun trajet n'a encore été observé à la fois en taxi et en Citi Bike pour un même ` +
      "trajet, jour et tranche horaire : les prochaines collectes compléteront la comparaison.";
    return;
  }

  status.textContent = `${period}.`;
  $("#results").hidden = false;
  setupControls(runs);
  render(runs);

  // Utilisé par la carte (map.js) pour relier une zone à ses comparaisons
  const involves = (id) => (row) => row.start === id || row.end === id;
  window.nycResults = {
    summary: (id) => {
      const rows = state.rows.filter(involves(id));
      return { count: rows.length, bikeWins: rows.filter((row) => row.winner === "bike").length };
    },
    show: (id) => {
      const form = $("#filters");
      form.reset();
      form.elements.query.value = (zones[id] || [""])[0];
      state.filters = { weekday: "", timeGroup: "", borough: "", minTrips: 1, query: form.elements.query.value, zoneId: id };
      state.limit = PAGE_SIZE;
      render(runs);
      $("#table-title").scrollIntoView({ block: "start" });
    },
  };
}

main();
