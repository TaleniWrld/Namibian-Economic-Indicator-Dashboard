"""Small bounded, retrying HTTP client for public data sources."""
from dataclasses import dataclass
from datetime import datetime, timezone
import socket
import time
from typing import Callable, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class FetchedResource:
    body: bytes
    final_url: str
    fetched_at: str


class SourceError(RuntimeError):
    """Safe source failure suitable for logs and API responses."""

    def __init__(self, source: str, message: str):
        self.source = source
        super().__init__("%s: %s" % (source, message))


def fetch_bytes(
    url: str,
    *,
    source: str,
    timeout: int = 20,
    attempts: int = 3,
    max_bytes: int = 20 * 1024 * 1024,
    opener: Optional[Callable] = None,
    sleeper: Optional[Callable[[float], None]] = None,
) -> FetchedResource:
    """Fetch a bounded response, retry transient transport/HTTP errors, and redact details."""
    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        raise ValueError("A public HTTP(S) URL is required")
    if not source or timeout <= 0 or attempts < 1 or max_bytes < 1:
        raise ValueError("Invalid source-fetch settings")

    open_url = opener or urlopen
    pause = sleeper or time.sleep
    request = Request(url, headers={"User-Agent": "NamibiaEconomicMonitor/1.0", "Accept": "*/*"})
    last_failure = "network error"
    for attempt in range(attempts):
        try:
            with open_url(request, timeout=timeout) as response:
                body = response.read(max_bytes + 1)
                if len(body) > max_bytes:
                    raise SourceError(source, "response exceeded the configured size limit")
                final_url = response.geturl() if hasattr(response, "geturl") else url
            return FetchedResource(
                body=body,
                final_url=final_url,
                fetched_at=datetime.now(timezone.utc).isoformat(),
            )
        except SourceError:
            raise
        except HTTPError as exc:
            retryable = exc.code in (408, 425, 429) or 500 <= exc.code <= 599
            last_failure = "HTTP %s" % exc.code
            if not retryable:
                raise SourceError(source, "request failed (%s)" % last_failure) from None
        except (URLError, TimeoutError, socket.timeout, ConnectionError, OSError):
            last_failure = "network or timeout error"
        if attempt + 1 < attempts:
            pause(min(0.25 * (2 ** attempt), 1.0))
    raise SourceError(source, "request failed after %s attempts (%s)" % (attempts, last_failure)) from None
