"""
Turns EA's Pro Clubs match JSON into simple, predictable Python dicts.

EA's data is messy: numbers come as strings ("3"), keys are club IDs, some
fields are missing on some matches. Everything else in the app works with the
clean shape this file returns, so if EA changes something, this is the only
file to fix.

No Django imports here, so it can be tested on its own.

Clean match shape:
{
    "match_id": "123456789",
    "timestamp": 1764968400,                  # unix seconds (UTC)
    "clubs": {"111": {"goals": 2, "name": "Kenkey Boys", "stadium": "Kenkey Arena"}, "222": {...}},
    "players": {"111": [ {player dict}, ... ], "222": [...]},
    "raw": {...EA's original match, untouched...},
}
"""


def to_int(value, default=0):
    """'3' -> 3, None -> 0, 'abc' -> 0"""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def to_float(value, default=None):
    """'7.85' -> 7.85, None -> None"""
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return default


def parse_player(ea_player_id, raw):
    """One player's line from EA -> our clean dict."""
    return {
        "ea_player_id": str(ea_player_id),
        # playername is the in-game name, i.e. the PSN / EA ID we register players with
        "name": str(raw.get("playername") or "").strip(),
        "position": str(raw.get("pos") or ""),
        "goals": to_int(raw.get("goals")),
        "assists": to_int(raw.get("assists")),
        "rating": to_float(raw.get("rating")),
        "motm": to_int(raw.get("mom")) > 0,
        "shots": to_int(raw.get("shots")),
        "passes_made": to_int(raw.get("passesmade")),
        "pass_attempts": to_int(raw.get("passattempts")),
        "tackles_made": to_int(raw.get("tacklesmade")),
        "tackle_attempts": to_int(raw.get("tackleattempts")),
        "saves": to_int(raw.get("saves")),
        "red_cards": to_int(raw.get("redcards")),
        "clean_sheet": to_int(raw.get("cleansheetsgk")) > 0,
    }


def parse_match(raw):
    """One EA match -> our clean dict."""
    clubs = {}
    for club_id, club in (raw.get("clubs") or {}).items():
        club = club or {}
        details = club.get("details") or {}
        goals = club.get("goals", club.get("score"))
        kit = details.get("customKit") or {}
        clubs[str(club_id)] = {
            "goals": to_int(goals),
            "name": str(details.get("name") or ""),
            # The club's stadium as set in game (EA keeps it with the kit settings)
            "stadium": str(kit.get("stadName") or details.get("stadName") or "").strip(),
        }

    players = {}
    for club_id, squad in (raw.get("players") or {}).items():
        rows = [parse_player(pid, p or {}) for pid, p in (squad or {}).items()]
        players[str(club_id)] = [row for row in rows if row["name"]]

    return {
        "match_id": str(raw.get("matchId") or ""),
        "timestamp": to_int(raw.get("timestamp")),
        "clubs": clubs,
        "players": players,
        "raw": raw,  # kept whole so nothing EA sends is ever lost
    }


def parse_matches(payload):
    """
    Accepts what EA sends back (a list of matches), a single match, or a
    dict wrapping a list. Returns a list of clean match dicts.
    """
    if isinstance(payload, dict):
        if "matchId" in payload:
            items = [payload]
        else:
            items = next((value for value in payload.values() if isinstance(value, list)), [])
    elif isinstance(payload, list):
        items = payload
    else:
        items = []

    return [parse_match(item) for item in items if isinstance(item, dict) and item.get("matchId")]


def involves(match, club_a, club_b):
    """True if the match was played between exactly these two EA club IDs."""
    return set(match["clubs"].keys()) == {str(club_a), str(club_b)}
