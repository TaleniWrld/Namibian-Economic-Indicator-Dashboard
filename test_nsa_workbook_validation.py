from io import BytesIO
import unittest
from openpyxl import Workbook

from nsa_ingest import (
    choose_excel_workbook,
    choose_latest_release,
    normalize_ncpi_rows,
    parse_ncpi_workbook,
)


class NsaWorkbookValidationTests(unittest.TestCase):
    def test_discovers_ncpi_sheet_and_columns_from_headers_not_sheet_position(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "CPI Data"
        sheet.append(["Table 1: CPI all-items index and inflation rates"])
        sheet.append(["Annual inflation rate", "Year", "Month", "Index", "Monthly inflation rate"])
        sheet.append([3.2, 2025, "Jan", 100, 0.4])
        sheet.append([3.0, None, "Feb", 101, 0.2])
        stream = BytesIO()
        workbook.save(stream)

        annual, monthly = parse_ncpi_workbook(
            stream.getvalue(),
            source_url="https://nsa.test/ncpi",
            download_url="https://nsa.test/cpi.xlsx",
            release_url="https://nsa.test/release",
            retrieved_at="2026-12-01T00:00:00Z",
        )

        self.assertEqual([(item.period, item.value) for item in annual.observations], [("2025-01", 3.2), ("2025-02", 3.0)])
        self.assertEqual([(item.period, item.value) for item in monthly.observations], [("2025-01", 0.4), ("2025-02", 0.2)])
        self.assertEqual(annual.download_url, "https://nsa.test/cpi.xlsx")

    def test_rejects_an_ncpi_table_without_recognized_inflation_columns(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "CPI"
        sheet.append(["Table 1 CPI index"])
        sheet.append(["Year", "Month", "Index", "Change"])
        stream = BytesIO()
        workbook.save(stream)
        with self.assertRaisesRegex(ValueError, "header"):
            parse_ncpi_workbook(
                stream.getvalue(), source_url="https://nsa.test/ncpi",
                download_url="https://nsa.test/data.xlsx", release_url="https://nsa.test/release",
                retrieved_at="2026-12-01T00:00:00Z",
            )

    def test_ncpi_normalizer_rejects_duplicate_periods_and_nonfinite_values(self):
        common = dict(source_url="https://nsa.test/ncpi", download_url="https://nsa.test/data.xlsx", release_url="https://nsa.test/release", retrieved_at="2026-12-01T00:00:00Z")
        rows = [(2025, None, None, None, None), (None, "Jan", 100, 0.4, 3.2), (None, "Jan", 101, 0.5, 3.3)]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            normalize_ncpi_rows(rows, **common)
        rows = [(2025, None, None, None, None), (None, "Jan", 100, float("nan"), 3.2)]
        with self.assertRaisesRegex(ValueError, "finite"):
            normalize_ncpi_rows(rows, **common)

    def test_latest_release_uses_observation_month_and_year_not_link_order(self):
        links = [
            ("https://nsa.test/statistics/product/ncpi/releases/ncpi-september-2026", "September 2026"),
            ("https://nsa.test/statistics/product/ncpi/releases/ncpi-november-2025", "November 2025"),
            ("https://nsa.test/statistics/product/ncpi/releases/ncpi-october-2026", "October 2026"),
        ]
        self.assertEqual(choose_latest_release(links, "ncpi"), links[2][0])

    def test_excel_tables_link_is_selected_over_an_unrelated_first_xlsx(self):
        links = [
            ("https://nsa.test/appendix.xlsx", "Annex data workbook"),
            ("https://nsa.test/full-tables.xlsx", "Excel Tables"),
        ]
        self.assertEqual(choose_excel_workbook(links), links[1][0])


if __name__ == "__main__":
    unittest.main()
