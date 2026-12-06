import { buildCsv, categoryFor, DIMENSION_FIELDS, filterObservations, groupObservations, selectHeadlineObservation } from "./dashboard-core.mjs";

const NS = "http://www.w3.org/2000/svg";
const LINE_COLORS = ["#155c43", "#315f76", "#8a570f", "#7a4564", "#567248", "#a64736"];
const REQUIRED_URLS = ["source_url", "download_url", "release_url"];
const state = {
  indicators: [],
  sources: {},
  errors: [],
  events: [],
  actualReleases: [],
  retrievedAt: null,
  selectedId: "gdp-growth",
  selectedTrack: null,
  lastFocus: null,
};

const $ = (selector) => document.querySelector(selector);
const byId = (id) => document.getElementById(id);
const create = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};
const svgElement = (tag, attrs = {}) => {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
  return node;
};
const validUrl = (value) => {
  if (typeof value !== "string" || !value.trim()) return false;
  try {
    const parsed = new URL(value);
    return ["http:", "https:"].includes(parsed.protocol) && Boolean(parsed.hostname);
  } catch {
    return false;
  }
};
const formatPeriod = (period) => {
  const text = String(period || "");
  let match = /^(\d{4})-(\d{2})$/.exec(text);
  if (match) {
    const date = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, 1));
    return new Intl.DateTimeFormat("en-GB", { month: "short", year: "numeric", timeZone: "UTC" }).format(date);
  }
  match = /^(\d{4})-Q([1-4])$/.exec(text);
  if (match) return `Q${match[2]} ${match[1]}`;
  return text;
};
const formatDate = (date) => {
  if (!date) return "Not supplied";
  const parsed = new Date(date);
  if (Number.isNaN(parsed.getTime())) return String(date);
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "Africa/Windhoek" }).format(parsed);
};
const formatDateTime = (date) => {
  if (!date) return "Not supplied";
  const parsed = new Date(date);
  if (Number.isNaN(parsed.getTime())) return "Invalid timestamp";
  return new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "Africa/Windhoek" }).format(parsed);
};
const formatNumber = (value, maximumFractionDigits = 2) => new Intl.NumberFormat("en-NA", {
  maximumFractionDigits,
  minimumFractionDigits: 0,
}).format(Number(value));
const formatValue = (value, unit) => {
  if (!Number.isFinite(Number(value))) return "—";
  const number = Number(value);
  if (unit === "%") return `${formatNumber(number, 2)}%`;
  if (unit === "% per annum") return `${formatNumber(number, 2)}% p.a.`;
  return `${formatNumber(number, 2)} ${unit || ""}`.trim();
};
const periodYear = (period) => {
  const match = /^(\d{4})/.exec(String(period || ""));
  return match ? Number(match[1]) : null;
};
const periodIndex = (period) => {
  const text = String(period || "");
  let match = /^(\d{4})-(\d{2})$/.exec(text);
  if (match) return Number(match[1]) * 12 + Number(match[2]);
  match = /^(\d{4})-Q([1-4])$/.exec(text);
  if (match) return Number(match[1]) * 4 + Number(match[2]);
  match = /^(\d{4})$/.exec(text);
  return match ? Number(match[1]) : 0;
};
const isObservationStale = (indicator, observation) => {
  if (indicator.source_state === "stale") return true;
  const year = periodYear(observation.period);
  if (!year) return false;
  const now = new Date();
  if (indicator.frequency === "monthly" && /^\d{4}-\d{2}$/.test(observation.period)) {
    const nowIndex = now.getUTCFullYear() * 12 + now.getUTCMonth() + 1;
    return nowIndex - periodIndex(observation.period) > 2;
  }
  if (indicator.frequency === "quarterly" && /-Q[1-4]$/.test(observation.period)) {
    const nowQuarter = Math.floor(now.getUTCMonth() / 3) + 1;
    const nowIndex = now.getUTCFullYear() * 4 + nowQuarter;
    return nowIndex - periodIndex(observation.period) > 2;
  }
  return now.getUTCFullYear() - year > 2;
};
const sourceStateLabel = (indicator, observation) => {
  if (!observation) return indicator.source_state === "stale" ? "Cached data · stale" : "Unavailable";
  if (indicator.source_state === "unavailable") return "Unavailable";
  if (indicator.source_state === "stale") return "Cached fetch · stale";
  if (isObservationStale(indicator, observation)) return "Older than expected frequency";
  return "Source fetched · period shown";
};
const escapeHtmlText = (value) => String(value == null ? "" : value).replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[char]));

