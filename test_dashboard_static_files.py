import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from server import DashboardHandler


class DashboardStaticFileTests(unittest.TestCase):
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

    def test_dashboard_assets_are_served_from_the_local_app(self):
        for path, expected in (
            ("/", "Namibia Economic Monitor"),
            ("/app.js", "loadDashboard"),
            ("/styles.css", ".topbar"),
            ("/dashboard-core.mjs", "buildCsv"),
        ):
            with self.subTest(path=path):
                try:
                    with urlopen(self.base + path) as response:
                        body = response.read().decode("utf-8")
                        status = response.status
                except HTTPError as error:
                    status = error.code
                    body = error.read().decode("utf-8")
                self.assertEqual(status, 200, path)
                self.assertIn(expected, body, path)

    def test_head_requests_enforce_static_allowlist(self):
        for path in ("/", "/app.js", "/styles.css", "/dashboard-core.mjs"):
            with self.subTest(allowed=path):
                with urlopen(Request(self.base + path, method="HEAD")) as response:
                    self.assertEqual(response.status, 200)
        for path in ("/server.py", "/.git/config", "/README.md"):
            with self.subTest(blocked=path):
                with self.assertRaises(HTTPError) as caught:
                    urlopen(Request(self.base + path, method="HEAD"))
                self.assertEqual(caught.exception.code, 404)

    def test_invalid_host_header_is_rejected(self):
        for method in ("GET", "HEAD"):
            with self.subTest(method=method):
                req = Request(self.base + "/", method=method, headers={"Host": "evil.example:8000"})
                with self.assertRaises(HTTPError) as caught:
                    urlopen(req)
                self.assertEqual(caught.exception.code, 403)


if __name__ == "__main__":
    unittest.main()
