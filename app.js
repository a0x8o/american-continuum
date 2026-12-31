/* American Continuum — static site map + stats.
   Data: site/data/summary.json plus either {tracts,counties}.geojson (pilots)
   or {tracts,counties}.pmtiles (CONUS), exported by src/export_site.py */

const PROFILE_COLORS = { P1: "#4c72b0", P2: "#dd8452", P3: "#55a868", P4: "#c44e52" };
const PILOT_LABELS = {
  san_antonio: "San Antonio / South-Central TX",
  northern_virginia: "Northern Virginia / Washington metro",
  buffalo: "Buffalo / Lake Erie–WNY",
  maryland_pennsylvania: "Maryland–Pennsylvania",
};
const MAGMA = ["#000004","#3b0f4f","#832681","#c43c75","#f8765c","#fcfdbf"];
const INELIG = "#d3d3d3";
const REPO_URL = "https://github.com/a0x8o/american-continuum";
const CONUS_BOUNDS = [[-124.8, 24.4], [-66.9, 49.4]];
const TRACT_MINZOOM = 9;

/* One-line geographic descriptors for the reference regions — shown in the
   hover card so names like 'Upland South' carry their extent. */
const REGION_DESCS = {
  "Cascadia": "Pacific Northwest coastal strip — Seattle, Portland",
  "Columbia Plateau": "Interior Northwest dry-farming plateau",
  "Rocky Mountains": "High-country spine of the interior West",
  "Northern Great Plains": "Northern ranch-and-wheat country",
  "Northwoods": "Lake Superior/Minnesota northwoods",
  "Upper Midwest": "Dairy belt — MN, WI, northern Iowa",
  "Great Lakes": "Manufacturing belt around the lakes",
  "New England": "The six-state Northeast",
  "Upstate NY": "New York State outside the metro area",
  "NYC Metro": "Five boroughs plus the NY commuter ring, incl. NJ Highlands",
  "Mid-Atlantic": "Philadelphia–Baltimore–Washington corridor (adjusted from source)",
  "Chesapeake": "Counties fronting Chesapeake Bay, incl. the Northern Neck",
  "Upper Appalachia": "PA–WV highlands, Shenandoah Valley, MD panhandle",
  "Ohio River Valley": "Ohio River counties of OH, IN, KY",
  "Lower Midwest": "Prairie-heartland IL, IN, IA",
  "Great Basin": "Nevada–Utah high desert",
  "Norcal": "Northern California outside the Bay",
  "Bay Area": "San Francisco Bay metro ring",
  "Central Valley": "California's farm-belt interior",
  "Socal": "Southern California coast — LA to San Diego",
  "Southwest": "AZ/NM high desert plus Las Vegas",
  "Southern Great Plains": "High plains of TX, OK, KS",
  "Texas Heartland": "Central and eastern Texas",
  "Rio Grande": "Texas–Mexico border counties",
  "The Ozarks": "Missouri–Arkansas highlands",
  "Upland South": "Interior hill South — TN, northern AL/GA",
  "Lower Appalachia": "Southern mountains — SW VA, WV, TN–KY–NC highlands",
  "Mid-Atlantic South": "Virginia–Carolina Piedmont and Atlantic plain",
  "Deep South": "Black Belt and Gulf-side plantation belt",
  "Gulf Coast": "Gulf shoreline counties, TX to FL",
  "Cajun/Acadiana": "Francophone south Louisiana",
  "Lowcountry": "SC/GA coastal sea islands",
  "Central Florida": "Orlando and interior Florida",
  "South Florida": "Miami metro tip",
};

const basemap = "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json";

let map, summary, currentMode = "entropy", conus = false;
const profileName = pid => (summary && summary.profiles && summary.profiles[pid]?.name) || `Profile ${pid}`;

