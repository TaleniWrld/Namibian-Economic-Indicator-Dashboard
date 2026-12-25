# Namibia Economic Monitor

[![tests](https://github.com/TaleniWrld/Namibian-Economic-Indicator-Dashboard/actions/workflows/tests.yml/badge.svg)](https://github.com/TaleniWrld/Namibian-Economic-Indicator-Dashboard/actions/workflows/tests.yml)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

A responsive, source-led dashboard for Namibia's macroeconomic indicators. It loads **only official publications** — no synthetic or interpolated values — and attaches period, unit, source, retrieval status, publisher release date, revision status, and dimensions to every observation.

![Namibia Economic Monitor dashboard showing loaded indicators, one unavailable source, and per-series provenance](docs/screenshot.png)

*The dashboard with a live source outage: the World Bank series is marked unavailable rather than filled, while every other series keeps its period, retrieval time, and publisher release date.*

## Official sources integrated

| Series | Publisher | Product / endpoint | Frequency | Dimensions | Description |
|--------|-----------|-------------------|-----------|------------|-------------|
| GDP growth (annual %) | World Bank | `NY.GDP.MKTP.KD.ZG` | Annual | — | GDP growth at market prices, based on constant local currency. |
| Annual CPI (yoy %) | NSA | NCPI Excel Tables (Table 1) | Monthly | — | Percentage change in the NCPI from the same month a year earlier. |
| Monthly CPI (mom %) | NSA | NCPI Excel Tables (Table 1) | Monthly | — | Percentage change in the NCPI from the preceding month. |
| Zonal CPI annual / monthly | NSA | Zonal CPI Annex 1 | Monthly | Zone (3) | NSA-published consumer-price inflation by published CPI zone. |
| Merchandise exports / imports / balance | NSA | Monthly Trade Bulletin XLSX | Monthly | — | Total exports and imports of goods and published trade balance (N$ million, NSA Table 9). |
| GDP sector share (% of GDP) | NSA | Quarterly GDP Tables (activity) | Quarterly | Industry | Quarterly share of GDP by economic activity, at current prices. |
| GDP expenditure share (% of GDP) | NSA | Quarterly GDP Tables (expenditure) | Quarterly | Expenditure component | Selected quarterly expenditure components as a share of GDP. |
| Repo rate | Bank of Namibia | Repo History XLSX | Monthly | — | Bank of Namibia repo rate as at month-end. |
| Unemployment rate (SDG 8.5.2) | NSA SDGs Portal | Public API | Years 2014, 2016, 2018, 2023 | Sex, Area, Age group, Geography | Official published unemployment-rate observations disaggregated by sex and urban/rural area. |
| NSA release calendar (ICS) | NSA | Release calendar feed | Event-based | — | Official scheduled release dates from NSA's ICS feed. |

**Policy:** If a source is unavailable the dashboard keeps its last successful observations with their original retrieval timestamps and marks the refresh failure. It never silently substitutes sample values. A release calendar is empty until official release dates are confirmed from the NSA ICS feed.

## Quick start

```bash
# One-time setup (creates .venv, installs openpyxl 3.1.5)
./setup.sh

# Start the server (dashboard + API on same origin)
./run.sh
# visit http://127.0.0.1:8000

# In a second terminal: verify static assets and live source coverage
./smoke.sh --require-live
```

Requirements: Python 3.9+ (CI runs on Python 3.12; on macOS `./setup.sh` defaults to `/Library/Developer/CommandLineTools/usr/bin/python3`, adjust `PYTHON` env var if needed). The only runtime dependencies are pinned: `openpyxl==3.1.5` and its XML reader `et-xmlfile==2.0.0`, used to read official NSA/BoN XLSX workbooks. Server bind settings are configurable via `./run.sh --host 127.0.0.1 --port 8010` or the `HOST` / `PORT` environment variables; loopback is the default.

`./smoke.sh` checks the running dashboard's static assets and API contract. Add `--require-live` to fail if no upstream source is currently reachable; the normal check reports live, stale, and unavailable sources without treating a publisher outage as a broken local app.

## Dashboard features

- **Headline KPIs** for GDP growth, annual inflation, unemployment, trade balance with live/stale/unavailable status.
- **Trendline chart & multi-series comparison** with dimension selector (zone, sector, expenditure component, geography/population group), 5-obs / all / year-range views, true calendar time axis, aligned small-multiples panels with synced date cursor, single/dual-axis overlay mode (up to 4 series), and SVG tooltips/legend.
- **Provenance panel** per series: latest observation, source, retrieval time, observation status, publisher release date, revision note, direct source/download/release links.
- **Indicator catalog** searchable by text, category (GDP / Prices / Labour / Trade / Monetary), publisher; shows latest value, period, source state, retrieval time, dimension badge, and one-click chart jump.
- **Release watch**: NSA scheduled releases from ICS feed + actual publication dates attached to loaded indicators.
- **CSV export** (scoped: current chart view with active filters, or all observations). Columns include source status, cache state, release date, source error, revision, approval date, and every dimension — formula-injection safe.
- **Accessibility**: skip link, semantic landmarks, labelled controls, live regions, reduced-motion respect, focus-visible outlines, responsive grid down to 390px.
- **Methodology dialog** per series: definition, observation detail, source links, methodology/comparability, revisions, published dimensions.

## API endpoints

All endpoints return JSON. Errors are HTTP 503 (upstream unavailable) or 502 (invalid upstream data) with a JSON body; no tracebacks or internal URLs are exposed.

| Endpoint | Description |
|----------|-------------|
| `GET /api/dashboard` | Consolidated payload: indicators, per-source cache state, errors, NSA release events, actual publication dates. |
| `GET /api/indicators/<id>` | Single indicator with all observations and provenance. |
| `GET /api/indicators/ncpi` | Both NCPI annual and monthly indicators. |
| `GET /api/indicators/zonal-cpi` | Zonal CPI (annual + monthly, per zone). |
| `GET /api/indicators/trade` | Exports, imports, balance. |
| `GET /api/indicators/gdp-shares` | Sector + expenditure shares. |
| `GET /api/indicators/repo-rate` | Bank of Namibia repo rate. |
| `GET /api/indicators/unemployment` | SDG 8.5.2 unemployment. |
| `GET /api/releases` | NSA release calendar events (filtered to future dates in Windhoek time). |
| `GET /` `GET /app.js` `GET /styles.css` `GET /dashboard-core.mjs` | Static assets. |

**Cache:** 15-minute in-process cache per source loader. On fresh miss, loaders run in parallel (≤5 at once). On failure, the last good payload is returned with `source_state: "stale"` and original `retrieved_at` preserved. First-ever failure yields `source_state: "unavailable"`.

## Tests

```bash
# Python tests (schema, ingestion, cache, HTTP contracts)
.venv/bin/python -m unittest -v

# Node.js tests (core logic: filtering, grouping, CSV, headline selection)
node --test test_dashboard_core.mjs
```

53 Python tests + 12 Node tests cover:
- World Bank / NSA / BoN normalization and error handling
- Workbook validation (header-discovered columns, named workbook selection, duplicate/invalid observation rejection)
- Indicator schema validation (period formats, ISO timestamps, dimension-aware duplicate keys, required provenance)
- Transport retry logic (transient retry, permanent fail-fast, oversized reject, timeout bound)
- Cache behavior (fresh hit, stale fallback, first-fail unavailable)
- HTTP contracts (dashboard keeps available sources, redacts failed-source details, 503 on single-indicator failure)
- UI markup (separate JS/CSS, required IDs/labels/roles, skip link, accessible chart, no inline code or demo values)
- Static asset serving (`/`, `/app.js`, `/dashboard-core.mjs`, `/styles.css`)
- Smoke check (static assets, dashboard API contract, live/stale/unavailable source counts)
- Core logic: period filtering, dimension grouping, headline unemployment logic, CSV with filters and formula safety

## Data integrity

- **No demo/sample values** are ever described as current or official. The UI and API show `Unavailable` when a source has no verified observations.
- **Retrieval time** = when this app fetched the source, not the publisher's revision time. Publisher release dates are shown separately when the source supplies them.
- **Observations are immutable** once normalized; cache returns the exact prior payload.
- **Dimensions preserved**: zone, sector, expenditure component, geography, sex, area, age group all carried through to chart, catalog, CSV, and provenance.
- **Revisions flagged**: NSA trade bulletin explicitly compares revised vs. earlier values; the parser keeps the published balance and surfaces the revision note.
- **SDG unemployment** used only as an approved published series with dimensions; not a substitute for a monthly labour force survey.
- **Release calendar** intentionally empty until official ICS dates are confirmed.

## Project structure

```
index.html          # Dashboard markup (semantic, accessible)
app.js              # ES module application (loads dashboard-core.mjs)
dashboard-core.mjs  # Pure logic: filter/group/CSV/headline selection
styles.css          # Responsive, reduced-motion, accessible stylesheet
server.py           # ThreadingHTTPServer + source loaders + cache
http_client.py      # Retrying fetch_bytes with safe error types
indicator_schema.py # Typed Indicator/Observation + World Bank normalizer
nsa_ingest.py       # NCPI workbook discovery, ICS calendar parsing
additional_ingest.py# Zonal CPI, trade, GDP shares, BoN repo, SDG unemployment
requirements.txt    # openpyxl==3.1.5, et-xmlfile==2.0.0
setup.sh / run.sh / smoke.sh  # Reproducible venv, launch, and smoke check
smoke_check.py       # Static/API contract probe for a running local instance
test_*.py           # Python test suites (unittest)
test_dashboard_core.mjs  # Node test runner for core logic
```

## Extending

1. Add a new loader in `additional_ingest.py` (or `nsa_ingest.py` / `ingest.py`).
2. Register it in `server.py` `_load_all_sources()` with a unique key and loader callable.
3. The loader returns an `Indicator` (or tuple) from `indicator_schema.py`.
4. Add a fixture test in `test_additional_ingest.py` and a live smoke if the source is public.
5. The dashboard auto-discovers the new indicator via `/api/dashboard` — no UI code changes needed for catalog, chart, CSV, provenance, or release watch.

## License

MIT — see `LICENSE` if present. Official source data © respective publishers (NSA, BoN, World Bank).