"""Fetch and normalize Namibia GDP growth from the World Bank v2 API."""
import json

from http_client import fetch_bytes
from indicator_schema import normalize_world_bank

URL = "https://api.worldbank.org/v2/country/NAM/indicator/NY.GDP.MKTP.KD.ZG?format=json&per_page=100"


def fetch_indicator(timeout: int = 20):
    resource = fetch_bytes(URL, source="World Bank GDP", timeout=timeout)
    try:
        payload = json.loads(resource.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("World Bank API returned invalid JSON") from None
    return normalize_world_bank(payload, retrieved_at=resource.fetched_at)


if __name__ == "__main__":
    indicator = fetch_indicator()
    print(json.dumps(indicator.to_dict(), indent=2, allow_nan=False))
