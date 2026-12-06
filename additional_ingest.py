"""Verified public NSA, BoN, and NSA SDG indicator adapters."""
import json
import math
import re
from datetime import datetime
from io import BytesIO
from urllib.parse import urljoin, urlparse

from http_client import fetch_bytes
from indicator_schema import Indicator, Observation
from nsa_ingest import (
    MONTHS,
    PRODUCT_URL as NCPI_PRODUCT_URL,
    _Links,
    _anchors,
    _fetch,
    _fetch_resource,
    _period_from_cell,
    _release_date_from_page,
    choose_excel_workbook,
    choose_latest_release,
)

TRADE_PRODUCT_URL = "https://nsa.org.na/statistics/product/monthly-trade-reports"
GDP_PRODUCT_URL = "https://nsa.org.na/statistics/product/quarterly-gdp"
BON_REPO_PAGE_URL = "https://www.bon.com.na/Bank/Monetary-Policy/Repo-rate-history.aspx"
SDG_EXPORT_URL = "https://sdg.nsa.org.na/api/public/export?indicator=8.5.2&format=json"
SDG_SOURCE_URL = "https://sdg.nsa.org.na"


def _load_workbook(payload: bytes, source: str):
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise RuntimeError("Missing dependency openpyxl. Run ./setup.sh to create the project environment.") from None
    try:
        return load_workbook(BytesIO(payload), read_only=True, data_only=True)
    except Exception:
        raise ValueError("%s workbook is not a readable XLSX file" % source) from None


def _text(value):
    return " ".join(str(value).strip().lower().replace("–", "-").split()) if value is not None else ""


def _number(value, source):
    if value is None or (isinstance(value, str) and value.strip() in ("", "-", "—", "–")):
        return None
    if isinstance(value, bool):
        raise ValueError("%s value must be numeric" % source)
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError("%s value must be numeric" % source) from None
    if not math.isfinite(result):
        raise ValueError("%s value must be finite" % source)
    return result


def _rows(sheet):
    return list(sheet.iter_rows(values_only=True))


def _month_period(year_cell, month_cell, current_year, source):
    if isinstance(year_cell, bool):
        raise ValueError("%s year is invalid" % source)
    if year_cell not in (None, ""):
        if isinstance(year_cell, int) or (isinstance(year_cell, float) and math.isfinite(year_cell) and int(year_cell) == year_cell):
            current_year = int(year_cell)
        elif isinstance(year_cell, str) and re.fullmatch(r"\d{4}", year_cell.strip()):
            current_year = int(year_cell.strip())
        else:
            raise ValueError("%s year is invalid" % source)
    if current_year is not None and not 1900 <= current_year <= 2200:
        raise ValueError("%s year is outside the supported range" % source)
    if isinstance(month_cell, str):
        label = month_cell.strip().rstrip(".").lower()
        if not label:
            return None, current_year
        month = MONTHS.get(label)
        if month and current_year:
            return "%04d-%02d" % (current_year, month), current_year
        match = re.fullmatch(r"(\d{4})[-/]?(\d{2})", label)
        if match:
            year, month = map(int, match.groups())
            if not 1900 <= year <= 2200 or not 1 <= month <= 12:
                raise ValueError("%s month is invalid" % source)
            return "%04d-%02d" % (year, month), current_year
    if month_cell is None:
        return None, current_year
    raise ValueError("%s month is invalid" % source)


def choose_zonal_annex(links) -> str:
    """Use the canonical year-labelled Zonal CPI Annex, rejecting ambiguity."""
    candidates = []
    for url, label in links:
        if not urlparse(url).path.lower().endswith(".xlsx"):
            continue
        if "zonal" not in (label + " " + url).lower() or "cpi" not in (label + " " + url).lower():
            continue
        year_match = re.search(r"20\d{2}", label + " " + url)
        if year_match:
            candidates.append((int(year_match.group(0)), url, label.strip().lower()))
    if not candidates:
        raise ValueError("NSA NCPI product page did not link a dated zonal CPI annex")
    latest_year = max(item[0] for item in candidates)
    latest = [item for item in candidates if item[0] == latest_year]
    canonical = [item for item in latest if re.sub(r"^xlsx\s*,\s*", "", item[2]).strip() == "zonal cpis %s annex" % latest_year]
    if len(canonical) == 1:
        return canonical[0][1]
    if len(latest) == 1:
        return latest[0][1]
    raise ValueError("NSA zonal CPI annex selection is ambiguous")