const magmaPaint = () => [
  "case", ["!", ["to-boolean", ["get", "elig"]]], INELIG,
  ["interpolate", ["linear"], ["coalesce", ["get", "ent"], 0],
    0, MAGMA[0], 0.2, MAGMA[1], 0.4, MAGMA[2], 0.6, MAGMA[3], 0.8, MAGMA[4], 1, MAGMA[5]],
];
const profileSurface = (p, color) => [
  "case", ["!", ["to-boolean", ["get", "elig"]]], INELIG,
  ["interpolate", ["linear"], ["coalesce", ["get", p], 0], 0, "#f4f4f4", 1, color],
];
const MODES = {
  entropy: {
    label: "Entropy", paint: magmaPaint,
    legend: { type: "gradient", colors: MAGMA, min: "0 concentrated", max: "1 evenly mixed" },
  },
  dominant: {
    label: "Dominant profile",
    paint: () => ["case", ["!", ["to-boolean", ["get", "elig"]]], INELIG,
      ["match", ["get", "dom"], "P1", PROFILE_COLORS.P1, "P2", PROFILE_COLORS.P2,
        "P3", PROFILE_COLORS.P3, "P4", PROFILE_COLORS.P4, INELIG]],
    legend: { type: "chips", items: () => Object.entries(PROFILE_COLORS).map(([k, c]) => [`${k} · ${profileName(k)}`, c]) },
  },
  mixed: {
    label: "Mixed-profile flag",
    paint: () => ["case", ["!", ["to-boolean", ["get", "elig"]]], INELIG,
      ["case", ["to-boolean", ["get", "mix"]], "#f0a35e", "#eceff3"]],
    legend: { type: "chips", items: [["max membership < 0.75", "#f0a35e"], ["≥ 0.75", "#eceff3"], ["ineligible", INELIG]] },
  },
  p1: { label: () => `${profileName("P1")} surface`, paint: () => profileSurface("p1", PROFILE_COLORS.P1),
        legend: { type: "gradient", colors: ["#f4f4f4", PROFILE_COLORS.P1], min: "0", max: "1" } },
  p2: { label: () => `${profileName("P2")} surface`, paint: () => profileSurface("p2", PROFILE_COLORS.P2),
        legend: { type: "gradient", colors: ["#f4f4f4", PROFILE_COLORS.P2], min: "0", max: "1" } },
  p3: { label: () => `${profileName("P3")} surface`, paint: () => profileSurface("p3", PROFILE_COLORS.P3),
        legend: { type: "gradient", colors: ["#f4f4f4", PROFILE_COLORS.P3], min: "0", max: "1" } },
  p4: { label: () => `${profileName("P4")} surface`, paint: () => profileSurface("p4", PROFILE_COLORS.P4),
        legend: { type: "gradient", colors: ["#f4f4f4", PROFILE_COLORS.P4], min: "0", max: "1" } },
};