function validateIndicator(indicator) {
  if (!indicator || typeof indicator !== "object" || Array.isArray(indicator)) throw new Error("Indicator entry is not an object");
  for (const key of ["id", "name", "source", "unit"]) {
    if (typeof indicator[key] !== "string" || !indicator[key].trim()) throw new Error(`Indicator is missing ${key}`);
  }
  if (!Array.isArray(indicator.observations)) throw new Error(`${indicator.name}: observations are not an array`);
  if (typeof indicator.retrieved_at !== "string" || !/(?:Z|[+-]\d{2}:\d{2})$/i.test(indicator.retrieved_at) || Number.isNaN(Date.parse(indicator.retrieved_at))) {
    throw new Error(`${indicator.name}: retrieval timestamp must be timezone-aware ISO 8601`);
  }
  for (const key of REQUIRED_URLS) {
    if (indicator[key] != null && !validUrl(indicator[key])) throw new Error(`${indicator.name}: invalid ${key}`);
  }
  const seen = new Set();
  for (const observation of indicator.observations) {
    if (!observation || typeof observation !== "object") throw new Error(`${indicator.name}: invalid observation entry`);
    if (typeof observation.period !== "string" || !/^(\d{4}|\d{4}-(?:0[1-9]|1[0-2])|\d{4}-Q[1-4])$/.test(observation.period)) {
      throw new Error(`${indicator.name}: invalid observation period`);
    }
    if (typeof observation.value !== "number" || !Number.isFinite(observation.value)) throw new Error(`${indicator.name}: observation value is not finite`);
    if (observation.unit !== indicator.unit) throw new Error(`${indicator.name}: observation unit differs from indicator unit`);
    const key = JSON.stringify([observation.period, ...DIMENSION_FIELDS.map((field) => observation[field] ?? null)]);
    if (seen.has(key)) throw new Error(`${indicator.name}: duplicate period and dimensions`);
    seen.add(key);
  }
  return indicator;
}

function setNotice(text, stateName = "loading") {
  const banner = byId("dataStatus");
  banner.className = `notice notice-${stateName}`;
  banner.textContent = text;
}

function getIndicator(id = state.selectedId) {
  return state.indicators.find((indicator) => indicator.id === id) || null;
}

function trackDimensions(observation) {
  return DIMENSION_FIELDS.filter((field) => observation[field] !== undefined && observation[field] !== null && observation[field] !== "");
}

function trackLabel(observation) {
  if (!trackDimensions(observation).length) return "National series";
  if (observation.zone) return observation.zone;
  if (observation.sector) return observation.sector;
  if (observation.component) return observation.component;
  const geography = observation.geography || observation.geography_code || "Namibia";
  const pieces = [geography];
  if (observation.sex) pieces.push(observation.sex.toLowerCase() === "total" ? "All sexes" : observation.sex.toLowerCase());
  if (observation.area) pieces.push(observation.area.toLowerCase() === "total" ? "All areas" : observation.area.toLowerCase());
  if (observation.age_group && observation.age_group !== "ALL") pieces.push(`age ${observation.age_group}`);
  return pieces.join(" · ");
}

function getTracks(indicator) {
  if (!indicator) return [];
  const hasDimensions = indicator.observations.some((observation) => trackDimensions(observation).length > 0);
  if (!hasDimensions) return [{ key: "__single__", label: "National series", observations: indicator.observations }];
  const dimensions = DIMENSION_FIELDS.filter((field) => indicator.observations.some((observation) => observation[field] !== null && observation[field] !== undefined && observation[field] !== ""));
  return groupObservations(indicator.observations, dimensions).map((group) => {
    const sample = group.points[0] || {};
    return {
      key: JSON.stringify(DIMENSION_FIELDS.map((field) => sample[field] ?? null)),
      label: trackLabel(sample),
      observations: group.points,
    };
  });
}

function defaultTrack(indicator, tracks) {
  if (!tracks.length) return null;
  if (indicator.id.startsWith("ncpi-zonal-")) return "__compare_zones__";
  if (indicator.id === "unemployment-rate") {
    const nationalTotal = tracks.find((track) => {
      const sample = track.observations[0] || {};
      return sample.geography_code === "NA" && sample.sex === "TOTAL" && sample.area === "TOTAL" && sample.age_group === "ALL";
    });
    if (nationalTotal) return nationalTotal.key;
  }
  return tracks[0].key;
}

function selectedTracks(indicator) {
  const tracks = getTracks(indicator);
  if (!tracks.length) return [];
  if (state.selectedTrack === "__compare_zones__" && indicator.id.startsWith("ncpi-zonal-")) return tracks.filter((track) => track.observations.some((observation) => observation.zone));
  const chosen = tracks.find((track) => track.key === state.selectedTrack);
  return chosen ? [chosen] : [];
}

function latestObservation(indicator, trackList = null) {
  if (!indicator || !indicator.observations.length) return null;
  let candidates = indicator.observations;
  if (trackList && trackList.length) candidates = trackList.flatMap((track) => track.observations);
  return candidates.slice().sort((a, b) => b.period.localeCompare(a.period))[0] || null;
}

function addLink(container, label, url) {
  if (!validUrl(url)) return;
  const link = create("a", "", label);
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  container.append(link);
}

