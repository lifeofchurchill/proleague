"""
Team stats for one match (the comparison bars on the match page).

EA's match data gives numbers per PLAYER (shots, passes, tackles, saves...),
so each team's totals are the sum of its players. EA does not give shots on
target, xG or possession as plain fields; FC 27 hides those in coded event
counts nobody has fully decoded yet. The raw data is saved (MatchRawData), so
they can be added here later without re-importing anything.
"""


def _pct(part, whole):
    return round(part * 100 / whole) if whole else None


def _side(lines):
    """Totals for one team's player lines."""
    total = lambda field: sum(getattr(line, field) or 0 for line in lines)  # noqa: E731
    ratings = [line.rating for line in lines if line.rating is not None]
    return {
        "shots": total("shots"),
        "passes_made": total("passes_made"),
        "pass_attempts": total("pass_attempts"),
        "tackles_made": total("tackles_made"),
        "tackle_attempts": total("tackle_attempts"),
        "saves": total("saves"),
        "red_cards": total("red_cards"),
        "avg_rating": round(sum(ratings) / len(ratings), 1) if ratings else None,
    }


def team_stats(fixture, lines):
    """
    A list of rows for the template, each:
    {"label", "home", "away", "home_share", "away_share"}
    home/away are what's printed; the shares (0-100) size the bars.
    Empty list when the match has no player stats.
    """
    if not lines:
        return []
    home = _side([line for line in lines if line.club_id == fixture.home_id])
    away = _side([line for line in lines if line.club_id == fixture.away_id])

    rows = []

    def add(label, home_value, away_value, home_text=None, away_text=None):
        h, a = home_value or 0, away_value or 0
        share = round(h * 100 / (h + a)) if (h + a) else 50
        rows.append(
            {
                "label": label,
                "home": home_text if home_text is not None else home_value,
                "away": away_text if away_text is not None else away_value,
                "home_share": share,
                "away_share": 100 - share,
            }
        )

    add("Goals", fixture.home_goals or 0, fixture.away_goals or 0)
    add("Shots", home["shots"], away["shots"])
    add("Passes completed", home["passes_made"], away["passes_made"])

    home_pass, away_pass = _pct(home["passes_made"], home["pass_attempts"]), _pct(away["passes_made"], away["pass_attempts"])
    if home_pass is not None or away_pass is not None:
        add("Pass accuracy", home_pass, away_pass, f"{home_pass or 0}%", f"{away_pass or 0}%")

    add("Tackles won", home["tackles_made"], away["tackles_made"])
    home_tk, away_tk = _pct(home["tackles_made"], home["tackle_attempts"]), _pct(away["tackles_made"], away["tackle_attempts"])
    if home_tk is not None or away_tk is not None:
        add("Tackle success", home_tk, away_tk, f"{home_tk or 0}%", f"{away_tk or 0}%")

    add("Saves", home["saves"], away["saves"])
    add("Red cards", home["red_cards"], away["red_cards"])
    if home["avg_rating"] is not None or away["avg_rating"] is not None:
        add("Average rating", home["avg_rating"], away["avg_rating"], home["avg_rating"] or "–", away["avg_rating"] or "–")
    return rows
