import json
import unittest
from unittest.mock import patch

from http_client import FetchedResource, SourceError
from ingest import URL, fetch_indicator


class WorldBankTransportTests(unittest.TestCase):
    def test_fetch_indicator_preserves_source_fetch_timestamp_and_api_link(self):
        payload = [{"page": 1}, [{"date": "2025", "value": 1.7, "obs_status": ""}]]
        fetched = FetchedResource(json.dumps(payload).encode("utf-8"), URL, "2026-12-01T00:00:00+00:00")
        with patch("ingest.fetch_bytes", return_value=fetched) as request:
            indicator = fetch_indicator(timeout=7)
        request.assert_called_once_with(URL, source="World Bank GDP", timeout=7)
        self.assertEqual(indicator.observations[-1].period, "2025")
        self.assertEqual(indicator.retrieved_at, fetched.fetched_at)
        self.assertEqual(indicator.download_url, URL)

    def test_transport_failure_is_a_safe_source_error(self):
        with patch("ingest.fetch_bytes", side_effect=SourceError("World Bank GDP", "request failed after 3 attempts (network or timeout error)")):
            with self.assertRaisesRegex(SourceError, "World Bank GDP") as caught:
                fetch_indicator()
        self.assertNotIn("https://", str(caught.exception))

    def test_invalid_json_returns_clear_normalization_error(self):
        fetched = FetchedResource(b"<html>not json</html>", URL, "2026-12-01T00:00:00+00:00")
        with patch("ingest.fetch_bytes", return_value=fetched):
            with self.assertRaisesRegex(ValueError, "invalid JSON"):
                fetch_indicator()


if __name__ == "__main__":
    unittest.main()