def parse_zonal_ncpi_workbook(payload: bytes, *, source_url: str, download_url: str, release_url: str, retrieved_at: str):
    workbook = _load_workbook(payload, "NSA zonal CPI")
    try:
        parsed = None
        for sheet in workbook.worksheets:
            rows = _rows(sheet)
            for header_index, header in enumerate(rows[:40]):
                labels = [_text(cell) for cell in header]
                if not any("m-o-m" in label for label in labels) or not any("y-o-y" in label for label in labels):
                    continue
                zones = []
                for prior in rows[max(0, header_index - 4):header_index]:
                    for column, cell in enumerate(prior):
                        match = re.fullmatch(r"zone\s*(\d+)", _text(cell))
                        if match and column + 2 < len(labels) and "m-o-m" in labels[column + 1] and "y-o-y" in labels[column + 2]:
                            zones.append(("Zone %s" % int(match.group(1)), column, column + 1, column + 2))
                if zones and "period" in labels:
                    period_col = labels.index("period")
                    year_col = period_col
                    if period_col + 1 < len(labels) and not labels[period_col + 1]:
                        period_col += 1
                    parsed = (rows, header_index, year_col, period_col, zones)
                    break
            if parsed:
                break
        if not parsed:
            raise ValueError("NSA zonal CPI workbook is missing the zone and m-o-m/y-o-y headers")
        rows, header_index, year_col, period_col, zones = parsed
        observations = {"annual": [], "monthly": []}
        current_year = None
        for row in rows[header_index + 1:]:
            cells = list(row)
            max_col = max(max(item[1:]) for item in zones)
            cells += [None] * max(0, max_col + 1 - len(cells))
            if isinstance(cells[period_col], str) and cells[period_col].strip().lower().startswith(("an.", "annual average")):
                continue
            period, current_year = _period_from_cell(cells[year_col], cells[period_col], current_year)
            if period is None:
                if any(cells[column] not in (None, "") for zone, _index, month, annual in zones for column in (month, annual)):
                    raise ValueError("NSA zonal CPI row has values but no valid period")
                continue
            for zone, _index, monthly_col, annual_col in zones:
                monthly_value = _number(cells[monthly_col], "NSA zonal CPI")
                annual_value = _number(cells[annual_col], "NSA zonal CPI")
                if monthly_value is not None:
                    observations["monthly"].append(Observation(period, monthly_value, "%", geography=zone, geography_type="zone", zone=zone, source_status="official"))
                if annual_value is not None:
                    observations["annual"].append(Observation(period, annual_value, "%", geography=zone, geography_type="zone", zone=zone, source_status="official"))
        common = dict(
            source="NSA", source_url=source_url, download_url=download_url, release_url=release_url,
            retrieved_at=retrieved_at, frequency="monthly",
            revision_note="No revision note supplied by the source annex.",
            description="NSA-published consumer-price inflation by published CPI zone.",
            methodology="Zonal CPI Annex, all-items m-o-m and y-o-y percentage changes; zones are the NSA's published grouping, not administrative regions.",
        )
        result = []
        for kind, label in (("annual", "year-on-year"), ("monthly", "month-on-month")):
            values = sorted(observations[kind], key=lambda item: (item.period, item.zone))
            if not values:
                raise ValueError("NSA zonal CPI workbook contains no %s observations" % kind)
            result.append(Indicator(
                id="ncpi-zonal-%s-inflation" % kind,
                name="Zonal CPI inflation (%s)" % label,
                unit="%", observations=tuple(values),
                reference_period=max(item.period for item in values), **common,
            ))
        return tuple(result)
    finally:
        workbook.close()


