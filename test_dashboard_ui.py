import unittest
from html.parser import HTMLParser
from pathlib import Path


PROJECT = Path(__file__).resolve().parent


class DashboardMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.labels = set()
        self.scripts = []
        self.styles = []
        self.roles = []
        self.has_main = False
        self.has_header = False
        self.has_footer = False
        self.has_table_caption = False
        self.has_skip_link = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.ids.add(attrs["id"])
        if tag == "label" and attrs.get("for"):
            self.labels.add(attrs["for"])
        if tag == "script" and attrs.get("src"):
            self.scripts.append(attrs["src"])
        if tag == "link" and attrs.get("rel") == "stylesheet":
            self.styles.append(attrs.get("href", ""))
        if attrs.get("role"):
            self.roles.append((attrs["role"], attrs))
        if tag == "main":
            self.has_main = True
        if tag == "header":
            self.has_header = True
        if tag == "footer":
            self.has_footer = True
        if tag == "caption":
            self.has_table_caption = True
        if tag == "a" and attrs.get("href") == "#main":
            self.has_skip_link = True


class DashboardUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (PROJECT / "index.html").read_text(encoding="utf-8")
        cls.parser = DashboardMarkup()
        cls.parser.feed(cls.html)

    def test_dashboard_uses_separate_application_and_style_files(self):
        self.assertIn("/app.js", self.parser.scripts)
        self.assertIn("/styles.css", self.parser.styles)
        self.assertTrue((PROJECT / "app.js").is_file())
        self.assertTrue((PROJECT / "styles.css").is_file())

    def test_dashboard_exposes_source_controls_and_status_regions(self):
        required_ids = {
            "serverStatus", "dataStatus", "dataErrors", "headlineCards", "chart",
            "chartIndicator", "dimensionFilter", "range", "fromYear", "toYear",
            "catalogSearch", "categoryFilter", "sourceFilter", "indicatorRows",
            "scheduledList", "publishedList", "exportScope", "csv",
            "methodologyDialog", "openMethodology", "closeDialog",
        }
        self.assertFalse(required_ids - self.parser.ids)
        self.assertIn(("status", {"id": "dataStatus", "class": "notice notice-loading", "role": "status", "aria-live": "polite"}), self.parser.roles)

    def test_dashboard_has_semantic_landmarks_and_accessible_chart(self):
        self.assertTrue(self.parser.has_main)
        self.assertTrue(self.parser.has_header)
        self.assertTrue(self.parser.has_footer)
        self.assertTrue(self.parser.has_table_caption)
        self.assertTrue(self.parser.has_skip_link)
        chart = next(attrs for role, attrs in self.parser.roles if role == "img" and attrs.get("id") == "chart")
        self.assertEqual(chart.get("aria-labelledby"), "chartTitle chartDescription")

    def test_every_dashboard_control_has_an_explicit_label(self):
        expected_controls = {
            "chartIndicator", "dimensionFilter", "range", "fromYear", "toYear",
            "catalogSearch", "categoryFilter", "sourceFilter", "exportScope",
        }
        self.assertFalse(expected_controls - self.parser.labels)

    def test_dashboard_does_not_embed_demo_values_or_inline_application_code(self):
        self.assertNotIn("<script>", self.html.lower())
        self.assertNotIn("demo data", self.html.lower())
        self.assertNotIn("sample data", self.html.lower())


if __name__ == "__main__":
    unittest.main()