function renderStatus() {
  const failed = state.errors.length;
  const liveSources = Object.entries(state.sources).filter(([, value]) => value && value.state === "live").length;
  const staleSources = Object.entries(state.sources).filter(([, value]) => value && value.state === "stale").length;
  const unavailableSources = Object.entries(state.sources).filter(([, value]) => value && value.state === "unavailable").length;
  const checked = formatDateTime(state.retrievedAt);
  byId("lastChecked").textContent = checked;
  const topStatus = byId("serverStatus");
  topStatus.dataset.state = unavailableSources || failed ? "error" : staleSources ? "stale" : "live";
  topStatus.replaceChildren(create("i", "status-dot"), document.createTextNode(`${liveSources} live source checks${staleSources ? ` · ${staleSources} cached/stale` : ""}${unavailableSources ? ` · ${unavailableSources} unavailable` : ""}`));

  if (!state.indicators.some((indicator) => indicator.observations.length)) {
    setNotice("No validated observations are available from the local API. No sample figures are substituted.", "error");
  } else if (failed || staleSources || unavailableSources) {
    setNotice(`Partial source coverage · ${liveSources} source checks succeeded${staleSources ? `, ${staleSources} are serving cached observations` : ""}${unavailableSources ? `, ${unavailableSources} are unavailable` : ""}. Each observation retains its original period and retrieval time.`, "error");
  } else {
    setNotice(`${state.indicators.length} official indicator series loaded · ${liveSources} source checks completed · data retrieved ${checked}. Publication period and freshness are shown per series.`, "live");
  }

  const errorBox = byId("dataErrors");
  errorBox.replaceChildren();
  errorBox.hidden = state.errors.length === 0;
  if (state.errors.length) {
    const heading = create("strong", "", "Source details");
    const list = create("ul");
    for (const error of state.errors) {
      const item = create("li", "", `${error.source || "Source"}: ${error.message || "unavailable"}`);
      list.append(item);
    }
    errorBox.append(heading, list);
  }
}

function renderKpis() {
  const specs = [
    { id: "gdp-growth", title: "GDP growth", source: "World Bank" },
    { id: "ncpi-annual-inflation", title: "Annual inflation", source: "NSA" },
    { id: "unemployment-rate", title: "Unemployment", source: "NSA SDGs Portal" },
    { id: "trade-balance", title: "Trade balance", source: "NSA" },
  ];
  const root = byId("headlineCards");
  root.replaceChildren();
  for (const spec of specs) {
    const indicator = getIndicator(spec.id);
    const tracks = indicator ? getTracks(indicator) : [];
    const observation = indicator ? selectHeadlineObservation(indicator) : null;
    const chosen = tracks.find((track) => observation && track.observations.includes(observation)) || null;
    const card = create("article", "metric");
    const top = create("div", "metric-top");
    top.append(create("span", "", spec.title));
    const status = create("span", `badge ${observation ? (isObservationStale(indicator, observation) ? "badge-stale" : "badge-live") : "badge-unavailable"}`, observation ? (isObservationStale(indicator, observation) ? "Stale period" : "Observed") : "Unavailable");
    top.append(status);
    const value = create("strong", "metric-value", observation ? formatValue(observation.value, observation.unit) : "No verified reading");
    const meta = create("div", "metric-meta");
    meta.append(create("span", "", observation ? `${formatPeriod(observation.period)} · ${indicator.source}` : `${indicator ? indicator.source : spec.source} · no observation`));
    card.append(top, value, meta);
    if (chosen && chosen.label !== "National series") {
      meta.append(create("span", "", chosen.label));
    }
    const action = create("button", "metric-action", "View series");
    action.type = "button";
    action.addEventListener("click", () => selectIndicator(spec.id));
    card.append(action);
    root.append(card);
  }
}

function renderIndicatorSelect() {
  const select = byId("chartIndicator");
  const prior = state.selectedId;
  select.replaceChildren();
  const indicators = state.indicators.slice().sort((a, b) => a.name.localeCompare(b.name));
  for (const indicator of indicators) {
    const option = create("option", "", indicator.name);
    option.value = indicator.id;
    select.append(option);
  }
  if (!indicators.some((indicator) => indicator.id === prior) && indicators.some((indicator) => indicator.id === "gdp-growth")) state.selectedId = "gdp-growth";
  select.value = state.selectedId;
}