def fetch_zonal_ncpi_indicators(timeout: int = 30):
    product = _fetch(NCPI_PRODUCT_URL, timeout=timeout)
    download_url = choose_zonal_annex(_anchors(product, NCPI_PRODUCT_URL))
    resource = _fetch_resource(download_url, timeout=timeout, source="NSA zonal CPI")
    return parse_zonal_ncpi_workbook(
        resource.body, source_url=NCPI_PRODUCT_URL, download_url=download_url,
        release_url=NCPI_PRODUCT_URL, retrieved_at=resource.fetched_at,
    )


def _revision_table(workbook):
    revisions = {}
    for sheet in workbook.worksheets:
        rows = _rows(sheet)
        first_text = " ".join(_text(cell) for cell in rows[0][:5]) if rows else ""
        title_text = _text(sheet.title + " " + first_text)
        if "revision" not in title_text:
            continue
        month_match = re.search(r"(january|february|march|april|may|june|july|august|september|october|november|december)\s+(20\d{2})", title_text)
        if not month_match:
            continue
        period_month = MONTHS[month_match.group(1)]
        revision_period = "%04d-%02d" % (int(month_match.group(2)), period_month)
        for header_index, row in enumerate(rows[:20]):
            header = [_text(cell) for cell in row]
            if not header or header[0] != "flow":
                continue
            old_col = next((i for i, cell in enumerate(header) if "as reported in" in cell and i > 0), None)
            new_col = next((i for i, cell in enumerate(header) if "as reported in" in cell and i > (old_col or 0)), None)
            diff_col = next((i for i, cell in enumerate(header) if "difference" in cell and " in %" not in cell), None)
            if old_col is None or new_col is None or diff_col is None:
                raise ValueError("NSA trade revision table has an unexpected header")
            for data in rows[header_index + 1:]:
                flow = _text(data[0]) if data else ""
                key = {"total exports": "exports", "total imports": "imports", "trade balance": "balance"}.get(flow)
                if not key:
                    continue
                old_value = _number(data[old_col], "NSA trade revision")
                new_value = _number(data[new_col], "NSA trade revision")
                difference = _number(data[diff_col], "NSA trade revision")
                if old_value is not None and new_value is not None and difference is not None:
                    revisions[(revision_period, key)] = "%s revised in the current bulletin: previous %s; revised %s; difference %s N$ million (Table 1)." % (
                        revision_period, old_value, new_value, difference,
                    )
            break
    return revisions


