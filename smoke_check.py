#!/usr/bin/env python3
"""Check local dashboard assets and its consolidated source API."""
import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ASSETS = {
    "/": "Namibia Economic Monitor",
    "/app.js": "loadDashboard",
    "/styles.css": ".topbar",
    "/dashboard-core.mjs": "buildCsv",
}


class SmokeCheckError(RuntimeError):
    pass


def _get(base_url, path, timeout, accept="*/*"):
    request = Request(base_url.rstrip("/") + path, headers={"Accept": accept})
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except HTTPError as error:
        raise SmokeCheckError("%s returned HTTP %s" % (path, error.code)) from None
    except (URLError, TimeoutError, OSError):
        raise SmokeCheckError("Could not reach %s on the local dashboard server" % path) from None


def smoke(base_url="http://127.0.0.1:8000", *, require_live=False, timeout=60):
    """Return a concise report after checking assets and /api/dashboard."""
    for path, marker in ASSETS.items():
        status, body = _get(base_url, path, timeout)
        if status != 200:
            raise SmokeCheckError("%s returned HTTP %s" % (path, status))
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            raise SmokeCheckError("%s is not UTF-8 text" % path) from None
        if marker not in text:
            raise SmokeCheckError("%s did not contain its expected application marker" % path)

    _, body = _get(base_url, "/api/dashboard", timeout, accept="application/json")
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise SmokeCheckError("/api/dashboard did not return valid JSON") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("indicators"), list) or not isinstance(payload.get("sources"), dict):
        raise SmokeCheckError("/api/dashboard returned an unexpected data contract")
    if any(not isinstance(payload.get(field), list) for field in ("errors", "events", "actual_releases")):
        raise SmokeCheckError("/api/dashboard omitted source status arrays")

    states = {"live": 0, "stale": 0, "unavailable": 0}
    for source in payload["sources"].values():
        if not isinstance(source, dict) or source.get("state") not in states:
            raise SmokeCheckError("/api/dashboard contains an invalid source state")
        states[source["state"]] += 1
    if require_live and states["live"] == 0:
        raise SmokeCheckError("No official source is live; run without --require-live for an offline contract check")

    observations = 0
    for indicator in payload["indicators"]:
        if not isinstance(indicator, dict) or not isinstance(indicator.get("observations"), list):
            raise SmokeCheckError("/api/dashboard contains an invalid indicator entry")
        observations += len(indicator["observations"])

    return {
        "assets": len(ASSETS),
        "sources": states,
        "indicators": len(payload["indicators"]),
        "observations": observations,
        "errors": len(payload["errors"]),
        "scheduled_events": len(payload["events"]),
        "actual_releases": len(payload["actual_releases"]),
        "retrieved_at": payload.get("retrieved_at"),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Smoke-check the running local Namibia Economic Monitor.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Dashboard base URL (default: http://127.0.0.1:8000)")
    parser.add_argument("--timeout", type=float, default=60, help="Per-request timeout in seconds (default: 60)")
    parser.add_argument("--require-live", action="store_true", help="Fail if no configured official source is live")
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be greater than zero")
    try:
        report = smoke(args.base_url, require_live=args.require_live, timeout=args.timeout)
    except SmokeCheckError as error:
        print("SMOKE FAIL: %s" % error)
        return 1
    sources = report["sources"]
    print("SMOKE OK: %s static assets, %s indicators, %s observations" % (report["assets"], report["indicators"], report["observations"]))
    print("Sources: %s live, %s stale, %s unavailable; %s API errors" % (sources["live"], sources["stale"], sources["unavailable"], report["errors"]))
    print("Release watch: %s scheduled events, %s actual publications; retrieved %s" % (report["scheduled_events"], report["actual_releases"], report["retrieved_at"] or "timestamp not supplied"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