function renderDimensionSelect(indicator) {
  const field = byId("dimensionField");
  const select = byId("dimensionFilter");
  const tracks = getTracks(indicator);
  const hasDimensions = indicator && indicator.observations.some((observation) => trackDimensions(observation).length > 0);
  field.hidden = !hasDimensions;
  select.replaceChildren();
  if (!hasDimensions) {
    state.selectedTrack = tracks[0] ? tracks[0].key : null;
    return;
  }
  const dimensions = new Set(indicator.observations.flatMap(trackDimensions));
  byId("dimensionLabel").textContent = dimensions.has("zone") ? "CPI zone" : dimensions.has("sector") ? "Industry" : dimensions.has("component") ? "Expenditure component" : "Geography / population group";
  if (indicator.id.startsWith("ncpi-zonal-")) {
    const compare = create("option", "", "Compare all published zones");
    compare.value = "__compare_zones__";
    select.append(compare);
  }
  for (const track of tracks) {
    const option = create("option", "", track.label);
    option.value = track.key;
    select.append(option);
  }
  if (!tracks.some((track) => track.key === state.selectedTrack) && state.selectedTrack !== "__compare_zones__") state.selectedTrack = defaultTrack(indicator, tracks);
  if (state.selectedTrack === "__compare_zones__" && !indicator.id.startsWith("ncpi-zonal-")) state.selectedTrack = defaultTrack(indicator, tracks);
  select.value = state.selectedTrack || "";
}

function renderCatalog() {
  const search = byId("catalogSearch").value.trim().toLowerCase();
  const category = byId("categoryFilter").value;
  const source = byId("sourceFilter").value;
  const matches = state.indicators.filter((indicator) => {
    const searchText = `${indicator.id} ${indicator.name} ${indicator.source} ${indicator.description || ""}`.toLowerCase();
    return (!search || searchText.includes(search)) && (category === "all" || categoryFor(indicator.id) === category) && (source === "all" || indicator.source === source);
  });
  const body = byId("indicatorRows");
  body.replaceChildren();
  if (!matches.length) {
    const row = create("tr");
    const cell = create("td", "empty-cell", "No validated indicator series match these filters.");
    cell.colSpan = 5;
    row.append(cell);
    body.append(row);
  }
  for (const indicator of matches) {
    const observation = latestObservation(indicator);
    const row = create("tr");
    const nameCell = create("td");
    nameCell.append(create("span", "series-name", indicator.name));
    if (indicator.description) nameCell.append(create("span", "series-desc", indicator.description));
    nameCell.append(create("span", "series-id", `${indicator.id} · ${categoryFor(indicator.id)}`));
    const valueCell = create("td", "", observation ? formatValue(observation.value, observation.unit) : "—");
    const periodCell = create("td", "", observation ? formatPeriod(observation.period) : "No observation");
    const sourceCell = create("td");
    const sourceLine = create("div", "series-name", indicator.source);
    const sourceState = observation ? sourceStateLabel(indicator, observation) : indicator.source_state === "stale" ? "Cached data · stale" : indicator.source_state === "unavailable" ? "Unavailable" : "No observation";
    const statusBadge = create("span", `badge ${observation ? (isObservationStale(indicator, observation) || indicator.source_state === "stale" ? "badge-stale" : "badge-live") : "badge-unavailable"}`, sourceState);
    const provenance = create("span", "series-id", `Retrieved ${formatDateTime(indicator.retrieved_at)}`);
    const dimension = observation ? trackLabel(observation) : "";
    sourceCell.append(sourceLine, statusBadge, provenance);
    if (dimension && dimension !== "National series") sourceCell.append(create("span", "series-id", dimension));
    const buttonCell = create("td");
    const button = create("button", "view-series", "View chart");
    button.type = "button";
    button.setAttribute("aria-label", `View ${indicator.name} in the chart`);
    button.addEventListener("click", () => selectIndicator(indicator.id));
    buttonCell.append(button);
    row.append(nameCell, valueCell, periodCell, sourceCell, buttonCell);
    body.append(row);
  }
  byId("catalogCount").textContent = `${matches.length} ${matches.length === 1 ? "series" : "series"} shown`;
}

function selectIndicator(id) {
  const indicator = getIndicator(id);
  if (!indicator) return;
  state.selectedId = id;
  state.selectedTrack = defaultTrack(indicator, getTracks(indicator));
  byId("chartIndicator").value = id;
  renderDimensionSelect(indicator);
  renderChart();
  renderProvenance();
  if (byId("methodologyDialog").open) renderMethodology();
}

function getVisibleObservations(track) {
  return filterObservations(track.observations, {
    fromYear: byId("fromYear").value,
    toYear: byId("toYear").value,
    lastN: byId("range").value === "5" ? 5 : 0,
  });
}