def parse_trade_workbook(payload: bytes, *, source_url: str, download_url: str, release_url: str, retrieved_at: str, release_date=None):
    workbook = _load_workbook(payload, "NSA trade")
    try:
        table = None
        for sheet in workbook.worksheets:
            rows = _rows(sheet)
            for index, row in enumerate(rows[:20]):
                header = [_text(cell) for cell in row]
                required = {"year", "period", "exports", "imports"}
                balance_col = next((i for i, label in enumerate(header) if label in ("trade bal", "trade balance")), None)
                if required.issubset(set(header)) and balance_col is not None:
                    title = " ".join(str(cell) for cell in rows[max(0, index - 2)] if cell is not None)
                    title += " " + " ".join(str(cell) for cell in rows[max(0, index - 1)] if cell is not None)
                    if "n$" not in title.lower() or not re.search(r"\btable\s*9\b", title.lower()):
                        continue
                    columns = {"year": header.index("year"), "period": header.index("period"), "exports": header.index("exports"), "imports": header.index("imports"), "balance": balance_col}
                    table = (rows, index, columns)
                    break
            if table:
                break
        if not table:
            raise ValueError("NSA trade workbook is missing the Table 9 trade-balance schema")
        rows, header_index, columns = table
        revisions = _revision_table(workbook)
        by_series = {"exports": [], "imports": [], "balance": []}
        current_year = None
        for row in rows[header_index + 1:]:
            cells = list(row)
            if len(cells) <= max(columns.values()):
                cells += [None] * (max(columns.values()) + 1 - len(cells))
            period, current_year = _month_period(cells[columns["year"]], cells[columns["period"]], current_year, "NSA trade")
            values = {key: _number(cells[index], "NSA trade") for key, index in columns.items() if key in by_series}
            if period is None:
                if any(value is not None for value in values.values()):
                    raise ValueError("NSA trade row has values but no valid month")
                continue
            for key, value in values.items():
                if value is None:
                    raise ValueError("NSA trade table is missing a published %s value" % key)
                by_series[key].append(Observation(
                    period, value, "N$ million", revision=revisions.get((period, key)),
                    source_status="revised" if (period, key) in revisions else "official",
                ))
        if not all(by_series.values()):
            raise ValueError("NSA trade table contains no complete monthly records")
        revision_periods = sorted({period for period, _key in revisions})
        note = ("The workbook's Table 1 lists revised values for %s." % ", ".join(revision_periods)) if revisions else "No revision table supplied by the source workbook."
        common = dict(
            source="NSA", source_url=source_url, download_url=download_url, release_url=release_url,
            release_date=release_date, retrieved_at=retrieved_at, frequency="monthly",
            revision_note=note,
        )
        definitions = (
            ("exports", "Merchandise exports", "Total exports of goods, N$ million, as published in NSA Table 9."),
            ("imports", "Merchandise imports", "Total imports of goods, N$ million, as published in NSA Table 9."),
            ("balance", "Merchandise trade balance", "Trade balance as published in NSA Table 9; not calculated from exports and imports by this dashboard."),
        )
        result = []
        for key, name, description in definitions:
            values = tuple(sorted(by_series[key], key=lambda item: item.period))
            result.append(Indicator(
                id="trade-%s" % key, name=name, unit="N$ million", observations=values,
                reference_period=values[-1].period, description=description,
                methodology="NSA International Merchandise Trade Statistics, Table 9; values are in N$ million.", **common,
            ))
        return tuple(result)
    finally:
        workbook.close()


def _year_quarter(row, columns, source, current_year=None):
    year_cell = row[columns["year"]]
    quarter_cell = row[columns["quarter"]]
    if year_cell not in (None, ""):
        try:
            year = int(year_cell)
        except (TypeError, ValueError):
            raise ValueError("%s year is invalid" % source) from None
        if str(year_cell).strip() not in (str(year), "%.1f" % year) or not 1900 <= year <= 2200:
            raise ValueError("%s year is invalid" % source)
        current_year = year
    if quarter_cell in (None, ""):
        return None, current_year
    try:
        quarter = int(quarter_cell)
    except (TypeError, ValueError):
        raise ValueError("%s quarter is invalid" % source) from None
    if str(quarter_cell).strip() not in (str(quarter), "%.1f" % quarter) or quarter not in (1, 2, 3, 4) or current_year is None:
        raise ValueError("%s quarter period is invalid" % source)
    return "%04d-Q%s" % (current_year, quarter), current_year


def _parse_share_table(rows, *, source):
    for index, row in enumerate(rows[:15]):
        title = " ".join(_text(cell) for cell in rows[max(0, index - 2)] if cell is not None)
        title += " " + " ".join(_text(cell) for cell in rows[max(0, index - 1)] if cell is not None)
        header = [_text(cell) for cell in row]
        if "percentage share to gdp" not in title and "percentage share to gdp" not in " ".join(header):
            continue
        if "year" not in header or "quarter" not in header:
            continue
        columns = {"year": header.index("year"), "quarter": header.index("quarter")}
        metrics = [(col, str(cell).strip()) for col, cell in enumerate(row) if col >= 2 and cell is not None and str(cell).strip()]
        if not metrics:
            continue
        observations = []
        current_year = None
        for data in rows[index + 1:]:
            cells = list(data)
            max_col = max([columns["year"], columns["quarter"]] + [col for col, _name in metrics])
            cells += [None] * max(0, max_col + 1 - len(cells))
            period, current_year = _year_quarter(cells, columns, source, current_year)
            if period is None:
                if any(cells[col] not in (None, "") for col, _name in metrics):
                    raise ValueError("%s share table has values without a quarter" % source)
                continue
            for col, name in metrics:
                folded = _text(name)
                if folded in ("gdp at market prices", "gdp at constant prices", "gross domestic product", "gross domestic expenditure", "all indust. at basic prices"):
                    continue
                value = _number(cells[col], source)
                if value is not None:
                    observations.append((period, name.strip(), value))
        return observations
    return None


