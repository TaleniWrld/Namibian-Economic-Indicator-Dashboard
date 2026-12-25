import unittest
from datetime import datetime

from nsa_ingest import normalize_ncpi_rows, parse_release_calendar

class NsaNormalizationTests(unittest.TestCase):
    def test_ncpi_rows_keep_monthly_and_annual_periods_and_provenance(self):
        rows = [
            (2025, None, None, None, None),
            (None, datetime(2025, 1, 1), 100, 0.4, 3.2),
            (None, "Feb", 101, -0.2, 2.9),
            (None, "An. Av", 100.5, 0.1, 3.0),
            (2026, None, None, None, None),
            (None, "Jan", 102, 0.8, 2.8),
        ]
        annual, monthly = normalize_ncpi_rows(
            rows,
            source_url="https://nsa.test/ncpi",
            download_url="https://nsa.test/ncpi.xlsx",
            release_url="https://nsa.test/release",
            retrieved_at="2026-02-01T00:00:00Z",
        )
        self.assertEqual([(o.period, o.value) for o in annual.observations], [("2025-01", 3.2), ("2025-02", 2.9), ("2026-01", 2.8)])
        self.assertEqual([(o.period, o.value) for o in monthly.observations], [("2025-01", 0.4), ("2025-02", -0.2), ("2026-01", 0.8)])
        self.assertEqual(annual.source, "NSA")
        self.assertEqual(annual.download_url, "https://nsa.test/ncpi.xlsx")
        self.assertEqual(annual.release_url, "https://nsa.test/release")
        self.assertEqual(annual.retrieved_at, "2026-02-01T00:00:00Z")

    def test_ncpi_normalizer_rejects_no_observation_rows(self):
        with self.assertRaises(ValueError):
            normalize_ncpi_rows([], source_url="s", download_url="d", release_url="r", retrieved_at="now")

    def test_release_calendar_unfolds_and_unescapes_ics_fields(self):
        ics = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261208
SUMMARY:Consumer Price Index (CPI)\\, November 2026
DESCRIPTION:Reference period: November 2026;\ncontinued text
URL:https://nsa.test/calendar
END:VEVENT
END:VCALENDAR
"""
        events = parse_release_calendar(ics)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["date"], "2026-12-08")
        self.assertEqual(events[0]["title"], "Consumer Price Index (CPI), November 2026")
        self.assertEqual(events[0]["url"], "https://nsa.test/calendar")

    def test_release_calendar_unescapes_escaped_backslash_and_sanitizes_urls(self):
        ics = (
            "BEGIN:VCALENDAR\n"
            "BEGIN:VEVENT\n"
            "DTSTART;VALUE=DATE:20261209\n"
            "SUMMARY:Path \\\\n literal\n"
            "URL:javascript:alert(1)\n"
            "END:VEVENT\n"
            "END:VCALENDAR\n"
        )
        events = parse_release_calendar(ics)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["title"], "Path \\n literal")
        self.assertEqual(events[0]["url"], "https://nsa.org.na/calendar")

if __name__ == "__main__":
    unittest.main()
