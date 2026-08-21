"""
Shared HTTP helper.

One place for timeouts, retries and error handling, so no upstream
outage can take the poller down with it. Every failure returns None
rather than raising: a missing Sofascore response should cost one
detection, not the whole loop.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

import requests

log = logging.getLogger(__name__)

# Credentials travel as query parameters, and requests embeds the full URL
# in its exception messages — so an ordinary connection failure will print
# the API key straight into the log unless it is scrubbed first.
_SECRET_IN_URL = re.compile(
    r"((?:api[_-]?key|apikey|token|secret|password)=)[^&\s'\"\)]+",
    re.IGNORECASE,
)


def scrub(text: object) -> str:
    """Mask credentials in anything about to be logged."""
    return _SECRET_IN_URL.sub(r"\1<REDACTED>", str(text))

DEFAULT_TIMEOUT = 12.0
DEFAULT_RETRIES = 2


class HttpClient:
    """A thin requests wrapper. Injectable, so tests never touch a socket."""

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        retries: int = DEFAULT_RETRIES,
        session: requests.Session | None = None,
        user_agent: str = "OddsSmart/1.0 (+https://www.placeoddssmartly.com)",
    ) -> None:
        self.timeout = timeout
        self.retries = retries
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", user_agent)

    def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any | None:
        """GET and decode JSON, or None if it could not be had."""
        last_error: str | None = None

        for attempt in range(self.retries + 1):
            try:
                response = self.session.get(
                    url, params=params, headers=headers, timeout=self.timeout
                )
            except requests.RequestException as exc:
                last_error = scrub(f"{type(exc).__name__}: {exc}")
            else:
                if response.status_code == 200:
                    try:
                        return response.json()
                    except ValueError:
                        last_error = "response was not JSON"
                        break  # a bad body will not improve on retry
                elif response.status_code == 429:
                    # Rate limited: back off rather than hammering.
                    wait = float(response.headers.get("Retry-After", 2 ** attempt))
                    log.warning("Rate limited by %s, waiting %.0fs", scrub(url), wait)
                    time.sleep(min(wait, 30.0))
                    continue
                elif 400 <= response.status_code < 500:
                    # Our fault; retrying will not help.
                    log.warning("GET %s returned %s", scrub(url), response.status_code)
                    return None
                else:
                    last_error = f"HTTP {response.status_code}"

            if attempt < self.retries:
                time.sleep(0.5 * (2 ** attempt))

        log.warning("GET %s failed: %s", scrub(url), scrub(last_error))
        return None

    def post_json(
        self,
        url: str,
        payload: dict[str, Any],
        *,
        headers: dict[str, str] | None = None,
    ) -> Any | None:
        try:
            response = self.session.post(
                url, json=payload, headers=headers, timeout=self.timeout
            )
        except requests.RequestException as exc:
            log.warning("POST %s failed: %s", scrub(url), scrub(exc))
            return None
        if response.status_code != 200:
            log.warning("POST %s returned %s: %s", scrub(url), response.status_code,
                        scrub(response.text[:200]))
            return None
        try:
            return response.json()
        except ValueError:
            return None