def parse_sector_gdp_workbook(payload: bytes, *, source_url: str, download_url: str, release_url: str, retrieved_at: str, release_date=None):
    workbook = _load_workbook(payload, "NSA quarterly GDP")
    try:
        sectors = []
        expenditures = []
        for sheet in workbook.worksheets:
            rows = _rows(sheet)
            sheet_title = " ".join(_text(cell) for row in rows[:3] for cell in row if cell is not None)
            if "gross domestic product by activity" in sheet_title:
                parsed = _parse_share_table(rows, source="NSA GDP sector")
                if parsed:
                    sectors.extend(parsed)
            elif "gross domestic product by expenditure" in sheet_title:
                parsed = _parse_share_table(rows, source="NSA GDP expenditure")
                if parsed:
                    expenditures.extend(parsed)
        if not sectors or not expenditures:
            raise ValueError("NSA quarterly GDP workbook is missing activity or expenditure share tables")
        sector_obs = tuple(sorted((Observation(period, value, "% of GDP", sector=name, source_status="official") for period, name, value in sectors), key=lambda item: (item.period, item.sector)))
        component_obs = tuple(sorted((Observation(period, value, "% of GDP", component=name, source_status="official") for period, name, value in expenditures), key=lambda item: (item.period, item.component)))
        common = dict(
            source="NSA", source_url=source_url, download_url=download_url, release_url=release_url,
            release_date=release_date, retrieved_at=retrieved_at, frequency="quarterly",
            unit="% of GDP", revision_note="No revision note supplied by the source workbook.",
        )
        return (
            Indicator(
                id="gdp-sector-share", name="GDP by industry (current-price share)",
                observations=sector_obs, reference_period=max(item.period for item in sector_obs),
                description="Quarterly share of GDP by economic activity, at current prices.",
                methodology="NSA Quarterly GDP Tables 3-4, percentage share to GDP; a composition measure, not real sector output or growth.",
                comparability_note="Current-price shares can change with prices as well as quantities; do not interpret them as volume growth.", **common,
            ),
            Indicator(
                id="gdp-expenditure-share", name="GDP expenditure components (current-price share)",
                observations=component_obs, reference_period=max(item.period for item in component_obs),
                description="Selected quarterly expenditure components as a share of GDP.",
                methodology="NSA Quarterly GDP Table 10, current-price percentage share to GDP; total GDP and gross domestic expenditure are excluded from the component list.",
                comparability_note="Shares describe composition at current prices and are not real growth rates.", **common,
            ),
        )
    finally:
        workbook.close()


def choose_quarterly_gdp_workbook(links) -> str:
    candidates = []
    pattern = re.compile(r"quarter[_\s-]*([1-4])[_\s-]+(20\d{2})[_\s-]+gdp[_\s-]+tables", re.I)
    for url, _label in links:
        path = urlparse(url).path
        if not path.lower().endswith(".xlsx"):
            continue
        match = pattern.search(path)
        if match:
            quarter, year = map(int, match.groups())
            candidates.append(((year, quarter), url))
    if not candidates:
        raise ValueError("NSA quarterly GDP page did not link a dated GDP Tables workbook")
    latest = max(item[0] for item in candidates)
    choices = [url for period, url in candidates if period == latest]
    if len(choices) != 1:
        raise ValueError("NSA quarterly GDP workbook selection is ambiguous")
    return choices[0]


