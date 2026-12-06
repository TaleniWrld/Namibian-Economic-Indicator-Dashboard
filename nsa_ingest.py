"""Official NSA NCPI workbook and release-calendar ingestion."""
from datetime import date, datetime
from html.parser import HTMLParser
from io import BytesIO
import math
import re
from urllib.parse import urljoin, urlparse

from http_client import fetch_bytes
from indicator_schema import Indicator, Observation

PRODUCT_URL = "https://nsa.org.na/statistics/product/ncpi"
CALENDAR_URL = "https://nsa.org.na/api/release-calendar/feed.ics"
CALENDAR_PAGE_URL = "https://nsa.org.na/calendar"
MONTHS = {name.lower(): index for index, name in enumerate(("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1)}
MONTHS.update({name[:3].lower(): month for name, month in MONTHS.items() if len(name) > 3})
MONTHS.update({"sept": 9})


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self._href = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._href is not None:
            self.links.append((self._href, " ".join(" ".join(self._text).split())))
            self._href = None
            self._text = []


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        if data.strip():
            self.parts.append(data.strip())


def _fetch_resource(url: str, timeout: int = 30, source: str = "NSA"):
    return fetch_bytes(url, source=source, timeout=timeout)


def _fetch(url: str, timeout: int = 30, source: str = "NSA") -> bytes:
    return _fetch_resource(url, timeout=timeout, source=source).body


def _anchors(page: bytes, base_url: str):
    parser = _Links()
    parser.feed(page.decode("utf-8", errors="replace"))
    links = []
    for href, text in parser.links:
        if not href:
            continue
        resolved = urljoin(base_url, href)
        if urlparse(resolved).hostname in {"nsa.org.na", "www.nsa.org.na"}:
            links.append((resolved, text))
    return links


def choose_latest_release(links, product_prefix: str) -> str:
    """Select the newest month/year slug rather than trusting page link order."""
    candidates = []
    pattern = re.compile(r"^%s-([a-z]+)-(\d{4})$" % re.escape(product_prefix.lower()))
    for url, _label in links:
        path = urlparse(url).path.rstrip("/")
        match = pattern.match(path.rsplit("/", 1)[-1].lower())
        if match and match.group(1) in MONTHS:
            candidates.append(((int(match.group(2)), MONTHS[match.group(1)]), url))
    if not candidates:
        raise ValueError("NSA product page did not link a dated release")
    return max(candidates, key=lambda item: item[0])[1]


def choose_excel_workbook(links) -> str:
    """Select an explicitly labelled Excel Tables workbook or one unambiguous XLSX."""
    workbooks = [(url, label) for url, label in links if urlparse(url).path.lower().endswith(".xlsx")]
    preferred = [
        (url, label) for url, label in workbooks
        if "excel tables" in label.lower() or "excel-tables" in url.lower()
    ]
    if len(preferred) == 1:
        return preferred[0][0]
    if len(preferred) > 1:
        exact = [(url, label) for url, label in preferred if label.strip().lower() == "excel tables"]
        if len(exact) == 1:
            return exact[0][0]
        raise ValueError("NSA release has multiple Excel Tables workbooks; selection is ambiguous")
    if len(workbooks) == 1:
        return workbooks[0][0]
    if not workbooks:
        raise ValueError("NSA release page did not link an Excel workbook")
    raise ValueError("NSA release has multiple unlabelled Excel workbooks")


def _latest_release_page() -> str:
    return choose_latest_release(_anchors(_fetch(PRODUCT_URL), PRODUCT_URL), "ncpi")


def _release_workbook(release_url: str) -> str:
    return choose_excel_workbook(_anchors(_fetch(release_url), release_url))


def _column_map(header):
    cells = [str(value).strip().lower() if value is not None else "" for value in header]
    monthly = next((i for i, label in enumerate(cells) if "monthly inflation rate" in label or "monthly inflation" in label), None)
    annual = next((i for i, label in enumerate(cells) if "annual inflation rate" in label or "annual inflation" in label), None)
    if monthly is None or annual is None:
        return None
    year = next((i for i, label in enumerate(cells) if label == "year"), None)
    month = next((i for i, label in enumerate(cells) if label == "month"), None)
    period = next((i for i, label in enumerate(cells) if label == "period"), None)
    if year is not None and month is not None:
        year_col, period_col = year, month
    elif period is not None and period + 1 < len(cells) and not cells[period + 1]:
        # NSA's table uses a merged Period heading over year and month columns.
        year_col, period_col = period, period + 1
    elif period is not None:
        year_col, period_col = period, period
    else:
        return None
    return {"year": year_col, "period": period_col, "monthly": monthly, "annual": annual}


def _number_or_missing(value):
    if value is None or (isinstance(value, str) and value.strip() in ("", "-", "—", "–")):
        return None
    if isinstance(value, bool):
        raise ValueError("NSA NCPI value must be numeric")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError("NSA NCPI value must be numeric") from None
    if not math.isfinite(number):
        raise ValueError("NSA NCPI value must be finite")
    return number


def _period_from_cell(year_cell, period_cell, current_year):
    year = current_year
    if isinstance(year_cell, bool):
        raise ValueError("NSA NCPI year is invalid")
    if isinstance(year_cell, (int, float)):
        if not math.isfinite(float(year_cell)) or int(year_cell) != year_cell or not 1900 <= int(year_cell) <= 2200:
            raise ValueError("NSA NCPI year is invalid")
        year = int(year_cell)
    elif isinstance(year_cell, str) and year_cell.strip():
        if re.fullmatch(r"\d{4}", year_cell.strip()):
            year = int(year_cell.strip())
        else:
            raise ValueError("NSA NCPI year is invalid")

    if isinstance(period_cell, datetime):
        return period_cell.strftime("%Y-%m"), year
    if isinstance(period_cell, date):
        return period_cell.strftime("%Y-%m"), year
    if isinstance(period_cell, (int, float)) and not isinstance(period_cell, bool):
        if int(period_cell) == period_cell and 1 <= int(period_cell) <= 12 and year is not None:
            return "%04d-%02d" % (year, int(period_cell)), year
        raise ValueError("NSA NCPI month is invalid")
    if isinstance(period_cell, str):
        label = period_cell.strip()
        if not label or label.lower().startswith(("an.", "annual average")):
            return None, year
        match = re.fullmatch(r"(\d{4})[-/]?(\d{2})", label)
        if match:
            candidate_year, candidate_month = int(match.group(1)), int(match.group(2))
            if not 1900 <= candidate_year <= 2200 or not 1 <= candidate_month <= 12:
                raise ValueError("NSA NCPI period is invalid")
            return "%04d-%02d" % (candidate_year, candidate_month), year
        month = MONTHS.get(label.rstrip(".").lower())
        if month and year is not None:
            return "%04d-%02d" % (year, month), year
    if period_cell is None:
        return None, year
    raise ValueError("NSA NCPI month is invalid")


def normalize_ncpi_rows(rows, *, source_url: str, download_url: str, release_url: str, retrieved_at: str, columns=None, release_date=None):
    """Normalize the NSA NCPI sheet using header-resolved period and rate columns."""
    columns = columns or {"year": 0, "period": 1, "monthly": 3, "annual": 4}
    annual = []
    monthly = []
    current_year = None
    max_column = max(columns.values())
    for row in rows:
        cells = list(row) + [None] * max(0, max_column + 1 - len(row))
        year_cell = cells[columns["year"]]
        period_cell = cells[columns["period"]]
        monthly_value = cells[columns["monthly"]]
        annual_value = cells[columns["annual"]]
        if isinstance(year_cell, (int, float, str)) and not isinstance(year_cell, bool) and str(year_cell).strip():
            is_year = (isinstance(year_cell, (int, float)) and math.isfinite(float(year_cell)) and int(year_cell) == year_cell) or (isinstance(year_cell, str) and re.fullmatch(r"\d{4}", year_cell.strip()))
            if is_year:
                numeric_year = int(year_cell)
                if not 1900 <= numeric_year <= 2200:
                    raise ValueError("NSA NCPI year is invalid")
                current_year = numeric_year
        if isinstance(period_cell, str) and period_cell.strip().lower().startswith(("an.", "annual average")):
            continue
        period, current_year = _period_from_cell(year_cell, period_cell, current_year)
        if period is None:
            if monthly_value not in (None, "") or annual_value not in (None, ""):
                raise ValueError("NSA NCPI data row has values but no valid observation period")
            continue
        monthly_number = _number_or_missing(monthly_value)
        annual_number = _number_or_missing(annual_value)
        if monthly_number is not None:
            monthly.append(Observation(period=period, value=monthly_number, unit="%"))
        if annual_number is not None:
            annual.append(Observation(period=period, value=annual_number, unit="%"))
    annual.sort(key=lambda observation: observation.period)
    monthly.sort(key=lambda observation: observation.period)
    if not annual or not monthly:
        raise ValueError("NSA NCPI workbook contained no usable monthly and annual observations")
    common = dict(
        source="NSA", source_url=source_url, download_url=download_url,
        release_url=release_url, release_date=release_date,
        retrieved_at=retrieved_at, frequency="monthly",
        revision_note="No revision note supplied by the source workbook.",
    )
    return (
        Indicator(
            id="ncpi-annual-inflation", name="Annual CPI inflation (year-on-year)", unit="%",
            observations=tuple(annual), description="Percentage change in the NCPI from the same month a year earlier.",
            methodology="NSA NCPI Table 1; annual inflation rate.", **common,
        ),
        Indicator(
            id="ncpi-monthly-inflation", name="Monthly CPI inflation (month-on-month)", unit="%",
            observations=tuple(monthly), description="Percentage change in the NCPI from the preceding month.",
            methodology="NSA NCPI Table 1; monthly inflation rate.", **common,
        ),
    )


def parse_ncpi_workbook(workbook_bytes: bytes, *, source_url: str, download_url: str, release_url: str, retrieved_at: str, release_date=None):
    """Discover the NCPI table by its labelled columns, not a fixed worksheet name."""
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise RuntimeError("Missing dependency openpyxl. Run ./setup.sh to create the project environment.") from None
    workbook = load_workbook(BytesIO(workbook_bytes), read_only=True, data_only=True)
    try:
        for sheet in workbook.worksheets:
            rows = list(sheet.iter_rows(values_only=True))
            for index, row in enumerate(rows[:40]):
                columns = _column_map(row)
                if columns is not None:
                    return normalize_ncpi_rows(
                        rows[index + 1:], source_url=source_url, download_url=download_url,
                        release_url=release_url, retrieved_at=retrieved_at,
                        columns=columns, release_date=release_date,
                    )
    finally:
        workbook.close()
    raise ValueError("NSA NCPI workbook is missing the expected monthly and annual inflation header")


def _release_date_from_page(page: bytes):
    parser = _Text()
    parser.feed(page.decode("utf-8", errors="replace"))
    text = " ".join(parser.parts)
    match = re.search(r"(?:published(?:\s+on)?|publication date|release date)\s*:?\s*(\d{1,2}[\s/-]+[A-Za-z]{3,9}[\s/-]+\d{4}|\d{4}-\d{2}-\d{2})", text, re.I)
    if not match:
        return None
    value = re.sub(r"\s+", " ", match.group(1)).strip()
    for pattern in ("%d %B %Y", "%d %b %Y", "%d-%b-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, pattern).date().isoformat()
        except ValueError:
            continue
    return None


def fetch_ncpi_indicators(timeout: int = 30):
    product_page = _fetch(PRODUCT_URL, timeout=timeout)
    release_url = choose_latest_release(_anchors(product_page, PRODUCT_URL), "ncpi")
    release_page = _fetch(release_url, timeout=timeout)
    workbook_url = choose_excel_workbook(_anchors(release_page, release_url))
    resource = _fetch_resource(workbook_url, timeout=timeout)
    return parse_ncpi_workbook(
        resource.body, source_url=PRODUCT_URL, download_url=workbook_url,
        release_url=release_url, retrieved_at=resource.fetched_at,
        release_date=_release_date_from_page(release_page),
    )


def _unescape_ics(value: str) -> str:
    return value.replace(r"\n", " ").replace(r"\,", ",").replace(r"\;", ";").replace(r"\\", "\\").strip()


def parse_release_calendar(ics_text: str):
    """Parse NSA's public all-day ICS feed into source-linked release events."""
    unfolded = []
    for line in ics_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.startswith((" ", "\t")) and unfolded:
            unfolded[-1] += line[1:]
        else:
            unfolded.append(line)
    events = []
    current = None
    for line in unfolded:
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT" and current is not None:
            raw_date = current.get("DTSTART", "").strip()
            match = re.match(r"^(\d{4})(\d{2})(\d{2})", raw_date)
            if match and current.get("SUMMARY"):
                events.append({
                    "date": "%s-%s-%s" % match.groups(),
                    "title": _unescape_ics(current["SUMMARY"]),
                    "description": _unescape_ics(current.get("DESCRIPTION", "")),
                    "url": _unescape_ics(current.get("URL", CALENDAR_PAGE_URL)),
                    "source": "NSA",
                })
            current = None
        elif current is not None and ":" in line:
            key, value = line.split(":", 1)
            current[key.split(";", 1)[0].upper()] = value
    return sorted(events, key=lambda event: event["date"])


def fetch_release_calendar_data(timeout: int = 15):
    resource = _fetch_resource(CALENDAR_URL, timeout=timeout, source="NSA release calendar")
    return parse_release_calendar(resource.body.decode("utf-8", errors="replace")), resource.fetched_at


def fetch_release_calendar(timeout: int = 15):
    return fetch_release_calendar_data(timeout=timeout)[0]