function renderChart() {
  const indicator = getIndicator();
  const svg = byId("chart");
  const title = byId("chartTitle");
  const description = byId("chartDescription");
  const summary = byId("chartSummary");
  const stateBadge = byId("chartSourceState");
  byId("chartSubtitle").textContent = indicator
    ? `${indicator.name} · ${indicator.unit} · ${indicator.frequency || "frequency not supplied"}${indicator.description ? ` — ${indicator.description}` : ""}`
    : "A single, source-traceable series at a time";
  svg.replaceChildren(title, description);
  const width = Math.max(320, Math.round(svg.getBoundingClientRect().width || 900));
  const height = 330;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  if (!indicator || !indicator.observations.length) {
    title.textContent = indicator ? indicator.name : "No indicator selected";
    description.textContent = "No validated observations are available to plot.";
    svg.append(svgElement("text", { x: width / 2, y: height / 2, "text-anchor": "middle", class: "empty-chart" }));
    svg.lastChild.textContent = "No verified observations available";
    summary.textContent = indicator ? `${indicator.name}: no validated observations are currently available.` : "No indicator data is available.";
    stateBadge.className = "badge badge-unavailable";
    stateBadge.textContent = "Unavailable";
    renderProvenance();
    return;
  }
  const tracks = selectedTracks(indicator);
  const visible = tracks.map((track) => ({ track, observations: getVisibleObservations(track, indicator) })).filter((item) => item.observations.length);
  const rangeError = byId("rangeError");
  const from = byId("fromYear").value ? Number(byId("fromYear").value) : null;
  const to = byId("toYear").value ? Number(byId("toYear").value) : null;
  const invalidRange = (from !== null && (!Number.isInteger(from) || from < 1900 || from > 2200)) || (to !== null && (!Number.isInteger(to) || to < 1900 || to > 2200)) || (from !== null && to !== null && from > to);
  rangeError.hidden = !invalidRange;
  rangeError.textContent = invalidRange ? "Enter years from 1900 to 2200, with the start year at or before the end year." : "";
  if (invalidRange) {
    title.textContent = indicator.name;
    description.textContent = "The selected year range is invalid.";
    summary.textContent = "Correct the year range to see this chart.";
    stateBadge.className = "badge badge-error";
    stateBadge.textContent = "Invalid filter";
    renderProvenance();
    return;
  }
  if (!visible.length) {
    title.textContent = indicator.name;
    description.textContent = "No observations match the selected dimensions and period filters.";
    const message = tracks.length ? "Choose another geography or breakdown, or widen the date range." : "No observations are available for this selected series.";
    const empty = svgElement("text", { x: width / 2, y: height / 2, "text-anchor": "middle", class: "empty-chart" });
    empty.textContent = message;
    svg.append(empty);
    summary.textContent = `${indicator.name}: ${message}`;
    stateBadge.className = "badge badge-unavailable";
    stateBadge.textContent = "No matching observations";
    renderProvenance();
    return;
  }

  const margin = { left: 61, right: 21, top: 23, bottom: 44 };
  const plotWidth = Math.max(80, width - margin.left - margin.right);
  const plotHeight = height - margin.top - margin.bottom;
  const values = visible.flatMap((series) => series.observations.map((observation) => observation.value));
  let min = Math.min(...values);
  let max = Math.max(...values);
  if (min === max) {
    const padding = Math.max(Math.abs(max) * 0.08, 1);
    min -= padding;
    max += padding;
  } else {
    const padding = (max - min) * 0.08;
    min -= padding;
    max += padding;
  }
  const y = (value) => margin.top + ((max - value) / (max - min)) * plotHeight;
  const allObservations = visible.flatMap((series) => series.observations);
  const step = (max - min) / 4;
  for (let tick = 0; tick <= 4; tick += 1) {
    const value = min + step * tick;
    const yPos = y(value);
    svg.append(svgElement("line", { x1: margin.left, y1: yPos, x2: width - margin.right, y2: yPos, stroke: "#e0e4dc", "stroke-width": 1 }));
    const label = svgElement("text", { x: margin.left - 8, y: yPos + 4, "text-anchor": "end", fill: "#627069", "font-size": 10 });
    label.textContent = formatNumber(value, 2);
    svg.append(label);
  }
  if (min < 0 && max > 0) svg.append(svgElement("line", { x1: margin.left, y1: y(0), x2: width - margin.right, y2: y(0), stroke: "#9da89d", "stroke-width": 1.25 }));

  visible.forEach((series, seriesIndex) => {
    const observations = series.observations;
    const x = (index) => margin.left + (observations.length <= 1 ? plotWidth / 2 : index * plotWidth / (observations.length - 1));
    const path = observations.map((observation, index) => `${index === 0 ? "M" : "L"} ${x(index).toFixed(2)} ${y(observation.value).toFixed(2)}`).join(" ");
    svg.append(svgElement("path", { d: path, fill: "none", stroke: LINE_COLORS[seriesIndex % LINE_COLORS.length], "stroke-width": visible.length > 1 ? 2.2 : 2.8, "stroke-linejoin": "round", "stroke-linecap": "round" }));
    const labelIndices = new Set([0, Math.round((observations.length - 1) / 3), Math.round(2 * (observations.length - 1) / 3), observations.length - 1]);
    observations.forEach((observation, index) => {
      const circle = svgElement("circle", { cx: x(index), cy: y(observation.value), r: observations.length > 120 ? 2 : 3.6, fill: "#fffefa", stroke: LINE_COLORS[seriesIndex % LINE_COLORS.length], "stroke-width": 1.7 });
      const tip = svgElement("title");
      tip.textContent = `${series.track.label} · ${formatPeriod(observation.period)} · ${formatValue(observation.value, observation.unit)}${observation.source_status ? ` · ${observation.source_status}` : ""}`;
      circle.append(tip);
      svg.append(circle);
      if (labelIndices.has(index)) {
        const xLabel = svgElement("text", { x: x(index), y: height - 12, "text-anchor": index === 0 ? "start" : index === observations.length - 1 ? "end" : "middle", fill: "#627069", "font-size": 9 });
        xLabel.textContent = formatPeriod(observation.period);
        svg.append(xLabel);
      }
    });
    if (visible.length > 1) {
      const legendY = 12 + seriesIndex * 16;
      svg.append(svgElement("line", { x1: margin.left + seriesIndex * 132, y1: legendY, x2: margin.left + 14 + seriesIndex * 132, y2: legendY, stroke: LINE_COLORS[seriesIndex % LINE_COLORS.length], "stroke-width": 3 }));
      const legendText = svgElement("text", { x: margin.left + 19 + seriesIndex * 132, y: legendY + 3, fill: "#1d2822", "font-size": 9 });
      legendText.textContent = series.track.label;
      svg.append(legendText);
    }
  });

  const periodList = allObservations.map((observation) => observation.period).sort();
  const latest = latestObservation(indicator, tracks);
  const stale = latest && isObservationStale(indicator, latest);
  const cached = indicator.source_state === "stale";
  const stateText = cached ? "Stale cached source" : stale ? "Period is stale" : "Source fetched · period shown";
  stateBadge.className = `badge ${cached || stale ? "badge-stale" : "badge-live"}`;
  stateBadge.textContent = stateText;
  title.textContent = `${indicator.name} trendline`;
  description.textContent = `${visible.length > 1 ? "Comparison of " : ""}${visible.map((item) => item.track.label).join(", ")}; ${allObservations.length} observations from ${formatPeriod(periodList[0])} through ${formatPeriod(periodList[periodList.length - 1])}; units ${indicator.unit}.`;
  const selectedNames = visible.map((item) => item.track.label).join(", ");
  summary.textContent = `${indicator.name}${visible.length > 1 ? ` · ${selectedNames}` : visible.length === 1 && selectedNames !== "National series" ? ` · ${selectedNames}` : ""} · ${allObservations.length} observations · ${formatPeriod(periodList[0])}–${formatPeriod(periodList[periodList.length - 1])} · latest ${latest ? formatValue(latest.value, latest.unit) : "—"} (${latest ? formatPeriod(latest.period) : "—"}).`;
  renderProvenance();
}