def fetch_sector_gdp_indicators(timeout: int = 30):
    page = _fetch(GDP_PRODUCT_URL, timeout=timeout, source="NSA quarterly GDP")
    workbook_url = choose_quarterly_gdp_workbook(_anchors(page, GDP_PRODUCT_URL))
    resource = _fetch_resource(workbook_url, timeout=timeout, source="NSA quarterly GDP")
    return parse_sector_gdp_workbook(
        resource.body, source_url=GDP_PRODUCT_URL, download_url=workbook_url,
        release_url=GDP_PRODUCT_URL, retrieved_at=resource.fetched_at,
        release_date=_release_date_from_page(page),
    )


def parse_repo_rate_workbook(payload: bytes, *, source_url: str, download_url: str, retrieved_at: str):
    workbook = _load_workbook(payload, "Bank of Namibia repo-rate")
    try:
        for sheet in workbook.worksheets:
            rows = _rows(sheet)
            for index, row in enumerate(rows[:20]):
                header = [_text(cell) for cell in row]
                month_col = next((col for col, label in enumerate(header) if label == "month"), None)
                rate_col = next((col for col, label in enumerate(header) if "percent per annum" in label), None)
                if month_col is None or rate_col is None:
                    continue
                observations = []
                for data in rows[index + 1:]:
                    cells = list(data) + [None] * max(0, max(month_col, rate_col) + 1 - len(data))
                    label = str(cells[month_col] or "").strip()
                    if not label:
                        continue
                    match = re.fullmatch(r"(\d{4})M(0[1-9]|1[0-2])", label)
                    if not match:
                        if cells[rate_col] not in (None, ""):
                            raise ValueError("BoN repo-rate observation has an invalid month")
                        continue
                    period = "%s-%s" % match.groups()
                    value = _number(cells[rate_col], "BoN repo-rate")
                    if value is None:
                        continue
                    observations.append(Observation(period, value, "% per annum", source_status="official"))
                observations.sort(key=lambda item: item.period)
                if not observations:
                    raise ValueError("BoN repo-rate workbook contains no observations")
                return Indicator(
                    id="bon-repo-rate", name="Bank of Namibia repo rate",
                    source="Bank of Namibia", source_url=source_url,
                    download_url=download_url, unit="% per annum", observations=tuple(observations),
                    retrieved_at=retrieved_at, frequency="monthly",
                    reference_period=observations[-1].period,
                    description="Bank of Namibia repo rate as at month-end.",
                    methodology="BoN Repo Rate History spreadsheet, monthly rate in percent per annum; not the prime lending rate.",
                    revision_note="No revision note supplied by the source workbook.",
                )
    finally:
        workbook.close()
    raise ValueError("BoN repo-rate workbook is missing the Month / Percent per annum schema")


def _bon_links(page: bytes):
    parser = _Links()
    parser.feed(page.decode("utf-8", errors="replace"))
    links = []
    for href, label in parser.links:
        if not href:
            continue
        url = urljoin(BON_REPO_PAGE_URL, href)
        if urlparse(url).hostname == "www.bon.com.na":
            links.append((url, label))
    return links


def choose_repo_workbook(links) -> str:
    matches = [url for url, _label in links if re.search(r"repo-history\.xlsx\.aspx(?:$|\?)", url, re.I)]
    if len(matches) != 1:
        raise ValueError("Bank of Namibia repo-rate page did not identify one Repo History spreadsheet")
    return matches[0]


def fetch_repo_rate_indicator(timeout: int = 30):
    page = _fetch(BON_REPO_PAGE_URL, timeout=timeout, source="Bank of Namibia repo rate")
    download_url = choose_repo_workbook(_bon_links(page))
    resource = _fetch_resource(download_url, timeout=timeout, source="Bank of Namibia repo rate")
    return parse_repo_rate_workbook(
        resource.body, source_url=BON_REPO_PAGE_URL, download_url=download_url,
        retrieved_at=resource.fetched_at,
    )


