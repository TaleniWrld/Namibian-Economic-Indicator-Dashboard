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

    def test_failed_source_is_negatively_cached_before_retrying(self):
        calls = 0

        def fail():
            nonlocal calls
            calls += 1
            raise SourceError("World Bank GDP", "timeout")

        with patch("server.time.monotonic", return_value=100.0):
            with self.assertRaisesRegex(RuntimeError, "source unavailable"):
                _cached_result("gdp", fail, failure_ttl_seconds=60)
        with patch("server.time.monotonic", return_value=120.0):
            with self.assertRaisesRegex(RuntimeError, "source unavailable"):
                _cached_result("gdp", fail, failure_ttl_seconds=60)
        self.assertEqual(calls, 1)
        with patch("server.time.monotonic", return_value=161.0):
            with self.assertRaisesRegex(RuntimeError, "source unavailable"):
                _cached_result("gdp", fail, failure_ttl_seconds=60)
        self.assertEqual(calls, 2)

    def test_stale_failure_is_negatively_cached_before_retrying(self):
        original = {"value": 1.7, "retrieved_at": "2026-11-30T12:00:00+00:00"}
        with patch("server.time.monotonic", return_value=100.0):
            _cached_result("gdp", lambda: original, ttl_seconds=10)
        calls = 0

        def fail():
            nonlocal calls
            calls += 1
            raise SourceError("World Bank GDP", "timeout")

        with patch("server.time.monotonic", return_value=200.0):
            stale = _cached_result("gdp", fail, ttl_seconds=10, failure_ttl_seconds=60)
        self.assertEqual(stale.state, "stale")
        with patch("server.time.monotonic", return_value=220.0):
            stale_again = _cached_result("gdp", fail, ttl_seconds=10, failure_ttl_seconds=60)
        self.assertEqual(stale_again.state, "stale")
        self.assertEqual(stale_again.value, original)
        self.assertEqual(calls, 1)


if __name__ == "__main__":
    unittest.main()
