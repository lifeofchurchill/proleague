"""
Public pages (no login needed): home, table, fixtures, stats, club, match, seasons.

Every page works for any season:  /season/7/table/  /season/8/table/ ...
The short URLs (/table/, /fixtures/, /stats/) always show the current season.
"""
from datetime import timedelta
from itertools import groupby

from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from .models import Club, Fixture, IntegrityIssue, Season, SeasonTeam
from .services.leaderboards import player_rows, season_leaderboards
from .services.standings import season_table


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def get_season(number=None):
    """Season by number, or the current season when no number is given."""
    if number is None:
        return Season.current()
    return get_object_or_404(Season, number=number)


def no_season(request):
    return render(request, "league/no_season.html")


def is_live(season):
    """True while games are (probably) being played: pages then auto-refresh."""
    now = timezone.now()
    return season.fixtures.filter(
        status=Fixture.SCHEDULED,
        kickoff__lte=now + timedelta(minutes=15),
        kickoff__gte=now - timedelta(hours=3),
    ).exists()


def group_by_day(fixtures):
    """[fixture, ...] -> [{"date": date, "fixtures": [...]}, ...] (GMT dates)."""
    days = []
    for day, items in groupby(fixtures, key=lambda f: timezone.localtime(f.kickoff).date()):
        days.append({"date": day, "fixtures": list(items)})
    return days


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
def home(request, number=None):
    season = get_season(number)
    if season is None:
        return no_season(request)

    fixtures = season.fixtures.select_related("home", "away")

    # Next match day: every scheduled game on the date of the next kick-off
    next_day, next_fixtures = None, []
    first_upcoming = fixtures.filter(status=Fixture.SCHEDULED).order_by("kickoff").first()
    if first_upcoming:
        next_day = timezone.localtime(first_upcoming.kickoff).date()
        next_fixtures = [
            f
            for f in fixtures.filter(status=Fixture.SCHEDULED).order_by("kickoff", "id")
            if timezone.localtime(f.kickoff).date() == next_day
        ]

    # Latest results: every result from the most recent match day
    last_day, latest_results = None, []
    last_result = fixtures.filter(status__in=Fixture.RESULT_STATUSES).order_by("-kickoff").first()
    if last_result:
        last_day = timezone.localtime(last_result.kickoff).date()
        latest_results = [
            f
            for f in fixtures.filter(status__in=Fixture.RESULT_STATUSES).order_by("kickoff", "id")
            if timezone.localtime(f.kickoff).date() == last_day
        ]

    total = fixtures.exclude(status=Fixture.VOID).count()
    played = fixtures.filter(status__in=Fixture.RESULT_STATUSES).count()
    table = season_table(season)

    return render(
        request,
        "league/home.html",
        {
            "season": season,
            "nav": "home",
            "table": table,
            "leader": table[0] if table and table[0]["played"] else None,
            "next_day": next_day,
            "next_fixtures": next_fixtures,
            "last_day": last_day,
            "latest_results": latest_results,
            "boards": season_leaderboards(season, limit=5),
            "played": played,
            "total": total,
            "progress": int(played * 100 / total) if total else 0,
            "live": is_live(season),
        },
    )


def table(request, number=None):
    season = get_season(number)
    if season is None:
        return no_season(request)
    return render(
        request,
        "league/table.html",
        {"season": season, "nav": "table", "table": season_table(season), "live": is_live(season)},
    )


def fixtures(request, number=None):
    season = get_season(number)
    if season is None:
        return no_season(request)

    qs = season.fixtures.select_related("home", "away").order_by("kickoff", "id")

    # Optional filter: ?club=<id> shows one club's games only
    clubs = [entry.club for entry in season.entries.select_related("club")]
    selected_club = None
    club_param = request.GET.get("club", "")
    if club_param.isdigit():
        selected_club = next((club for club in clubs if club.id == int(club_param)), None)
        if selected_club:
            qs = qs.filter(Q(home=selected_club) | Q(away=selected_club))

    days = group_by_day(qs)
    today = timezone.localdate()
    next_index = next((i for i, day in enumerate(days) if day["date"] >= today), None)

    return render(
        request,
        "league/fixtures.html",
        {
            "season": season,
            "nav": "fixtures",
            "days": days,
            "next_index": next_index,
            "clubs": clubs,
            "selected_club": selected_club,
            "live": is_live(season),
        },
    )


