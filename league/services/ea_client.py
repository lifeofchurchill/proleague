"""
Talks to EA's Pro Clubs servers.

Endpoint used (FC 27):
  https://proclubs.ea.com/api/fc/clubs/matches?platform=common-gen5&clubIds=<ID>&matchType=friendlyMatch
EA only keeps the last 10 matches of each type per club, so import soon after
the games (the same night).

Why curl_cffi?
EA's servers turn away anything that doesn't look like a real browser. They
don't only read the User-Agent header; they also look at the "fingerprint" of
the secure (TLS) connection itself. Python's normal `requests` library has a
fingerprint EA recognises as a script, so it gets HTTP 403. curl_cffi connects
with exactly the same fingerprint as Chrome, so EA treats it like a browser.
If curl_cffi isn't installed we fall back to plain `requests`.

Test from any computer with:  python manage.py ea_check <EA club ID>
"""
import os
import time
from urllib.parse import urlencode

import requests
from django.conf import settings

from .ea_parser import parse_matches

try:
    from curl_cffi import requests as browser_requests  # connects like a real Chrome browser
except ImportError:  # not installed: use plain requests instead
    browser_requests = None

BASE_URL = "https://proclubs.ea.com/api/fc"

# Which browser curl_cffi imitates. "chrome" works for most people; the
# ea_check command tries others and tells you if a different one works better.
DEFAULT_IMPERSONATE = os.environ.get("EA_IMPERSONATE", "chrome")

# Headers a browser sends when ea.com's own pages ask for this data.
# With curl_cffi we leave out the User-Agent: curl_cffi sets one that matches
# the browser it imitates (a mismatch would give us away).
BROWSER_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.ea.com/",
    "Origin": "https://www.ea.com",
}
# Plain `requests` has to pretend with headers only.
PLAIN_HEADERS = {
    **BROWSER_HEADERS,
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


class EAError(Exception):
    """EA could not be reached or sent back something unusable."""


def client_name(impersonate=None):
    """Human-readable name of the HTTP client in use (for messages)."""
    if browser_requests is None:
        return "requests (curl_cffi not installed)"
    return f"curl_cffi as {impersonate or DEFAULT_IMPERSONATE}"


def matches_url(club_id, platform=None, match_type="friendlyMatch", count=10):
    """URL of a club's recent matches (also handy to open in a browser)."""
    query = {
        "platform": platform or settings.EA_DEFAULT_PLATFORM,
        "clubIds": club_id,
        "matchType": match_type,
        "maxResultCount": count,
    }
    return f"{BASE_URL}/clubs/matches?{urlencode(query)}"


def search_url(club_name, platform=None):
    """URL that searches EA for a club by name (to find its EA club ID)."""
    query = {"platform": platform or settings.EA_DEFAULT_PLATFORM, "clubName": club_name}
    return f"{BASE_URL}/allTimeLeaderboard/search?{urlencode(query)}"


def _http_get(url, impersonate=None):
    """One GET request, browser-style when curl_cffi is available."""
    if browser_requests is not None:
        return browser_requests.get(
            url,
            headers=BROWSER_HEADERS,
            timeout=settings.EA_TIMEOUT_SECONDS,
            impersonate=impersonate or DEFAULT_IMPERSONATE,
        )
    return requests.get(url, headers=PLAIN_HEADERS, timeout=settings.EA_TIMEOUT_SECONDS)


def _get_json(url, attempts=2, impersonate=None):
    """GET a URL and return its JSON. Retries once, then raises EAError."""
    problem = "Unknown problem"
    for attempt in range(attempts):
        try:
            response = _http_get(url, impersonate)
        except Exception as exc:  # network trouble (each library has its own error types)
            problem = f"Could not reach EA ({exc.__class__.__name__})"
        else:
            if response.status_code == 200:
                try:
                    return response.json()
                except ValueError:
                    problem = "EA sent back something that isn't JSON"
            else:
                problem = f"EA replied with HTTP {response.status_code}"
        if attempt < attempts - 1:
            time.sleep(1.5)  # short pause before trying again
    raise EAError(problem)


def fetch_club_matches(club_id, platform=None, match_types=None, impersonate=None):
    """
    All recent matches for one club (every match type we care about),
    parsed into clean dicts and sorted oldest -> newest.
    """
    found = {}
    errors = []
    for match_type in match_types or settings.EA_MATCH_TYPES:
        try:
            payload = _get_json(matches_url(club_id, platform, match_type), impersonate=impersonate)
        except EAError as exc:
            errors.append(f"{match_type}: {exc}")
            continue
        for match in parse_matches(payload):
            found[match["match_id"]] = match  # dict removes duplicates

    if not found and errors:
        raise EAError("; ".join(errors))
    return sorted(found.values(), key=lambda m: m["timestamp"])


def search_clubs(club_name, platform=None):
    """Search EA for clubs by name -> [{"club_id", "name", "platform"}]."""
    data = _get_json(search_url(club_name, platform))
    results = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        info = item.get("clubInfo") or {}
        club_id = item.get("clubId") or info.get("clubId")
        if not club_id:
            continue
        results.append(
            {
                "club_id": str(club_id),
                "name": item.get("clubName") or info.get("name") or "?",
                "platform": item.get("platform") or platform or settings.EA_DEFAULT_PLATFORM,
            }
        )
    return results