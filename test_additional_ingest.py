from io import BytesIO
import unittest
from openpyxl import Workbook

from additional_ingest import (
    normalize_sdg_unemployment,
    parse_repo_rate_workbook,
    parse_sector_gdp_workbook,
    parse_trade_workbook,
    parse_zonal_ncpi_workbook,
    choose_quarterly_gdp_workbook,
    choose_repo_workbook,
    choose_zonal_annex,
)

SOURCE = "https://nsa.test/source"
DOWNLOAD = "https://nsa.test/data.xlsx"
RELEASE = "https://nsa.test/release"
RETRIEVED = "2026-12-01T00:00:00Z"


def workbook_bytes(builder):
    workbook = Workbook()
    builder(workbook)
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()


class AdditionalOfficialIngestTests(unittest.TestCase):
    def test_zonal_cpi_parser_discovers_zone_groups_and_uses_yoy_mom_columns(self):
        def build(workbook):
            sheet = workbook.active
            sheet.title = "Zone annex"
            sheet.append(["ANNEX I"])
            sheet.append(["Table 1: Zonal CPIs: All items index, monthly and annual percentage changes"])
            sheet.append([None, None, "ZONE 1", None, None, "ZONE 2", None, None, "ZONE 3"])
            sheet.append(["Period", None, "Index", "m-o-m", "y-o-y", "Index", "m-o-m", "y-o-y", "Index", "m-o-m", "y-o-y"])
            sheet.append([2026, "Oct", 100, 0.4, 3.2, 110, 0.5, 4.3, 120, 0.6, 5.4])

        annual, monthly = parse_zonal_ncpi_workbook(
            workbook_bytes(build), source_url=SOURCE, download_url=DOWNLOAD,
            release_url=RELEASE, retrieved_at=RETRIEVED,
        )
        self.assertEqual(annual.reference_period, "2026-10")
        self.assertEqual([(o.zone, o.value, o.period) for o in annual.observations], [
            ("Zone 1", 3.2, "2026-10"), ("Zone 2", 4.3, "2026-10"), ("Zone 3", 5.4, "2026-10"),
        ])
        self.assertEqual(monthly.observations[1].value, 0.5)
        self.assertEqual(annual.download_url, DOWNLOAD)

    def test_zonal_cpi_rejects_duplicate_periods_and_nonfinite_values(self):
        def build(workbook, duplicate=False, invalid=False):
            sheet = workbook.active
            sheet.append(["Table 1: Zonal CPI"])
            sheet.append([None, None, "ZONE 1", None, None])
            sheet.append(["Period", None, "Index", "m-o-m", "y-o-y"])
            sheet.append([2026, "Oct", 100, float("nan") if invalid else 0.4, 3.2])
            if duplicate:
                sheet.append([None, "Oct", 101, 0.5, 3.3])

        for options in ({"duplicate": True}, {"invalid": True}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                parse_zonal_ncpi_workbook(
                    workbook_bytes(lambda wb: build(wb, **options)), source_url=SOURCE,
                    download_url=DOWNLOAD, release_url=RELEASE, retrieved_at=RETRIEVED,
                )

    def test_trade_parser_keeps_published_balance_and_flags_explicit_revisions(self):
        def build(workbook):
            trade = workbook.active
            trade.title = "Monthly balance"
            trade.append(["Table 9: Imports/Exports/Trade bal (N$ m) September 2026"])
            trade.append(["Year", "Period", "Exports", "Imports", "Imports (-)", "Trade bal"])
            trade.append([2026, "Aug", 100, 120, -120, -20])
            trade.append([None, "Sep", 110, 130, -130, -20])
            revision = workbook.create_sheet("Tab 1 August 2026 revisions")
            revision.append(["Table 1: August 2026 Revisions by Value (N$ m)"])
            revision.append(["Flow", "As reported in August 2026 Bulletin", "As reported in September 2026 Bulletin", "Difference (N$ m)"])
            revision.append(["Total Exports", 90, 100, 10])
            revision.append(["Total Imports", 130, 120, -10])
            revision.append(["Trade balance", -40, -20, 20])

        exports, imports, balance = parse_trade_workbook(
            workbook_bytes(build), source_url=SOURCE, download_url=DOWNLOAD,
            release_url=RELEASE, retrieved_at=RETRIEVED, release_date="2026-11-11",
        )
        self.assertEqual(balance.observations[-1].period, "2026-09")
        self.assertEqual(balance.observations[-1].value, -20)
        revised = next(o for o in balance.observations if o.period == "2026-08")
        self.assertEqual(revised.source_status, "revised")
        self.assertIn("previous -40", revised.revision)
        self.assertIn("revised -20", revised.revision)
        self.assertEqual(exports.observations[-1].unit, "N$ million")
        self.assertEqual(exports.release_date, "2026-11-11")

    def test_trade_parser_rejects_missing_trade_balance_schema(self):
        def build(workbook):
            sheet = workbook.active
            sheet.title = "Wrong table"
            sheet.append(["Table 9 (N$ m)"])
            sheet.append(["Year", "Period", "Exports", "Imports"])
            sheet.append([2026, "Sep", 1, 2])

        with self.assertRaisesRegex(ValueError, "balance"):
            parse_trade_workbook(
                workbook_bytes(build), source_url=SOURCE, download_url=DOWNLOAD,
                release_url=RELEASE, retrieved_at=RETRIEVED,
            )

    def test_sector_and_expenditure_shares_are_kept_as_distinct_dimensions(self):
        def build(workbook):
            first = workbook.active
            first.title = "Sector table A"
            first.append(["Gross domestic product by activity"])
            first.append(["Current prices – Percentage share to GDP"])
            first.append(["Year", "Quarter", "Agriculture and forestry"])
            first.append([2025, 1, 5.2])
            second = workbook.create_sheet("Sector table B")
            second.append(["Gross domestic product by activity"])
            second.append(["Current prices – Percentage share to GDP - continue"])
            second.append(["Year", "Quarter", "Mining and quarrying"])
            second.append([2025, 1, 6.3])
            expenditure = workbook.create_sheet("Expenditure shares")
            expenditure.append(["Gross domestic product by expenditure"])
            expenditure.append(["Current prices – Percentage share to GDP"])
            expenditure.append(["Year", "Quarter", "Private Final Consumption Expenditure", "Exports of goods and services", "Gross Domestic Product"])
            expenditure.append([2025, 1, 55, 32, 100])

        sector, expenditure = parse_sector_gdp_workbook(
            workbook_bytes(build), source_url=SOURCE, download_url=DOWNLOAD,
            release_url=RELEASE, retrieved_at=RETRIEVED,
        )
        self.assertEqual({o.sector for o in sector.observations}, {"Agriculture and forestry", "Mining and quarrying"})
        self.assertEqual({o.period for o in sector.observations}, {"2025-Q1"})
        self.assertEqual({o.component for o in expenditure.observations}, {
            "Private Final Consumption Expenditure", "Exports of goods and services",
        })
        self.assertEqual(expenditure.unit, "% of GDP")

    def test_bon_repo_parser_checks_monthly_schema_and_values(self):
        def build(workbook):
            sheet = workbook.active
            sheet.title = "Rates"
            sheet.append([None, "Bank of Namibia Repo rate as at month-end"])
            sheet.append(["Month", "Percent per annum"])
            sheet.append(["2026M10", 6.75])
            sheet.append(["2026M11", 7.0])

        result = parse_repo_rate_workbook(
            workbook_bytes(build), source_url="https://bon.test/history", download_url=DOWNLOAD,
            retrieved_at=RETRIEVED,
        )
        self.assertEqual([(o.period, o.value) for o in result.observations], [("2026-10", 6.75), ("2026-11", 7.0)])
        self.assertEqual(result.unit, "% per annum")

    def test_sdg_api_normalizer_requires_non_synthetic_official_payload(self):
        payload = {
            "indicator": "8.5.2", "containsSyntheticData": False,
            "figures": [
                {"indicatorCode": "8.5.2", "unit": "%", "year": 2023, "region": "NA", "regionName": "Namibia (national)", "sex": "TOTAL", "area": "TOTAL", "ageGroup": "ALL", "value": 36.9, "source": "2023 PHC Labour Force Report, p. 38", "approvedOn": "2026-11-17", "synthetic": False},
                {"indicatorCode": "8.5.2", "unit": "%", "year": 2023, "region": "NA", "regionName": "Namibia (national)", "sex": "TOTAL", "area": "URBAN", "ageGroup": "ALL", "value": 37.1, "source": "2023 PHC Labour Force Report, p. 38", "approvedOn": "2026-11-17", "synthetic": False},
            ],
        }
        result = normalize_sdg_unemployment(payload, retrieved_at=RETRIEVED)
        self.assertEqual(len(result.observations), 2)
        self.assertEqual(result.observations[0].geography_code, "NA")
        self.assertEqual(result.observations[0].approved_on, "2026-11-17")
        self.assertEqual(result.observations[0].source_note, "2023 PHC Labour Force Report, p. 38")
        payload["containsSyntheticData"] = True
        with self.assertRaisesRegex(ValueError, "synthetic"):
            normalize_sdg_unemployment(payload, retrieved_at=RETRIEVED)
    def test_source_link_selectors_pick_named_latest_attachments(self):
        zone_links = [
            ("https://nsa.test/cms-media/ZONAL-CPIs-2026-Annex-1.xlsx", "XLSX , ZONAL CPIs 2026 Annex"),
            ("https://nsa.test/cms-media/ZONAL-CPIs-2026-Annex89.xlsx", "XLSX , ZONAL CPIs 2026-Annex[89]"),
            ("https://nsa.test/cms-media/ZONAL-CPIs-2025-Annex.xlsx", "XLSX , ZONAL CPIs 2025 Annex"),
        ]
        self.assertEqual(choose_zonal_annex(zone_links), zone_links[0][0])
        gdp_links = [
            ("https://nsa.test/Quarter_4_2025_GDP_Tables.xlsx", "Q4 2025"),
            ("https://nsa.test/Quarter_2_2026_GDP_Tables.xlsx", "Latest quarter"),
        ]
        self.assertEqual(choose_quarterly_gdp_workbook(gdp_links), gdp_links[1][0])
        repo_links = [
            ("https://www.bon.com.na/getattachment/Repo-Rate-History/Graph.pdf.aspx", "Download"),
            ("https://www.bon.com.na/getattachment/Repo-rate-history/Repo-History.xlsx.aspx", "Download"),
        ]
        self.assertEqual(choose_repo_workbook(repo_links), repo_links[1][0])

    def test_sector_share_parser_carries_forward_merged_year_cells(self):
        def build(workbook):
            first = workbook.active
            first.append(["Gross domestic product by activity"])
            first.append(["Current prices – Percentage share to GDP"])
            first.append(["Year", "Quarter", "Agriculture and forestry"])
            first.append([2025, 1, 5.2])
            first.append([None, 2, 6.4])
            second = workbook.create_sheet("Sector table B")
            second.append(["Gross domestic product by activity"])
            second.append(["Current prices – Percentage share to GDP - continue"])
            second.append(["Year", "Quarter", "Mining and quarrying"])
            second.append([2025, 1, 6.3])
            expenditure = workbook.create_sheet("Expenditure shares")
            expenditure.append(["Gross domestic product by expenditure"])
            expenditure.append(["Current prices – Percentage share to GDP"])
            expenditure.append(["Year", "Quarter", "Private Final Consumption Expenditure", "Exports of goods and services"])
            expenditure.append([2025, 1, 55, 32])

        sector, _expenditure = parse_sector_gdp_workbook(
            workbook_bytes(build), source_url=SOURCE, download_url=DOWNLOAD,
            release_url=RELEASE, retrieved_at=RETRIEVED,
        )
        self.assertIn(("2025-Q2", "Agriculture and forestry", 6.4), {(o.period, o.sector, o.value) for o in sector.observations})


if __name__ == "__main__":
    unittest.main()
