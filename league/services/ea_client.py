"""
Talks to EA's Pro Clubs servers.

Endpoint used (FC 27):
  https://proclubs.ea.com/api/fc/clubs/matches?platform=common-gen5&clubIds=<ID>&matchType=friendlyMatch
EA only keeps the last 10 matches of each type per club, so import soon after
the games (the same night).

EA's servers are picky about who's asking: they sometimes block requests from
cloud servers (like Vercel). If the button fails, run the import command from
your laptop, or paste the JSON from your browser in the Control room.
"""
import time
from urllib.parse import urlencode

import requests
from django.conf import settings

from .ea_parser import parse_matches

BASE_URL = "https://proclubs.ea.com/api/fc"

# Look like a normal browser visiting ea.com; EA rejects obvious bots.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.ea.com/",
    "Origin": "https://www.ea.com",
}


class EAError(Exception):
    """EA could not be reached or sent back something unusable."""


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


def _get_json(url, attempts=2):
    """GET a URL and return its JSON. Retries once, then raises EAError."""
    problem = "Unknown problem"
    for attempt in range(attempts):
        try:
            response = requests.get(url, headers=HEADERS, timeout=settings.EA_TIMEOUT_SECONDS)
            if response.status_code == 200:
                return response.json()
            problem = f"EA replied with HTTP {response.status_code}"
        except requests.RequestException as exc:
            problem = f"Could not reach EA ({exc.__class__.__name__})"
        except ValueError:
            problem = "EA sent back something that isn't JSON"
        if attempt < attempts - 1:
            time.sleep(1.5)  # short pause before trying again
    raise EAError(problem)


def fetch_club_matches(club_id, platform=None, match_types=None):
    """
    All recent matches for one club (every match type we care about),
    parsed into clean dicts and sorted oldest -> newest.
    """
    found = {}
    errors = []
    for match_type in match_types or settings.EA_MATCH_TYPES:
        try:
            payload = _get_json(matches_url(club_id, platform, match_type))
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