SORT_OPTIONS = {
    "goals": ("Goals", lambda r: (-r["goals"], r["games"])),
    "assists": ("Assists", lambda r: (-r["assists"], r["games"])),
    "ga": ("G+A", lambda r: (-r["ga"], r["games"])),
    "rating": ("Avg rating", lambda r: (-(r["avg_rating"] or 0), -r["games"])),
    "motm": ("MOTM", lambda r: (-r["motm"], r["games"])),
    "games": ("Games", lambda r: (-r["games"], -r["goals"])),
}


def stats(request, number=None):
    season = get_season(number)
    if season is None:
        return no_season(request)

    rows = player_rows(season)
    sort = request.GET.get("sort", "goals")
    if sort not in SORT_OPTIONS:
        sort = "goals"
    all_players = sorted(rows, key=SORT_OPTIONS[sort][1])

    return render(
        request,
        "league/stats.html",
        {
            "season": season,
            "nav": "stats",
            "boards": season_leaderboards(season, limit=10, rows=rows),
            "all_players": all_players,
            "sort": sort,
            "sort_options": [(key, label) for key, (label, _) in SORT_OPTIONS.items()],
            "live": is_live(season),
        },
    )


def club(request, number, club_id):
    season = get_season(number)
    club_obj = get_object_or_404(Club, pk=club_id)
    entry = get_object_or_404(SeasonTeam.objects.select_related("club"), season=season, club=club_obj)

    # Season stats for this club's players, keyed by lower-case PSN
    stats_by_name = {row["key"]: row for row in player_rows(season) if row["club_id"] == club_obj.id}
    squad = []
    for player in entry.players.all():
        squad.append({"player": player, "stats": stats_by_name.get(player.psn.lower())})
    squad.sort(key=lambda s: (-(s["stats"]["goals"] if s["stats"] else -1), s["player"].psn.lower()))

    club_fixtures = list(
        season.fixtures.filter(Q(home=club_obj) | Q(away=club_obj))
        .select_related("home", "away")
        .order_by("kickoff", "id")
    )
    for fixture in club_fixtures:
        fixture.outcome = fixture.result_for(club_obj.id)  # W / D / L for the badge

    table_rows = season_table(season)
    row = next((r for r in table_rows if r["club_id"] == club_obj.id), None)

    return render(
        request,
        "league/club.html",
        {
            "season": season,
            "nav": "table",
            "club": club_obj,
            "entry": entry,
            "squad": squad,
            "fixtures_list": club_fixtures,
            "row": row,
        },
    )


def match_detail(request, pk):
    fixture = get_object_or_404(Fixture.objects.select_related("home", "away", "season", "forfeited_by"), pk=pk)
    lines = list(fixture.player_stats.all())
    home_lines = sorted([l for l in lines if l.club_id == fixture.home_id], key=lambda l: -(l.rating or 0))
    away_lines = sorted([l for l in lines if l.club_id == fixture.away_id], key=lambda l: -(l.rating or 0))
    under_review = fixture.integrity_issues.filter(status=IntegrityIssue.OPEN).exists()

    return render(
        request,
        "league/match.html",
        {
            "season": fixture.season,
            "nav": "fixtures",
            "fixture": fixture,
            "home_lines": home_lines,
            "away_lines": away_lines,
            "under_review": under_review,
        },
    )


def seasons(request):
    items = []
    for season in Season.objects.all():
        table_rows = season_table(season)
        leader = table_rows[0] if table_rows and table_rows[0]["played"] else None
        total = season.fixtures.exclude(status=Fixture.VOID).count()
        played = season.fixtures.filter(status__in=Fixture.RESULT_STATUSES).count()
        items.append({"season": season, "leader": leader, "played": played, "total": total, "clubs": len(table_rows)})
    return render(request, "league/seasons.html", {"items": items, "nav": "seasons", "season": Season.current()})
