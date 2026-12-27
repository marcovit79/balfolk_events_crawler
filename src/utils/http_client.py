"""Shared HTTP session helpers for scrapers."""

from __future__ import annotations

import requests

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0"
)


def create_session(user_agent: str = DEFAULT_USER_AGENT) -> requests.Session:
    """Create a configured requests.Session with a standard desktop User-Agent."""
    session = requests.Session()
    session.headers.update({"User-Agent": user_agent})
    return session