def normalize_sdg_unemployment(payload, *, retrieved_at: str):
    if not isinstance(payload, dict) or payload.get("indicator") != "8.5.2" or not isinstance(payload.get("figures"), list):
        raise ValueError("NSA SDG unemployment API returned an unexpected response schema")
    if payload.get("containsSyntheticData") is not False:
        raise ValueError("NSA SDG unemployment export contains or may contain synthetic data")
    observations = []
    for row in payload["figures"]:
        if not isinstance(row, dict) or row.get("indicatorCode") != "8.5.2":
            raise ValueError("NSA SDG unemployment API returned an unexpected observation")
        if row.get("synthetic") is not False:
            raise ValueError("NSA SDG unemployment observation is synthetic or unverified")
        if row.get("unit") != "%":
            raise ValueError("NSA SDG unemployment observation has an unexpected unit")
        if not all(isinstance(row.get(key), str) and row[key].strip() for key in ("region", "regionName", "sex", "area", "ageGroup", "source")):
            raise ValueError("NSA SDG unemployment observation is missing dimensions or source")
        approved_on = row.get("approvedOn")
        try:
            datetime.strptime(approved_on, "%Y-%m-%d")
        except (TypeError, ValueError):
            raise ValueError("NSA SDG unemployment observation has an invalid approval date") from None
        year = row.get("year")
        value = _number(row.get("value"), "NSA SDG unemployment")
        if isinstance(year, bool) or not isinstance(year, int) or not 1900 <= year <= 2200 or value is None:
            raise ValueError("NSA SDG unemployment observation failed period/value validation")
        observations.append(Observation(
            str(year), value, "%", geography=row["regionName"], geography_code=row["region"],
            geography_type="national" if row["region"] == "NA" else "region",
            sex=row["sex"], area=row["area"], age_group=row["ageGroup"],
            source_status="approved, non-synthetic", source_note=row["source"], approved_on=approved_on,
        ))
    observations.sort(key=lambda item: (item.period, item.geography_code, item.sex, item.area, item.age_group))
    if not observations:
        raise ValueError("NSA SDG unemployment export contains no published observations")
    return Indicator(
        id="unemployment-rate", name="Unemployment rate (SDG 8.5.2)",
        source="NSA SDGs Portal", source_url=SDG_SOURCE_URL, download_url=SDG_EXPORT_URL,
        unit="%", observations=tuple(observations), retrieved_at=retrieved_at,
        frequency="survey/census snapshots", reference_period=max(item.period for item in observations),
        description="Official published unemployment-rate observations disaggregated by sex and urban/rural area.",
        methodology="NSA SDG indicator 8.5.2 export; each observation retains its underlying source report and approval date.",
        comparability_note="2014, 2016 and 2018 values cite Labour Force Survey reports; 2023 cites the PHC Labour Force Report. Collection/source frameworks differ, so this is not a continuous annual series.",
        revision_note="No revision history supplied by the public export; per-row approval dates are retained.",
    )


def fetch_unemployment_indicator(timeout: int = 30):
    resource = fetch_bytes(SDG_EXPORT_URL, source="NSA SDG unemployment", timeout=timeout, max_bytes=5 * 1024 * 1024)
    try:
        payload = json.loads(resource.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("NSA SDG unemployment API returned invalid JSON") from None
    return normalize_sdg_unemployment(payload, retrieved_at=resource.fetched_at)


def fetch_trade_indicators(timeout: int = 30):
    product = _fetch(TRADE_PRODUCT_URL, timeout=timeout, source="NSA trade")
    release_url = choose_latest_release(_anchors(product, TRADE_PRODUCT_URL), "international-merchandise-trade")
    release_page = _fetch(release_url, timeout=timeout, source="NSA trade")
    download_url = choose_excel_workbook(_anchors(release_page, release_url))
    resource = _fetch_resource(download_url, timeout=timeout, source="NSA trade")
    return parse_trade_workbook(
        resource.body, source_url=TRADE_PRODUCT_URL, download_url=download_url,
        release_url=release_url, retrieved_at=resource.fetched_at,
        release_date=_release_date_from_page(release_page),
    )
