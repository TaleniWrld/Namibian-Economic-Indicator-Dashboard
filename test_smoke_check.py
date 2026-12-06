import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from server import DashboardHandler
from smoke_check import SmokeCheckError, smoke


class SmokeCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), DashboardHandler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.thread.join()
        cls.httpd.server_close()

    @staticmethod
    def payload(source_state="live"):
        return {
            "indicators": [{
                "id": "gdp-growth", "name": "GDP growth", "observations": [{"period": "2025", "value": 1.7}],
            }],
            "sources": {"world-bank-gdp": {"state": source_state}},
            "errors": [], "events": [], "actual_releases": [],
            "retrieved_at": "2026-12-01T10:00:00+02:00",
        }

    def test_smoke_checks_static_assets_and_reports_live_source_coverage(self):
        with patch("server._dashboard_payload", return_value=self.payload()):
            report = smoke(self.base)
        self.assertEqual(report["indicators"], 1)
        self.assertEqual(report["sources"]["live"], 1)
        self.assertEqual(report["observations"], 1)
        self.assertEqual(report["assets"], 4)

    def test_require_live_fails_when_all_sources_are_unavailable(self):
        with patch("server._dashboard_payload", return_value=self.payload("unavailable")):
            with self.assertRaises(SmokeCheckError):
                smoke(self.base, require_live=True)


if __name__ == "__main__":
    unittest.main()
