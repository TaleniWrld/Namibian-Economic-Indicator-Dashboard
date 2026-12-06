import unittest

from indicator_schema import Indicator, Observation


class ObservationValidationTests(unittest.TestCase):
    def test_accepts_supported_periods_and_dimension_values(self):
        for period in ("2025", "2025-12", "2025-Q4"):
            self.assertEqual(Observation(period, 1, "%").period, period)
        self.assertEqual(Observation("2023", 36.9, "%", geography="Namibia", sex="TOTAL", area="RURAL").value, 36.9)

    def test_rejects_invalid_periods(self):
        for period in ("2025-00", "2025-13", "2025-Q5", "2025-1", "not-a-period"):
            with self.subTest(period=period), self.assertRaises(ValueError):
                Observation(period, 1, "%")

    def test_rejects_nonfinite_values_and_empty_units(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Observation("2025", value, "%")
        with self.assertRaises(ValueError):
            Observation("2025", 1, " ")

    def test_rejects_duplicate_period_dimension_pairs_but_allows_distinct_groups(self):
        duplicate = (
            Observation("2025", 1, "%", sector="Agriculture"),
            Observation("2025", 2, "%", sector="Agriculture"),
        )
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.make_indicator(duplicate)
        valid = (
            Observation("2025", 1, "%", sector="Agriculture"),
            Observation("2025", 2, "%", sector="Mining"),
        )
        self.assertEqual(len(self.make_indicator(valid).observations), 2)

    def test_rejects_non_iso_retrieval_times_and_bad_source_urls(self):
        with self.assertRaises(ValueError):
            self.make_indicator((Observation("2025", 1, "%"),), retrieved_at="yesterday")
        with self.assertRaises(ValueError):
            Indicator("x", "x", "Source", "file:///private", "%", (Observation("2025", 1, "%"),), "2025-01-01T00:00:00Z")

    @staticmethod
    def make_indicator(observations, retrieved_at="2025-01-01T00:00:00Z"):
        return Indicator(
            "test-series", "Test series", "Test source", "https://example.test/source",
            "%", observations, retrieved_at,
        )


if __name__ == "__main__":
    unittest.main()