function renderProvenance() {
  const indicator = getIndicator();
  const tracks = selectedTracks(indicator);
  const latest = latestObservation(indicator, tracks);
  byId("detailLatest").textContent = latest ? `${formatValue(latest.value, latest.unit)} · ${formatPeriod(latest.period)}${trackLabel(latest) !== "National series" ? ` · ${trackLabel(latest)}` : ""}` : "No verified observation";
  byId("detailSource").textContent = indicator ? indicator.source : "—";
  byId("detailRetrieved").textContent = indicator ? formatDateTime(indicator.retrieved_at) : "—";
  const statusParts = [];
  if (latest && latest.source_status) statusParts.push(latest.source_status);
  statusParts.push(latest ? sourceStateLabel(indicator, latest) : indicator && indicator.source_state === "stale" ? "Cached source is stale" : "No observation available");
  if (latest && latest.approved_on) statusParts.push(`Approved ${formatDate(latest.approved_on)}`);
  if (indicator && indicator.source_error) statusParts.push(`Refresh issue: ${indicator.source_error}`);
  byId("detailRevision").textContent = statusParts.join(" · ");
  byId("detailRelease").textContent = indicator && indicator.release_date ? `${formatDate(indicator.release_date)}${indicator.reference_period ? ` · reference period ${indicator.reference_period}` : ""}` : "Not supplied by source";
  byId("detailCaveat").textContent = indicator ? [indicator.description, indicator.comparability_note].filter(Boolean).join(" ") || "No additional definition or comparability note was supplied." : "No synthetic values are substituted when a source is unavailable.";
  const links = byId("detailLinks");
  links.replaceChildren();
  if (indicator) {
    addLink(links, "Source page ↗", indicator.source_url);
    addLink(links, "Download / API ↗", indicator.download_url);
    addLink(links, "Release page ↗", indicator.release_url);
  }
}

