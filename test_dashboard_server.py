import json
import datetime as dt
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.request import urlopen
from unittest.mock import patch

from indicator_schema import Indicator, Observation
from server import DashboardHandler, _CACHE, _CACHE_LOCK, WINDHOEK

class DashboardApiTests(unittest.TestCase):
    def setUp(self):
        with _CACHE_LOCK:
            _CACHE.clear()

    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), DashboardHandler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%s" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.thread.join()
        cls.httpd.server_close()

    def test_live_endpoint_returns_source_period_and_retrieval_timestamp(self):
        indicator = Indicator("gdp-growth", "GDP growth", "World Bank", "https://example.test", "%", (Observation("2025", 1.7, "%"),), "2025-01-01T00:00:00+00:00")
        with patch("server.fetch_indicator", return_value=indicator):
            with urlopen(self.base + "/api/indicators/gdp-growth") as response:
                payload = json.load(response)
        self.assertEqual(payload["source"], "World Bank")
        self.assertEqual(payload["observations"][0]["period"], "2025")
        self.assertEqual(payload["retrieved_at"], "2025-01-01T00:00:00+00:00")

    def test_nsa_ncpi_endpoint_returns_both_normalized_series(self):
        annual = Indicator("ncpi-annual-inflation", "Annual CPI", "NSA", "https://nsa.test/ncpi", "%", (Observation("2026-10", 5.6, "%"),), "2026-11-30T15:00:00+00:00", download_url="https://nsa.test/data.xlsx", release_url="https://nsa.test/release")
        monthly = Indicator("ncpi-monthly-inflation", "Monthly CPI", "NSA", "https://nsa.test/ncpi", "%", (Observation("2026-10", 0.7, "%"),), "2026-11-30T15:00:00+00:00")
        with patch("server.fetch_ncpi_indicators", return_value=(annual, monthly)):
            with urlopen(self.base + "/api/indicators/ncpi") as response:
                payload = json.load(response)
        self.assertEqual([item["id"] for item in payload["indicators"]], ["ncpi-annual-inflation", "ncpi-monthly-inflation"])
        self.assertEqual(payload["indicators"][0]["observations"][0]["period"], "2026-10")
        self.assertEqual(payload["indicators"][0]["download_url"], "https://nsa.test/data.xlsx")

    def test_nsa_release_endpoint_returns_source_linked_events_and_fetch_timestamp(self):
        future_date = (dt.datetime.now(WINDHOEK).date() + dt.timedelta(days=7)).isoformat()
        events = [{"date": future_date, "title": "Consumer Price Index", "description": "Next release", "url": "https://nsa.test/calendar", "source": "NSA"}]
        fetched_at = "2026-12-01T08:00:00+00:00"
        with patch("server.fetch_release_calendar_data", return_value=(events, fetched_at)) as fetch:
            with urlopen(self.base + "/api/releases") as response:
                payload = json.load(response)
            with urlopen(self.base + "/api/releases") as response:
                cached_payload = json.load(response)
        self.assertEqual(payload["events"][0]["date"], future_date)
        self.assertEqual(payload["events"][0]["release_status"], "scheduled")
        self.assertEqual(payload["source_url"], "https://nsa.org.na/api/release-calendar/feed.ics")
        self.assertEqual(payload["retrieved_at"], fetched_at)
        self.assertEqual(payload["retrieved_at"], cached_payload["retrieved_at"])
        fetch.assert_called_once_with()

    def test_dashboard_endpoint_keeps_available_sources_and_redacts_failures(self):
        from server import CacheResult
        indicator = Indicator(
            "gdp-growth", "GDP growth", "World Bank", "https://example.test/source", "%",
            (Observation("2025", 1.7, "%"),), "2026-12-01T08:00:00+00:00",
            release_date="2026-10-01", release_url="https://example.test/release",
        )
        def result_for(key, loader):
            if key == "world-bank-gdp":
                return CacheResult(indicator, indicator.retrieved_at, "live")
            raise RuntimeError("failed at https://private.example/?token=secret")
        with patch("server._cached_result", side_effect=result_for):
            with urlopen(self.base + "/api/dashboard") as response:
                payload = json.load(response)
        self.assertEqual([item["id"] for item in payload["indicators"]], ["gdp-growth"])
        self.assertEqual(payload["sources"]["world-bank-gdp"]["state"], "live")
        self.assertEqual(payload["sources"]["nsa-trade"]["state"], "unavailable")
        self.assertTrue(payload["errors"])
        self.assertNotIn("secret", json.dumps(payload))
        self.assertNotIn("Traceback", json.dumps(payload))
        self.assertEqual(payload["actual_releases"][0]["release_status"], "published")

    def test_live_endpoint_returns_clear_error_when_source_is_unavailable(self):
        from urllib.error import HTTPError
        with patch("server.fetch_indicator", side_effect=RuntimeError("source offline")):
            with self.assertRaises(HTTPError) as error:
                urlopen(self.base + "/api/indicators/gdp-growth")
        self.assertEqual(error.exception.code, 503)
        self.assertIn("source offline", error.exception.read().decode())

if __name__ == "__main__":
    unittest.main()
