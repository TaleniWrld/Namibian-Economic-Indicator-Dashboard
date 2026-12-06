import socket
import unittest
from urllib.error import HTTPError

from http_client import SourceError, fetch_bytes


class Response:
    def __init__(self, body, url="https://example.test/final"):
        self.body = body
        self.url = url

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit=-1):
        return self.body[:limit] if limit >= 0 else self.body

    def geturl(self):
        return self.url


class FetchBytesTests(unittest.TestCase):
    def test_retries_transient_http_status_then_returns_body_and_final_url(self):
        calls = []
        sleeps = []

        def opener(request, timeout):
            calls.append((request, timeout))
            if len(calls) == 1:
                raise HTTPError(request.full_url, 503, "busy", {}, None)
            return Response(b"ok")

        result = fetch_bytes("https://example.test/data", source="Example", opener=opener, sleeper=sleeps.append)

        self.assertEqual(result.body, b"ok")
        self.assertEqual(result.final_url, "https://example.test/final")
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(sleeps), 1)
        self.assertEqual(calls[0][1], 20)

    def test_does_not_retry_permanent_http_errors_or_expose_url_or_body(self):
        calls = []
        secret_url = "https://user:password@example.test/data?token=private"

        def opener(request, timeout):
            calls.append(request)
            raise HTTPError(request.full_url, 404, "not found", {}, None)

        with self.assertRaises(SourceError) as caught:
            fetch_bytes(secret_url, source="Example", opener=opener, sleeper=lambda _: None)

        self.assertEqual(len(calls), 1)
        self.assertIn("Example", str(caught.exception))
        self.assertNotIn("password", str(caught.exception))
        self.assertNotIn("private", str(caught.exception))
        self.assertNotIn(secret_url, str(caught.exception))

    def test_reports_timeout_after_bounded_retries_without_transport_details(self):
        calls = []

        def opener(request, timeout):
            calls.append(request)
            raise socket.timeout("private endpoint details")

        with self.assertRaises(SourceError) as caught:
            fetch_bytes("https://example.test/data", source="Example", attempts=2, opener=opener, sleeper=lambda _: None)

        self.assertEqual(len(calls), 2)
        self.assertIn("Example", str(caught.exception))
        self.assertNotIn("private endpoint details", str(caught.exception))

    def test_rejects_oversized_response(self):
        with self.assertRaises(SourceError):
            fetch_bytes(
                "https://example.test/data",
                source="Example",
                max_bytes=3,
                opener=lambda request, timeout: Response(b"1234"),
                sleeper=lambda _: None,
            )


if __name__ == "__main__":
    unittest.main()
