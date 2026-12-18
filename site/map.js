"use strict";

// Carte interactive des zones de taxi et des stations Citi Bike, dessinée en SVG sans bibliothèque.
// Les données viennent de data/map.json (scripts/build_map_data.py). La carte s'installe dans
// chaque élément [data-map] : la page de résultats, et carte.html pour l'intégrer ailleurs.
(() => {
  const SVG = "http://www.w3.org/2000/svg";
  const MAX_ZOOM = 14;
  const BOROUGHS = ["Manhattan", "Brooklyn", "Queens", "Bronx", "Staten Island", "EWR"];
  const boroughLabel = (name) => (name === "EWR" ? "Newark (EWR)" : name);
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const clamp = (value, min, max) => Math.min(Math.max(value, min), max);
  const stationText = (count) =>
    count === 0 ? "Aucune station Citi Bike" : `${count} station${count > 1 ? "s" : ""} Citi Bike`;

  function html(tag, className, ...children) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.append(...children);
    return node;
  }

  function svg(tag, attributes) {
    const node = document.createElementNS(SVG, tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    return node;
  }

  function button(label, text, onClick) {
    const node = html("button", "", text);
    node.type = "button";
    if (label) node.setAttribute("aria-label", label);
    node.addEventListener("click", onClick);
    return node;
  }

  function install(root, data) {
    const { width, height, zones, stations } = data;
    const covered = zones.filter((zone) => zone.stations > 0).length;

    /* ===== Dessin ===== */
    const map = svg("svg", {
      class: "map-svg",
      role: "img",
      "aria-label":
        `Carte des ${zones.length} zones de taxi de New York. ${covered} contiennent une station Citi Bike. ` +
        "La liste des zones et le tableau par arrondissement donnent les mêmes informations.",
    });
    map.style.aspectRatio = `${width} / ${height}`;
    const zoneLayer = svg("g", {});
    const paths = zones.map((zone, index) => {
      const path = svg("path", { d: zone.path, class: zone.stations ? "zone zone-covered" : "zone", "data-zone": index });
      zoneLayer.append(path);
      return path;
    });
    const stationLayer = svg("g", { class: "stations" });
    stations.forEach(([x, y, zone], index) => {
      stationLayer.append(svg("circle", { cx: x, cy: y, class: "station", "data-zone": zone, "data-station": index }));
    });
    map.append(zoneLayer, stationLayer);

    /* ===== Vue : décalage et zoom, appliqués par le viewBox ===== */
    let view = { x: 0, y: 0, zoom: 1 };
    let animation = 0;

    function apply(next) {
      const zoom = clamp(next.zoom, 1, MAX_ZOOM);
      view = {
        zoom,
        x: clamp(next.x, 0, width - width / zoom),
        y: clamp(next.y, 0, height - height / zoom),
      };
      map.setAttribute("viewBox", `${view.x} ${view.y} ${width / zoom} ${height / zoom}`);
      // Les points grossissent à l'écran, mais moins vite que la carte
      stationLayer.style.setProperty("--station-radius", `${2.4 / zoom ** 0.6}px`);
      map.classList.toggle("zoomed", zoom > 1);
      zoomOut.disabled = zoom <= 1;
      zoomIn.disabled = zoom >= MAX_ZOOM;
      reset.hidden = zoom <= 1;
    }

    function moveTo(target) {
      cancelAnimationFrame(animation);
      if (reducedMotion.matches) return apply(target);
      const from = { ...view };
      const start = performance.now();
      const step = (now) => {
        const t = clamp((now - start) / 300, 0, 1);
        const ease = 1 - (1 - t) ** 3;
        // Le zoom progresse de façon géométrique, pour une vitesse apparente régulière
        const zoom = from.zoom * (target.zoom / from.zoom) ** ease;
        apply({ zoom, x: from.x + (target.x - from.x) * ease, y: from.y + (target.y - from.y) * ease });
        if (t < 1) animation = requestAnimationFrame(step);
      };
      animation = requestAnimationFrame(step);
    }

    /** Vue obtenue en zoomant autour d'un point de la carte, qui reste fixe à l'écran. */
    function zoomAround(point, factor, base = view) {
      const zoom = clamp(base.zoom * factor, 1, MAX_ZOOM);
      const ratio = base.zoom / zoom;
      return { zoom, x: point.x - (point.x - base.x) * ratio, y: point.y - (point.y - base.y) * ratio };
    }

    const center = () => ({ x: view.x + width / view.zoom / 2, y: view.y + height / view.zoom / 2 });

    function pointAt(clientX, clientY) {
      const box = map.getBoundingClientRect();
      return {
        x: view.x + ((clientX - box.left) / box.width) * (width / view.zoom),
        y: view.y + ((clientY - box.top) / box.height) * (height / view.zoom),
      };
    }

    function fit(indexes, maxZoom) {
      const boxes = indexes.map((index) => paths[index].getBBox());
      const left = Math.min(...boxes.map((b) => b.x));
      const top = Math.min(...boxes.map((b) => b.y));
      const right = Math.max(...boxes.map((b) => b.x + b.width));
      const bottom = Math.max(...boxes.map((b) => b.y + b.height));
      const zoom = clamp(0.85 * Math.min(width / (right - left), height / (bottom - top)), 1, maxZoom);
      moveTo({
        zoom,
        x: clamp((left + right) / 2 - width / zoom / 2, 0, width - width / zoom),
        y: clamp((top + bottom) / 2 - height / zoom / 2, 0, height - height / zoom),
      });
    }

    const zoomIn = button("Zoomer", "+", () => moveTo(zoomAround(center(), 1.8)));
    const zoomOut = button("Dézoomer", "−", () => moveTo(zoomAround(center(), 1 / 1.8)));
    const reset = button("", "Vue d'ensemble", () => moveTo({ x: 0, y: 0, zoom: 1 }));

    /* ===== Sélection d'une zone ===== */
    const panel = html("div", "map-panel");
    panel.setAttribute("aria-live", "polite");
    const search = html("select");
    search.append(new Option("Choisir une zone…", ""));
    for (const borough of BOROUGHS) {
      const group = document.createElement("optgroup");
      group.label = boroughLabel(borough);
      const names = new Map(zones.filter((zone) => zone.borough === borough).map((zone) => [zone.id, zone.name]));
      [...names].sort((a, b) => a[1].localeCompare(b[1], "fr")).forEach(([id, name]) => group.append(new Option(name, id)));
      search.append(group);
    }

    function select(id, { zoom = false } = {}) {
      // Certaines zones sont dessinées en plusieurs morceaux qui partagent le même identifiant
      const indexes = zones.flatMap((zone, index) => (zone.id === id ? [index] : []));
      paths.forEach((path, index) => path.classList.toggle("zone-selected", indexes.includes(index)));
      search.value = indexes.length ? String(id) : "";
      if (indexes.length === 0) {
        panel.replaceChildren(html("p", "note", "Cliquez sur une zone, ou choisissez-la dans la liste, pour voir son détail."));
        return;
      }
      // Dessinée en dernier, la zone choisie garde un contour complet
      indexes.forEach((index) => zoneLayer.append(paths[index]));
      const zone = zones[indexes[0]];
      const count = indexes.reduce((sum, index) => sum + zones[index].stations, 0);
      panel.replaceChildren(
        html("p", "map-zone", zone.name),
        html("p", "note", `${boroughLabel(zone.borough)} · ${stationText(count)}`),
        html("p", "", count ? "Zone couverte par la comparaison." : "Zone hors de la comparaison : seuls des taxis y sont observés.")
      );
      const results = window.nycResults ? window.nycResults.summary(id) : { count: 0 };
      if (results.count > 0) {
        const format = new Intl.NumberFormat("fr-FR");
        const share = Math.round((results.bikeWins / results.count) * 100);
        panel.append(
          html("p", "", `Citi Bike y est plus rapide que le taxi dans ${share} % des ${format.format(results.count)} comparaisons.`),
          button("", "Voir le détail dans le tableau", () => window.nycResults.show(id))
        );
      }
      if (zoom) fit(indexes, 7);
    }
    document.addEventListener("nyc-results", () => { if (search.value) select(Number(search.value)); });
    search.addEventListener("change", () => select(Number(search.value), { zoom: search.value !== "" }));

    /* ===== Info-bulle ===== */
    const tooltip = html("div", "tooltip");
    tooltip.hidden = true;
    document.body.append(tooltip);

    function showTooltip(event) {
      const { zone, station } = event.target.dataset;
      if (zone === undefined) {
        tooltip.hidden = true;
        return;
      }
      const info = zones[zone];
      tooltip.replaceChildren(
        html("strong", "", station === undefined ? info.name : `Station ${stations[station][3]}`),
        document.createElement("br"),
        station === undefined
          ? `${boroughLabel(info.borough)} · ${stationText(info.stations)}`
          : `Zone ${info.name}, ${boroughLabel(info.borough)}`
      );
      tooltip.hidden = false;
      const box = tooltip.getBoundingClientRect();
      const top = event.clientY + 14 + box.height > window.innerHeight ? event.clientY - box.height - 14 : event.clientY + 14;
      tooltip.style.left = `${clamp(event.clientX + 14, 8, Math.max(8, window.innerWidth - box.width - 8))}px`;
      tooltip.style.top = `${Math.max(8, top)}px`;
    }

    /* ===== Souris et tactile : glisser, pincer, molette ===== */
    const pointers = new Map();
    let gesture = null; // état au début du geste en cours
    let moved = false;

    function startGesture() {
      const points = [...pointers.values()];
      gesture = points.length ? { points: points.map((p) => ({ ...p })), view: { ...view } } : null;
    }

    map.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      cancelAnimationFrame(animation);
      if (pointers.size === 0) moved = false;
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      startGesture();
    });

    map.addEventListener("pointermove", (event) => {
      if (!pointers.has(event.pointerId)) {
        if (event.pointerType === "mouse") showTooltip(event);
        return;
      }
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      const now = [...pointers.values()];
      const from = gesture.points;
      const middle = (points) => ({
        x: points.reduce((sum, p) => sum + p.x, 0) / points.length,
        y: points.reduce((sum, p) => sum + p.y, 0) / points.length,
      });
      const a = middle(from);
      const b = middle(now);
      if (!moved && now.length === 1 && Math.hypot(b.x - a.x, b.y - a.y) < 5) return;
      if (!moved) {
        moved = true;
        tooltip.hidden = true;
        map.classList.add("dragging");
      }
      // La capture n'est prise qu'après un vrai déplacement : un simple clic atteint ainsi la zone
      if (event.isTrusted && !map.hasPointerCapture(event.pointerId)) map.setPointerCapture(event.pointerId);

      const spread = (points) => (points.length > 1 ? Math.hypot(points[0].x - points[1].x, points[0].y - points[1].y) : 1);
      const box = map.getBoundingClientRect();
      const unit = width / gesture.view.zoom / box.width;
      const anchor = { x: gesture.view.x + (a.x - box.left) * unit, y: gesture.view.y + (a.y - box.top) * unit };
      const next = zoomAround(anchor, spread(now) / Math.max(spread(from), 1), gesture.view);
      const nextUnit = width / next.zoom / box.width;
      apply({ zoom: next.zoom, x: next.x - (b.x - a.x) * nextUnit, y: next.y - (b.y - a.y) * nextUnit });
    });

    function endPointer(event) {
      if (!pointers.delete(event.pointerId)) return;
      startGesture();
      if (pointers.size === 0) map.classList.remove("dragging");
    }
    // Sur window : le bouton peut être relâché hors de la carte
    window.addEventListener("pointerup", endPointer);
    window.addEventListener("pointercancel", endPointer);
    map.addEventListener("pointerleave", () => { tooltip.hidden = true; });

    map.addEventListener("click", (event) => {
      if (moved) return; // fin d'un glissement, pas un choix de zone
      const { zone } = event.target.dataset;
      select(zone === undefined ? null : zones[zone].id);
    });
    map.addEventListener("dblclick", (event) => moveTo(zoomAround(pointAt(event.clientX, event.clientY), 2)));

    const hint = html("p", "map-hint", "Maintenez Ctrl (ou ⌘) et tournez la molette pour zoomer");
    hint.hidden = true;
    let hintTimer = 0;
    map.addEventListener("wheel", (event) => {
      if (!event.ctrlKey && !event.metaKey) {
        // La molette seule continue de faire défiler la page
        hint.hidden = false;
        clearTimeout(hintTimer);
        hintTimer = setTimeout(() => { hint.hidden = true; }, 1200);
        return;
      }
      event.preventDefault();
      cancelAnimationFrame(animation);
      tooltip.hidden = true;
      const delta = event.deltaMode === 1 ? event.deltaY * 16 : event.deltaY;
      apply(zoomAround(pointAt(event.clientX, event.clientY), Math.exp(-clamp(delta, -120, 120) * 0.004)));
    }, { passive: false });

    /* ===== Panneau latéral ===== */
    const toggle = html("input");
    toggle.type = "checkbox";
    toggle.checked = true;
    toggle.addEventListener("change", () => { stationLayer.style.display = toggle.checked ? "" : "none"; });

    const swatch = (className) => {
      const node = html("span", `swatch ${className}`);
      node.setAttribute("aria-hidden", "true");
      return node;
    };
    const legend = html("ul", "legend",
      html("li", "", swatch("swatch-covered"), "Zone avec au moins une station"),
      html("li", "", swatch("swatch-uncovered"), "Zone sans station"),
      html("li", "", html("label", "", toggle, swatch("swatch-station"), "Stations Citi Bike"))
    );

    const header = (text, className) => {
      const cell = html("th", className, text);
      cell.scope = "col";
      return cell;
    };
    const tbody = html("tbody");
    for (const borough of BOROUGHS) {
      const indexes = zones.flatMap((zone, index) => (zone.borough === borough ? [index] : []));
      const name = html("th", "", button(`Zoomer sur ${boroughLabel(borough)}`, boroughLabel(borough), () => fit(indexes, 6)));
      name.scope = "row";
      tbody.append(html("tr", "", name,
        html("td", "num", `${indexes.filter((i) => zones[i].stations).length} / ${indexes.length}`),
        html("td", "num", String(indexes.reduce((sum, i) => sum + zones[i].stations, 0)))
      ));
    }
    const total = html("th", "", "Total");
    total.scope = "row";
    tbody.append(html("tr", "map-total", total, html("td", "num", `${covered} / ${zones.length}`), html("td", "num", String(stations.length))));

    const frame = html("div", "map-frame", map, html("div", "map-controls", zoomIn, zoomOut, reset), hint);
    const side = html("div", "map-side",
      html("label", "map-search", "Zone", search),
      panel,
      legend,
      html("table", "map-table",
        html("thead", "", html("tr", "", header("Arrondissement"), header("Zones couvertes", "num"), header("Stations", "num"))),
        tbody)
    );
    root.replaceChildren(frame, side);
    root.classList.add("map-ready");
    apply(view);
    select(null);
  }

  const roots = document.querySelectorAll("[data-map]");
  if (roots.length === 0) return;
  fetch("data/map.json")
    .then((response) => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return response.json();
    })
    .then((data) => roots.forEach((root) => install(root, data)))
    .catch(() => {
      // L'image fixe, déjà présente dans la page, reste affichée
      roots.forEach((root) => root.classList.add("map-failed"));
    });
})();