function renderMethodology() {
  const indicator = getIndicator();
  if (!indicator) return;
  const tracks = selectedTracks(indicator);
  const latest = latestObservation(indicator, tracks);
  byId("dialogTitle").textContent = indicator.name;
  byId("methodDefinition").textContent = indicator.description || "The publisher did not supply a short definition.";
  const observationDetails = latest
    ? `Latest selected observation: ${formatValue(latest.value, latest.unit)} for ${formatPeriod(latest.period)}${trackLabel(latest) !== "National series" ? ` (${trackLabel(latest)})` : ""}. Source fetched ${formatDateTime(indicator.retrieved_at)}. ${latest.source_status ? `Observation status: ${latest.source_status}.` : "The source did not provide an observation-level status."}${latest.source_note ? ` Source note: ${latest.source_note}.` : ""}${latest.approved_on ? ` Approved on ${formatDate(latest.approved_on)}.` : ""}`
    : `No verified observations currently available. The latest source fetch was ${formatDateTime(indicator.retrieved_at)}.`;
  byId("methodObservation").textContent = observationDetails;
  const links = byId("methodSourceLinks");
  links.replaceChildren();
  addLink(links, "Source page ↗", indicator.source_url);
  addLink(links, "Exact download / API ↗", indicator.download_url);
  addLink(links, "Release page ↗", indicator.release_url);
  byId("methodComparability").textContent = [indicator.methodology, indicator.comparability_note].filter(Boolean).join(" ") || "The publisher did not supply a methodology or comparability note.";
  byId("methodRevisions").textContent = [indicator.revision_note || "No revision history was supplied by the source.", latest && latest.revision ? `Latest observation note: ${latest.revision}` : "", indicator.source_error ? `The latest refresh failed: ${indicator.source_error}` : ""].filter(Boolean).join(" ");
  const dimensions = [...new Set(indicator.observations.flatMap((observation) => DIMENSION_FIELDS.filter((field) => observation[field] !== null && observation[field] !== undefined && observation[field] !== "").map((field) => `${field.replaceAll("_", " ")}: ${observation[field]}`)))];
  byId("methodDimensions").textContent = dimensions.length ? dimensions.join("; ") : "No disaggregation dimensions were supplied; this is a single published series.";
}

function openMethodology() {
  const dialog = byId("methodologyDialog");
  renderMethodology();
  state.lastFocus = document.activeElement;
  if (typeof dialog.showModal === "function") dialog.showModal();
  else dialog.setAttribute("open", "");
  byId("closeDialog").focus();
}

function renderReleaseEvents() {
  const source = state.sources["nsa-release-calendar"] || {};
  const scheduled = byId("scheduledList");
  scheduled.replaceChildren();
  byId("calendarBadge").className = `badge ${source.state === "live" ? "badge-live" : source.state === "stale" ? "badge-stale" : "badge-unavailable"}`;
  byId("calendarBadge").textContent = source.state === "live" ? "Feed checked" : source.state === "stale" ? "Cached feed" : "Unavailable";
  byId("releaseMeta").textContent = `NSA release calendar fetched ${formatDateTime(source.retrieved_at)}. Dates are displayed only when explicitly listed in the official feed.`;
  if (!state.events.length) {
    const empty = create("li", "empty-cell", source.state === "unavailable" ? "The NSA calendar feed is unavailable. No estimated dates are shown." : "No upcoming confirmed release dates are listed in the NSA feed.");
    scheduled.append(empty);
  } else {
    for (const event of state.events) {
      if (event.release_status !== "scheduled") continue;
      const row = create("li");
      const date = create("span", "event-date", formatDate(event.date));
      const description = create("div");
      description.append(create("span", "event-title", event.title || "NSA release"));
      description.append(create("span", "event-meta", event.description || "Scheduled release"));
      const badge = create("span", "badge badge-muted", "Scheduled");
      row.append(date, description, badge);
      scheduled.append(row);
    }
    if (!scheduled.children.length) scheduled.append(create("li", "empty-cell", "No upcoming confirmed release dates are listed in the NSA feed."));
  }

  const published = byId("publishedList");
  published.replaceChildren();
  const actual = state.actualReleases.slice().sort((a, b) => String(b.date).localeCompare(String(a.date))).slice(0, 8);
  if (!actual.length) {
    published.append(create("li", "empty-cell", "No actual publication dates were supplied with the loaded indicator sources."));
    return;
  }
  for (const release of actual) {
    const row = create("li");
    const date = create("span", "event-date", formatDate(release.date));
    const description = create("div");
    description.append(create("span", "event-title", release.title || release.source || "Published source"));
    description.append(create("span", "event-meta", `${release.source || "Official source"}${release.period ? ` · reference period ${release.period}` : ""}`));
    const badge = create("span", "badge badge-live", "Published");
    if (validUrl(release.url)) {
      const link = create("a", "event-date", "Source ↗");
      link.href = release.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      description.append(link);
    }
    row.append(date, description, badge);
    published.append(row);
  }
}