async function boot() {
  summary = await (await fetch("data/summary.json", { cache: "no-store" })).json();
  conus = !!summary.conus;
  renderStats();
  buildButtons();

  if (conus) {
    const protocol = new pmtiles.Protocol({ metadata: true });
    maplibregl.addProtocol("pmtiles", protocol.tile);
  }

  map = new maplibregl.Map({
    container: "map", style: basemap,
    center: conus ? [-98, 39] : [-80, 39], zoom: conus ? 3.6 : 4,
    attributionControl: { compact: true },
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
  map.addControl(new maplibregl.ScaleControl({ unit: "imperial" }), "bottom-left");

  map.on("load", async () => {
    const firstSymbol = map.getStyle().layers.find(l => l.type === "symbol")?.id;
    if (conus) addConusLayers(firstSymbol); else addPilotLayers(firstSymbol);
    wireHover();
    fitPilot("all");
    const tb = document.getElementById("regions-toggle");
    try {
      const [regions, labels] = await Promise.all([
        fetch("data/regions.geojson").then(r => r.json()),
        fetch("data/regions-labels.geojson").then(r => r.json()),
      ]);
      addRegionLayers(regions, labels, firstSymbol);
    } catch (e) {
      tb.disabled = true;
      tb.title = "Reference region data unavailable";
    }
  });
}

function addRegionLayers(geojson, labels, firstSymbol) {
  map.addSource("regions", { type: "geojson", data: geojson });
  map.addSource("regions-labels", { type: "geojson", data: labels });
  map.addLayer({ id: "regions-fill", type: "fill", source: "regions",
    paint: { "fill-color": ["get", "fill"], "fill-opacity": 0.10 } }, firstSymbol);
  map.addLayer({ id: "regions-casing", type: "line", source: "regions",
    paint: { "line-color": "#ffffff", "line-width": 4.8,
      "line-opacity": 0.9 } }, firstSymbol);
  map.addLayer({ id: "regions-line", type: "line", source: "regions",
    paint: { "line-color": ["get", "border"], "line-width": 2.8,
      "line-opacity": 1.0 } }, firstSymbol);
  // Whole-region highlight on hover — makes multi-part regions/enclaves legible
  map.addLayer({ id: "regions-hl", type: "line", source: "regions",
    paint: { "line-color": "#111318", "line-width": 5.5,
      "line-opacity": 0.9 },
    filter: ["==", ["get", "name"], ""] }, firstSymbol);
  map.addLayer({ id: "regions-label", type: "symbol", source: "regions-labels",
    layout: { "text-field": ["get", "name"], "text-size": 10,
      "text-font": ["Open Sans Bold"], "text-transform": "uppercase",
      "text-letter-spacing": 0.08, "text-max-width": 7 },
    paint: { "text-color": "#37414f", "text-halo-color": "#ffffff",
      "text-halo-width": 1.4 } }, firstSymbol);
  const tb = document.getElementById("regions-toggle");
  const setVis = on => {
    tb.setAttribute("aria-pressed", String(on));
    ["regions-fill", "regions-casing", "regions-line", "regions-hl", "regions-label"].forEach(
      l => map.setLayoutProperty(l, "visibility", on ? "visible" : "none"));
  };
  setVis(true);
  tb.onclick = () => setVis(tb.getAttribute("aria-pressed") !== "true");

  // Hovering any part of a region outlines its full extent.
  map.on("mousemove", "regions-fill", e => {
    const name = e.features?.[0]?.properties?.name;
    if (name) map.setFilter("regions-hl", ["==", ["get", "name"], name]);
  });
  map.on("mouseleave", "regions-fill",
    () => map.setFilter("regions-hl", ["==", ["get", "name"], ""]));
}

function addPilotLayers(firstSymbol) {
  map.addSource("tracts", { type: "geojson", data: "data/tracts.geojson" });
  map.addSource("counties", { type: "geojson", data: "data/counties.geojson" });
  map.addLayer({ id: "counties-line", type: "line", source: "counties",
    paint: { "line-color": "#9aa5b1", "line-width": 0.8, "line-opacity": 0.75 } }, firstSymbol);
  addTractLayers(firstSymbol);
}

function addConusLayers(firstSymbol) {
  map.addSource("tracts", { type: "vector", url: "pmtiles://data/tracts.pmtiles" });
  map.addSource("counties", { type: "vector", url: "pmtiles://data/counties.pmtiles" });
  map.addSource("pilots", { type: "geojson", data: "data/pilots.geojson" });

  map.addLayer({ id: "counties-fill", type: "fill",
    source: "counties", "source-layer": "counties",
    paint: { "fill-color": MODES[currentMode].paint(), "fill-opacity": 0.85 } }, firstSymbol);
  map.addLayer({ id: "county-hover", type: "line",
    source: "counties", "source-layer": "counties",
    paint: { "line-color": "#111111", "line-width": 1.6 },
    filter: ["==", ["get", "county_fips"], ""] }, firstSymbol);
  map.addLayer({ id: "counties-line", type: "line",
    source: "counties", "source-layer": "counties",
    paint: { "line-color": "#9aa5b1", "line-width": 0.5, "line-opacity": 0.6 } }, firstSymbol);
  map.addLayer({ id: "pilots-casing", type: "line", source: "pilots",
    paint: { "line-color": "#ffffff", "line-width": 5.2,
      "line-opacity": 0.95 } }, firstSymbol);
  map.addLayer({ id: "pilots-line", type: "line", source: "pilots",
    paint: { "line-color": "#00708a", "line-width": 2.4,
      "line-dasharray": ["literal", [2.4, 1.8]], "line-opacity": 1.0 } }, firstSymbol);

  addTractLayers(firstSymbol);
}

function addTractLayers(firstSymbol) {
  const src = conus ? { source: "tracts", "source-layer": "tracts" } : { source: "tracts" };
  map.addLayer({ id: "tracts-fill", type: "fill", ...src, minzoom: conus ? TRACT_MINZOOM - 0.5 : 0,
    paint: { "fill-color": MODES[currentMode].paint(), "fill-opacity": 0.9 } }, firstSymbol);
  map.addLayer({ id: "tracts-edge", type: "line", ...src, minzoom: conus ? TRACT_MINZOOM - 0.5 : 0,
    paint: { "line-color": "#ffffff", "line-opacity": 0.12, "line-width": 0.4 } }, firstSymbol);
  map.addLayer({ id: "tract-hover", type: "line", ...src,
    paint: { "line-color": "#111111", "line-width": 1.6 },
    filter: ["==", ["get", "geoid"], ""] }, firstSymbol);
}

function wireHover() {
  const leave = layer => () => {
    map.getCanvas().style.cursor = "";
    if (layer === "tracts-fill") map.setFilter("tract-hover", ["==", ["get", "geoid"], ""]);
    else map.setFilter("county-hover", ["==", ["get", "county_fips"], ""]);
    cardHint();
  };
  map.on("mousemove", "tracts-fill", onFeature);
  map.on("click", "tracts-fill", onFeature);
  map.on("mouseleave", "tracts-fill", leave("tracts-fill"));
  if (conus) {
    map.on("mousemove", "counties-fill", onFeature);
    map.on("click", "counties-fill", onFeature);
    map.on("mouseleave", "counties-fill", leave("counties-fill"));
  }
}

function onFeature(e) {
  const f = e.features && e.features[0];
  if (!f) return;
  map.getCanvas().style.cursor = "pointer";
  let region = null;
  if (map.getLayer("regions-fill")
      && map.getLayoutProperty("regions-fill", "visibility") === "visible") {
    const rf = map.queryRenderedFeatures(e.point, { layers: ["regions-fill"] });
    if (rf.length) region = rf[0].properties.name;
  }
  if (f.layer.id === "counties-fill") {
    map.setFilter("county-hover", ["==", ["get", "county_fips"], f.properties.county_fips]);
    renderCountyCard(f.properties, region);
  } else {
    map.setFilter("tract-hover", ["==", ["get", "geoid"], f.properties.geoid]);
    renderTractCard(f.properties, region);
  }
}

function cardHint() {
  document.getElementById("tract-card").innerHTML =
    `<span class="tract-card-hint">${conus ? "Hover or tap a county / tract" : "Hover or tap a tract"}</span>`;
}

function bar(v, color) {
  const pct = Math.round((v || 0) * 100);
  return `<div class="mbar"><i style="width:${pct}%;background:${color}"></i><b>${pct}%</b></div>`;
}

function memberBars(p) {
  return ["p1","p2","p3","p4"].map((k,i) =>
    `<div class="mrow"><span>P${i+1}</span>${bar(p[k], PROFILE_COLORS["P"+(i+1)])}</div>`).join("");
}

const regionLine = r => r
  ? `<div class="tc-muted">Reference region: <b>${r}</b>${REGION_DESCS[r] ? ` — ${REGION_DESCS[r]}` : ""} (approx. trace)</div>` : "";

function renderTractCard(p, region) {
  const el = document.getElementById("tract-card");
  if (!p.elig) {
    el.innerHTML = `<div class="tc-county">${p.county}, ${p.st}</div>
      <div class="tc-muted">GEOID ${p.geoid} · not model-eligible (population or data below threshold)</div>`;
    return;
  }
  const pilot = p.pilot ? `<span class="tc-pilot">${PILOT_LABELS[p.pilot]||p.pilot}</span>` : "";
  el.innerHTML = `
    <div class="tc-county">${p.county}, ${p.st} ${pilot}</div>
    <div class="tc-muted">GEOID ${p.geoid} · pop ${p.pop.toLocaleString()} · ${Math.round(p.dens).toLocaleString()}/km²</div>
    <div class="tc-dom">Dominant <b>${profileName(p.dom)}</b> (${p.dom}) · max membership ${(p.maxm*100).toFixed(0)}% · entropy ${p.ent.toFixed(2)}</div>
    ${memberBars(p)}${regionLine(region)}`;
}

function renderCountyCard(p, region) {
  const el = document.getElementById("tract-card");
  if (!p.elig) {
    el.innerHTML = `<div class="tc-county">${p.county}, ${p.st}</div>
      <div class="tc-muted">County rollup · no model-eligible tracts</div>`;
    return;
  }
  el.innerHTML = `
    <div class="tc-county">${p.county}, ${p.st} <span class="tc-pilot">county rollup</span></div>
    <div class="tc-muted">${p.tracts_n} tracts · pop ${p.pop.toLocaleString()}</div>
    <div class="tc-dom">Dominant <b>${profileName(p.dom)}</b> (${p.dom}) · max membership ${(p.maxm*100).toFixed(0)}% · entropy ${p.ent.toFixed(2)}</div>
    ${memberBars(p)}${regionLine(region)}`;
}

function setMode(m) {
  currentMode = m;
  map.setPaintProperty("tracts-fill", "fill-color", MODES[m].paint());
  if (conus) map.setPaintProperty("counties-fill", "fill-color", MODES[m].paint());
  document.querySelectorAll("#mode-buttons button").forEach(b =>
    b.classList.toggle("active", b.dataset.mode === m));
  renderLegend(MODES[m].legend);
}

function renderLegend(leg) {
  const el = document.getElementById("legend");
  if (leg.type === "gradient") {
    el.innerHTML = `<span>${leg.min}</span>
      <div class="grad" style="background:linear-gradient(90deg,${leg.colors.join(",")})"></div>
      <span>${leg.max}</span><span class="leg-gray"><i></i>not model-eligible</span>`;
  } else {
    const items = typeof leg.items === "function" ? leg.items() : leg.items;
    el.innerHTML = items.map(([t, c]) =>
      `<span class="chip"><i style="background:${c}"></i>${t}</span>`).join("");
  }
}

function buildButtons() {
  const mb = document.getElementById("mode-buttons");
  Object.entries(MODES).forEach(([k, v]) => {
    const b = document.createElement("button");
    b.textContent = typeof v.label === "function" ? v.label() : v.label;
    b.dataset.mode = k;
    if (k === currentMode) b.classList.add("active");
    b.onclick = () => setMode(k);
    mb.appendChild(b);
  });
  const pb = document.getElementById("pilot-buttons");
  const allLabel = conus ? "Contiguous US" : "All pilots";
  [["all", allLabel], ...Object.entries(PILOT_LABELS)].forEach(([k, label]) => {
    const b = document.createElement("button");
    b.textContent = label;
    b.onclick = () => fitPilot(k);
    pb.appendChild(b);
  });
  document.getElementById("repo-link").href = REPO_URL;
}

function fitPilot(k) {
  let bounds;
  if (k === "all") {
    if (conus) { bounds = CONUS_BOUNDS; }
    else {
      bounds = new maplibregl.LngLatBounds();
      Object.values(summary.pilots).forEach(p => bounds.extend(p.bounds));
    }
  } else {
    bounds = summary.pilots[k].bounds;
  }
  map.fitBounds(bounds, { padding: 48, duration: 900 });
}

function renderStats() {
  const s = summary;
  if (conus) {
    const c = s.conus;
    document.getElementById("hero-stats").innerHTML = [
      `${c.tracts.toLocaleString()} tracts`, `${c.counties.toLocaleString()} county-equivalents`,
      `${(c.population_estimate_sum/1e6).toFixed(0)}M population estimate`,
      `${c.eligible.toLocaleString()} eligible`, `${c.mixed_profile_tracts.toLocaleString()} mixed`,
      `mean entropy ${c.mean_entropy.toFixed(3)}`,
      `K = ${s.model.n_components} profiles`, `α = ${s.model.alpha}`,
    ].map(x => `<span class="stat">${x}</span>`).join("");
    document.getElementById("pilots").querySelector(".table-wrap").style.display = "none";
    document.getElementById("pilots").querySelector(".section-note").textContent =
      "Dashed outlines on the map mark the four pilot study windows within the continental run.";
  } else if (s.pilot_summary) {
    const tot = s.pilot_summary.reduce((a, r) => ({
      tracts: a.tracts + r.tracts, pop: a.pop + r.population_estimate_sum }), { tracts: 0, pop: 0 });
    document.getElementById("hero-stats").innerHTML = [
      `${tot.tracts.toLocaleString()} tracts`, `${s.pilot_summary.length} pilots`,
      `${s.pilot_summary.reduce((a,r)=>a+r.counties,0)} counties`,
      `${(tot.pop/1e6).toFixed(1)}M population estimate`,
      `K = ${s.model.n_components} profiles`, `α = ${s.model.alpha}`,
    ].map(x => `<span class="stat">${x}</span>`).join("");
    document.querySelector("#pilot-table tbody").innerHTML = s.pilot_summary.map(r =>
      `<tr><td>${PILOT_LABELS[r.pilot] || r.pilot}</td><td>${r.counties}</td>
       <td>${r.tracts.toLocaleString()}</td><td>${r.model_eligible.toLocaleString()}</td>
       <td>${(r.population_estimate_sum/1e6).toFixed(2)}M</td>
       <td>${r.mixed_profile_tracts}</td><td>${r.mean_entropy.toFixed(3)}</td></tr>`).join("");
  }

  renderProfileCards();

  document.querySelector("#centers-table tbody").innerHTML = s.profile_centers.map(r =>
    `<tr><td><span class="chip"><i style="background:${PROFILE_COLORS[r.profile_id]}"></i>${r.profile_id} · ${profileName(r.profile_id)}</span></td>
     <td>${Math.round(r.density_km2_approx).toLocaleString()}</td>
     <td>${(r.born_in_state_share*100).toFixed(0)}%</td>
     <td>${(r.same_house_share*100).toFixed(0)}%</td>
     <td>${(r.interstate_move_share*100).toFixed(1)}%</td></tr>`).join("");

  document.getElementById("warnings").textContent = s.model.warnings.join(" ");
}

function renderProfileCards() {
  const el = document.getElementById("profile-cards");
  if (!summary.profiles) { el.closest("section").style.display = "none"; return; }
  el.innerHTML = Object.entries(summary.profiles).map(([pid, p]) => {
    const sig = p.signature.map(s => `<span class="sig">${s}</span>`).join("");
    const ex = p.exemplars && p.exemplars.length
      ? `<div class="ex">Most characteristic: ${p.exemplars.map(e => `${e[0]}, ${e[1]}`).join(" · ")}</div>` : "";
    return `<div class="card profile-card">
      <h3><i class="dot" style="background:${PROFILE_COLORS[pid]}"></i>${p.name} <span class="pid">${pid}</span></h3>
      <p>${p.blurb}</p>
      <div class="pmeta">${Math.round(p.pop_share * 100)}% of eligible population</div>
      ${sig}${ex}</div>`;
  }).join("");
}

boot().catch(e => { console.error(e); document.getElementById("tract-card").textContent = "Failed to load site data."; });
