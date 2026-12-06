import time
import unittest
from unittest.mock import patch

from http_client import SourceError
from server import CacheResult, _CACHE, _CACHE_LOCK, _cached_result


class CacheBehaviorTests(unittest.TestCase):
    def setUp(self):
        with _CACHE_LOCK:
            _CACHE.clear()

    def tearDown(self):
        with _CACHE_LOCK:
            _CACHE.clear()

    def test_expired_source_failure_returns_last_good_data_as_stale(self):
        original = {"value": 1.7, "retrieved_at": "2026-11-30T12:00:00+00:00"}
        first = _cached_result("gdp", lambda: original, ttl_seconds=1)
        self.assertIsInstance(first, CacheResult)
        self.assertEqual(first.state, "live")
        with _CACHE_LOCK:
            created, value, retrieved_at = _CACHE["gdp"]
            _CACHE["gdp"] = (created - 10, value, retrieved_at)

        def fail():
            raise SourceError("World Bank GDP", "request failed after 3 attempts (network or timeout error)")

        stale = _cached_result("gdp", fail, ttl_seconds=1)
        self.assertEqual(stale.state, "stale")
        self.assertEqual(stale.value, original)
        self.assertEqual(stale.retrieved_at, original["retrieved_at"])
        self.assertIn("World Bank GDP", stale.error)
        self.assertNotIn("https://", stale.error)

    def test_fresh_cache_avoids_reloading(self):
        original = {"value": 1.7, "retrieved_at": "2026-11-30T12:00:00+00:00"}
        _cached_result("gdp", lambda: original, ttl_seconds=60)
        with patch("server.time.monotonic", side_effect=lambda: _CACHE["gdp"][0] + 1):
            result = _cached_result("gdp", lambda: self.fail("fresh entry must not reload"), ttl_seconds=60)
        self.assertEqual(result.value, original)
        self.assertEqual(result.state, "live")

    def test_first_failure_returns_controlled_source_unavailable_error(self):
        with self.assertRaisesRegex(RuntimeError, "source unavailable") as caught:
            _cached_result("gdp", lambda: (_ for _ in ()).throw(SourceError("World Bank GDP", "timeout")))
        self.assertIn("World Bank GDP", str(caught.exception))
        self.assertNotIn("https://", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