function downloadCsv() {
  const currentOnly = byId("exportScope").value === "current";
  const status = byId("exportStatus");
  let csv;
  let rowCount;
  if (currentOnly) {
    const indicator = getIndicator();
    const tracks = selectedTracks(indicator);
    const dimensions = {};
    if (indicator && tracks.length === 1 && tracks[0].key !== "__single__") {
      const sample = tracks[0].observations[0] || {};
      for (const field of DIMENSION_FIELDS) {
        if (sample[field] !== null && sample[field] !== undefined && sample[field] !== "") dimensions[field] = sample[field];
      }
    }
    rowCount = tracks.reduce((count, track) => count + getVisibleObservations(track).length, 0);
    if (!indicator || !rowCount) {
      status.textContent = "No observations in the selected export scope.";
      return;
    }
    csv = buildCsv([indicator], {
      scope: "current",
      indicatorId: indicator.id,
      fromYear: byId("fromYear").value,
      toYear: byId("toYear").value,
      lastN: byId("range").value === "5" ? 5 : 0,
      dimensions,
    });
  } else {
    rowCount = state.indicators.reduce((count, indicator) => count + indicator.observations.length, 0);
    if (!rowCount) {
      status.textContent = "No observations are available to export.";
      return;
    }
    csv = buildCsv(state.indicators, { scope: "all" });
  }
  const blob = new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = create("a");
  link.href = url;
  link.download = currentOnly ? `${state.selectedId}-current-view.csv` : "namibia-economic-monitor-all-observations.csv";
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1500);
  status.textContent = `Downloaded ${rowCount} observation${rowCount === 1 ? "" : "s"} with source, status and dimension metadata.`;
}

async function loadDashboard() {
  const retry = byId("retry");
  retry.disabled = true;
  setNotice("Loading validated indicator observations from official publishers…", "loading");
  try {
    const response = await fetch("/api/dashboard", { headers: { Accept: "application/json" }, cache: "no-store" });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `Dashboard API returned HTTP ${response.status}`);
    if (!payload || !Array.isArray(payload.indicators) || !payload.sources || typeof payload.sources !== "object") throw new Error("Dashboard API returned an unexpected response schema");
    const validIndicators = [];
    const errors = Array.isArray(payload.errors) ? payload.errors.slice() : [];
    for (const candidate of payload.indicators) {
      try {
        validIndicators.push(validateIndicator(candidate));
      } catch (error) {
        errors.push({ source: candidate && candidate.source ? candidate.source : "Indicator validation", message: error.message });
      }
    }
    state.indicators = validIndicators;
    state.sources = payload.sources;
    state.errors = errors;
    state.events = Array.isArray(payload.events) ? payload.events.filter((event) => event && typeof event.date === "string") : [];
    state.actualReleases = Array.isArray(payload.actual_releases) ? payload.actual_releases : [];
    state.retrievedAt = payload.retrieved_at || null;
    renderIndicatorSelect();
    const current = getIndicator();
    state.selectedTrack = defaultTrack(current, getTracks(current));
    renderDimensionSelect(current);
    renderStatus();
    renderKpis();
    renderCatalog();
    renderChart();
    renderReleaseEvents();
  } catch (error) {
    state.indicators = [];
    state.sources = {};
    state.events = [];
    state.actualReleases = [];
    state.errors = [{ source: "Local data service", message: error instanceof Error ? error.message : "Request failed" }];
    state.retrievedAt = null;
    renderIndicatorSelect();
    renderStatus();
    renderKpis();
    renderCatalog();
    renderChart();
    renderReleaseEvents();
  } finally {
    retry.disabled = false;
  }
}

byId("chartIndicator").addEventListener("change", (event) => selectIndicator(event.target.value));
byId("dimensionFilter").addEventListener("change", (event) => {
  state.selectedTrack = event.target.value;
  renderChart();
});
byId("range").addEventListener("change", renderChart);
byId("fromYear").addEventListener("input", renderChart);
byId("toYear").addEventListener("input", renderChart);
byId("catalogSearch").addEventListener("input", renderCatalog);
byId("categoryFilter").addEventListener("change", renderCatalog);
byId("sourceFilter").addEventListener("change", renderCatalog);
byId("csv").addEventListener("click", downloadCsv);
byId("retry").addEventListener("click", loadDashboard);
byId("openMethodology").addEventListener("click", openMethodology);
byId("closeDialog").addEventListener("click", () => byId("methodologyDialog").close());
byId("methodologyDialog").addEventListener("close", () => {
  if (state.lastFocus && typeof state.lastFocus.focus === "function") state.lastFocus.focus();
});
byId("methodologyDialog").addEventListener("click", (event) => {
  if (event.target === byId("methodologyDialog")) byId("methodologyDialog").close();
});
if (typeof ResizeObserver !== "undefined") new ResizeObserver(() => renderChart()).observe(byId("chart"));

renderKpis();
renderChart();
loadDashboard();
