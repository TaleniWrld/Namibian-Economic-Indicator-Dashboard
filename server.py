"""Local HTTP server for normalized, source-traceable dashboard data."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from additional_ingest import (
    fetch_repo_rate_indicator,
    fetch_sector_gdp_indicators,
    fetch_trade_indicators,
    fetch_unemployment_indicator,
    fetch_zonal_ncpi_indicators,
)
from http_client import SourceError
from ingest import fetch_indicator
from nsa_ingest import fetch_ncpi_indicators, fetch_release_calendar_data

ROOT = Path(__file__).resolve().parent
_CACHE = {}
_CACHE_LOCK = threading.Lock()
_KEY_LOCKS = {}
CACHE_TTL_SECONDS = 900
WINDHOEK = ZoneInfo("Africa/Windhoek")
SOURCE_LOADERS = (
    ("world-bank-gdp", fetch_indicator),
    ("nsa-ncpi", fetch_ncpi_indicators),
    ("nsa-zonal-cpi", fetch_zonal_ncpi_indicators),
    ("nsa-trade", fetch_trade_indicators),
    ("nsa-quarterly-gdp", fetch_sector_gdp_indicators),
    ("bon-repo-rate", fetch_repo_rate_indicator),
    ("nsa-sdg-unemployment", fetch_unemployment_indicator),
    ("nsa-release-calendar", fetch_release_calendar_data),
)
SOURCE_LABELS = {
    "world-bank-gdp": "World Bank GDP",
    "nsa-ncpi": "NSA CPI",
    "nsa-zonal-cpi": "NSA zonal CPI",
    "nsa-trade": "NSA trade",
    "nsa-quarterly-gdp": "NSA quarterly GDP",
    "bon-repo-rate": "Bank of Namibia repo rate",
    "nsa-sdg-unemployment": "NSA SDG unemployment",
    "nsa-release-calendar": "NSA release calendar",
}


@dataclass(frozen=True)
class CacheResult:
    value: object
    retrieved_at: str
    state: str
    error: str = None


def _source_retrieved_at(value):
    if isinstance(value, tuple) and len(value) == 2 and isinstance(value[1], str):
        try:
            datetime.fromisoformat(value[1].replace("Z", "+00:00"))
            return value[1]
        except ValueError:
            pass
    values = value if isinstance(value, (list, tuple)) else (value,)
    for item in values:
        timestamp = item.get("retrieved_at") if isinstance(item, dict) else getattr(item, "retrieved_at", None)
        if isinstance(timestamp, str):
            try:
                datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                return timestamp
            except ValueError:
                continue
    return datetime.now(WINDHOEK).isoformat()


def _safe_error_message(source, error):
    if isinstance(error, SourceError):
        message = str(error)
    elif isinstance(error, (ValueError, RuntimeError)):
        message = str(error).strip()
    else:
        message = "%s request failed or returned invalid data" % source
    if not message or len(message) > 300 or "\n" in message or re.search(r"https?://|password=|token=|authorization", message, re.I):
        return "%s request failed or returned invalid data" % source
    return message


def _cached_result(key, loader, *, ttl_seconds=CACHE_TTL_SECONDS):
    now = time.monotonic()
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry and now - entry[0] < ttl_seconds:
            return CacheResult(entry[1], entry[2], "live")
        key_lock = _KEY_LOCKS.setdefault(key, threading.Lock())
    with key_lock:
        now = time.monotonic()
        with _CACHE_LOCK:
            entry = _CACHE.get(key)
            if entry and now - entry[0] < ttl_seconds:
                return CacheResult(entry[1], entry[2], "live")
        try:
            value = loader()
        except Exception as error:
            label = SOURCE_LABELS.get(key, key)
            message = _safe_error_message(label, error)
            if entry:
                return CacheResult(entry[1], entry[2], "stale", message)
            raise RuntimeError("%s source unavailable: %s" % (label, message)) from None
        retrieved_at = _source_retrieved_at(value)
        with _CACHE_LOCK:
            _CACHE[key] = (time.monotonic(), value, retrieved_at)
        return CacheResult(value, retrieved_at, "live")


def _cached(key, loader, *, include_retrieved_at=False):
    result = _cached_result(key, loader)
    return (result.value, result.retrieved_at) if include_retrieved_at else result.value


def _indicator_values(value):
    if isinstance(value, tuple):
        return value
    return (value,)


def _dashboard_payload():
    def load(item):
        key, loader = item
        try:
            return key, _cached_result(key, loader)
        except Exception as error:
            label = SOURCE_LABELS.get(key, key)
            return key, CacheResult(
                None, datetime.now(WINDHOEK).isoformat(), "unavailable",
                _safe_error_message(label, error),
            )

    results = {}
    with ThreadPoolExecutor(max_workers=len(SOURCE_LOADERS)) as executor:
        for key, result in executor.map(load, SOURCE_LOADERS):
            results[key] = result

    indicators = []
    sources = {}
    errors = []
    events = []
    for key, result in results.items():
        state = {"state": result.state, "retrieved_at": result.retrieved_at, "error": result.error}
        sources[key] = state
        if result.error:
            errors.append({"source": key, "message": result.error})
        if key == "nsa-release-calendar":
            if result.value is not None:
                calendar_events, _source_retrieved_at = result.value
                today = datetime.now(WINDHOEK).date().isoformat()
                events = [dict(event, release_status="scheduled") for event in calendar_events if event.get("date", "") >= today]
            continue
        if result.value is None:
            continue
        for indicator in _indicator_values(result.value):
            item = indicator.to_dict()
            item["source_state"] = result.state
            item["source_error"] = result.error
            indicators.append(item)

    actual_releases = []
    seen = set()
    for indicator in indicators:
        if not indicator.get("release_date"):
            continue
        key = (indicator.get("source"), indicator.get("release_date"), indicator.get("release_url"))
        if key in seen:
            continue
        seen.add(key)
        actual_releases.append({
            "source": indicator["source"], "date": indicator["release_date"],
            "period": indicator.get("reference_period"), "title": indicator["name"],
            "url": indicator.get("release_url"), "release_status": "published",
        })
    return {
        "indicators": indicators,
        "sources": sources,
        "errors": errors,
        "events": events,
        "actual_releases": sorted(actual_releases, key=lambda item: (item["date"], item["source"]), reverse=True),
        "retrieved_at": datetime.now(WINDHOEK).isoformat(),
        "calendar_source_url": "https://nsa.org.na/api/release-calendar/feed.ics",
    }


class DashboardHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        try:
            if path == "/api/dashboard":
                self._send_json(200, _dashboard_payload())
                return
            if path == "/api/indicators/gdp-growth":
                result = _cached_result("world-bank-gdp", fetch_indicator)
                payload = result.value.to_dict()
                payload["source_state"] = result.state
                payload["source_error"] = result.error
                self._send_json(200, payload)
                return
            if path == "/api/indicators/ncpi":
                result = _cached_result("nsa-ncpi", fetch_ncpi_indicators)
                self._send_json(200, {"indicators": [item.to_dict() for item in _indicator_values(result.value)], "source_state": result.state, "source_error": result.error})
                return
            if path == "/api/releases":
                result = _cached_result("nsa-release-calendar", fetch_release_calendar_data)
                events, _ = result.value
                today = datetime.now(WINDHOEK).date().isoformat()
                upcoming = [dict(event, release_status="scheduled") for event in events if event.get("date", "") >= today]
                self._send_json(200, {
                    "events": upcoming,
                    "retrieved_at": result.retrieved_at,
                    "source_url": "https://nsa.org.na/api/release-calendar/feed.ics",
                    "source_state": result.state,
                    "source_error": result.error,
                })
                return
        except (RuntimeError, ValueError) as error:
            status = 503 if isinstance(error, RuntimeError) else 502
            self._send_json(status, {"error": _safe_error_message("Data service", error)})
            return
        except Exception:
            # Avoid returning a Python traceback or internal paths to browser clients.
            self.log_error("Unhandled request failure for %s (%s)", path, type(sys.exc_info()[1]).__name__)
            self._send_json(500, {"error": "Data service failed; check the server log."})
            return
        if path in ("/", "/index.html", "/app.js", "/dashboard-core.mjs", "/styles.css"):
            super().do_GET()
            return
        if path.startswith("/api/"):
            self._send_json(404, {"error": "Unknown API endpoint"})
            return
        self._send_json(404, {"error": "Not found"})

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _send_json(self, status, payload):
        body = json.dumps(payload, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Run the Namibia Economic Monitor locally.")
    parser.add_argument("--host", default=os.environ.get("HOST") or "127.0.0.1", help="Bind address (default: 127.0.0.1; prefer loopback).")
    parser.add_argument("--port", default=os.environ.get("PORT") or "8000", help="TCP port (default: 8000).")
    args = parser.parse_args(argv)
    try:
        args.port = int(args.port)
    except (TypeError, ValueError):
        parser.error("--port (or PORT) must be an integer between 1 and 65535")
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    return args


def main(argv=None):
    if importlib.util.find_spec("openpyxl") is None:
        print("Missing dependency: openpyxl. Run ./setup.sh, then ./run.sh (both use the project .venv).", file=sys.stderr)
        raise SystemExit(2)
    args = _parse_args(argv)
    try:
        server = ThreadingHTTPServer((args.host, args.port), DashboardHandler)
    except OSError as error:
        print("Could not bind the dashboard server to %s:%s (%s)." % (args.host, args.port, error), file=sys.stderr)
        raise SystemExit(2) from None
    print("Namibia Economic Monitor: http://%s:%s (Python %s)" % (args.host, server.server_address[1], sys.executable))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Namibia Economic Monitor.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
