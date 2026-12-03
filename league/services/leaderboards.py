"""
Season leaderboards: Golden Boot, Assist King, top average rating, MOTM,
Golden Glove (clean sheets) and red cards. League games only; a cup's page
uses the same code with cup=... for that cup's own numbers.

Worked out live from PlayerMatchStat, so they update the moment a result is
imported. Only matches that were actually played count (forfeits don't, and
the admin can untick "stats count" on any single match).
"""
from django.db.models import Avg, Count, Max, Q, Sum
from django.db.models.functions import Lower

from ..models import Club, Fixture, PlayerMatchStat, RegisteredPlayer


def player_rows(season, cup=None):
    """
    One dict per player (per club) with their totals.
    cup=None -> league games only (the season leaderboards)
    cup=<Cup> -> that cup's games only (the cup page)
    """
    stats = PlayerMatchStat.objects.filter(
        fixture__season=season,
        fixture__status=Fixture.PLAYED,
        fixture__stats_count=True,
    )
    stats = stats.filter(fixture__cup=cup) if cup is not None else stats.filter(fixture__cup__isnull=True)
    rows = list(
        stats.annotate(key=Lower("player_name"))  # group "Striker99" and "striker99" together
        .values("club_id", "key")
        .annotate(
            name=Max("player_name"),
            games=Count("id"),
            goals=Sum("goals"),
            assists=Sum("assists"),
            avg_rating=Avg("rating"),
            motm=Count("id", filter=Q(motm=True)),
            clean_sheets=Count("id", filter=Q(clean_sheet=True)),
            red_cards=Sum("red_cards"),
            shots=Sum("shots"),
        )
        .order_by()
    )

    clubs = {club.id: club for club in Club.objects.filter(id__in={row["club_id"] for row in rows})}
    registered = {
        player.psn.lower(): player
        for player in RegisteredPlayer.objects.filter(entry__season=season).select_related("entry")
    }

    for row in rows:
        reg = registered.get(row["key"])
        row["club"] = clubs.get(row["club_id"])
        row["psn"] = row["name"]
        row["display"] = reg.name if reg else row["name"]
        row["registered"] = bool(reg and reg.entry.club_id == row["club_id"])
        row["goals"] = row["goals"] or 0
        row["assists"] = row["assists"] or 0
        row["red_cards"] = row["red_cards"] or 0
        row["shots"] = row["shots"] or 0
        row["ga"] = row["goals"] + row["assists"]
        row["avg_rating"] = round(row["avg_rating"], 2) if row["avg_rating"] is not None else None
    return rows


def season_leaderboards(season, limit=10, rows=None):
    """All the leaderboards for a season, each a list of player rows."""
    rows = player_rows(season) if rows is None else rows

    # Early in the season nobody has 3 games yet; relax the minimum so the
    # ratings board is never empty.
    most_games = max((row["games"] for row in rows), default=0)
    min_games = min(season.rating_min_games, most_games) if most_games else season.rating_min_games

    def top(sort_key, keep):
        return sorted([row for row in rows if keep(row)], key=sort_key)[:limit]

    return {
        "scorers": top(lambda r: (-r["goals"], r["games"], -r["assists"], r["display"].lower()), lambda r: r["goals"] > 0),
        "assists": top(lambda r: (-r["assists"], r["games"], -r["goals"], r["display"].lower()), lambda r: r["assists"] > 0),
        "ratings": top(
            lambda r: (-(r["avg_rating"] or 0), -r["games"], r["display"].lower()),
            lambda r: r["avg_rating"] is not None and r["games"] >= min_games,
        ),
        "motm": top(lambda r: (-r["motm"], r["games"], r["display"].lower()), lambda r: r["motm"] > 0),
        "clean_sheets": top(lambda r: (-r["clean_sheets"], r["games"], r["display"].lower()), lambda r: r["clean_sheets"] > 0),
        "ga": top(lambda r: (-r["ga"], -r["goals"], r["games"], r["display"].lower()), lambda r: r["ga"] > 0),
        "red_cards": top(lambda r: (-r["red_cards"], r["display"].lower()), lambda r: r["red_cards"] > 0),
        "rating_min_games": min_games,
    }
