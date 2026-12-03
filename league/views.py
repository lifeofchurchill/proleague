"""
Public pages (no login needed): home, table, fixtures, stats, cups, club,
match, seasons and search.

Every page works for any season:  /season/7/table/  /season/8/table/ ...
The short URLs (/table/, /fixtures/, /stats/, /cups/) show the current season.

League vs cups: league games have no `cup`. The table and the Player stats
page only ever use league games; each cup has its own page and numbers.
"""
from datetime import timedelta
from itertools import groupby

from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from .models import Club, Cup, Fixture, IntegrityIssue, RegisteredPlayer, Season, SeasonTeam
from .services.leaderboards import player_rows, season_leaderboards
from .services.match_stats import team_stats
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


def group_days(fixtures):
    """
    Fixtures -> days -> kick-off slots, so a busy day reads as
    "21:00 · Round 1" (9 games) then "21:30 · Round 2" (9 games)
    instead of one long clogged list.

    [{"date": date, "count": 18, "slots": [{"time": "21:00", "label": "Round 1",
      "is_cup": False, "fixtures": [...]}, ...]}, ...]
    """
    ordered = sorted(fixtures, key=lambda f: (f.kickoff, f.cup_id or 0, f.id))
    days = []
    for day, day_items in groupby(ordered, key=lambda f: timezone.localtime(f.kickoff).date()):
        slots = []
        slot_key = lambda f: (timezone.localtime(f.kickoff).strftime("%H:%M"), f.cup_id)  # noqa: E731
        for (time_text, cup_id), slot_items in groupby(day_items, key=slot_key):
            slot_items = list(slot_items)
            if cup_id:
                label = slot_items[0].competition_label  # e.g. "Super Cup · Final"
            else:
                rounds = sorted({f.round_number for f in slot_items})
                label = "Round " + ", ".join(str(r) for r in rounds)
            slots.append({"time": time_text, "label": label, "is_cup": bool(cup_id), "fixtures": slot_items})
        days.append({"date": day, "slots": slots, "count": sum(len(s["fixtures"]) for s in slots)})
    return days


def cup_summaries(season):
    """Each cup with its winner (if decided) and next game, for menus and side panels."""
    items = []
    for cup in season.cups.all():
        next_game = cup.fixtures.filter(status=Fixture.SCHEDULED).select_related("home", "away").order_by("kickoff").first()
        items.append({"cup": cup, "winner": cup.winner(), "next": next_game})
    return items


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
def home(request, number=None):
    season = get_season(number)
    if season is None:
        return no_season(request)

    fixtures = season.fixtures.select_related("home", "away", "cup")

    # Next match day (league AND cup games): every scheduled game on that date
    next_days = []
    first_upcoming = fixtures.filter(status=Fixture.SCHEDULED).order_by("kickoff").first()
    if first_upcoming:
        next_day = timezone.localtime(first_upcoming.kickoff).date()
        next_days = group_days(
            [f for f in fixtures.filter(status=Fixture.SCHEDULED) if timezone.localtime(f.kickoff).date() == next_day]
        )

    # Latest results: every result from the most recent match day
    last_days = []
    last_result = fixtures.filter(status__in=Fixture.RESULT_STATUSES).order_by("-kickoff").first()
    if last_result:
        last_day = timezone.localtime(last_result.kickoff).date()
        last_days = group_days(
            [f for f in fixtures.filter(status__in=Fixture.RESULT_STATUSES) if timezone.localtime(f.kickoff).date() == last_day]
        )

    # Progress bar: league games only
    league = fixtures.filter(cup__isnull=True)
    total = league.exclude(status=Fixture.VOID).count()
    played = league.filter(status__in=Fixture.RESULT_STATUSES).count()
    table = season_table(season)

    return render(
        request,
        "league/home.html",
        {
            "season": season,
            "nav": "home",
            "table": table,
            "leader": table[0] if table and table[0]["played"] else None,
            "next_days": next_days,
            "last_days": last_days,
            "cups": cup_summaries(season),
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

    qs = season.fixtures.select_related("home", "away", "cup").order_by("kickoff", "id")

    # Optional filters: ?club=<id> and ?comp=league or ?comp=<cup id>
    clubs = [entry.club for entry in season.entries.select_related("club")]
    selected_club = None
    club_param = request.GET.get("club", "")
    if club_param.isdigit():
        selected_club = next((club for club in clubs if club.id == int(club_param)), None)
        if selected_club:
            qs = qs.filter(Q(home=selected_club) | Q(away=selected_club))

    cups = list(season.cups.all())
    comp = request.GET.get("comp", "")
    if comp == "league":
        qs = qs.filter(cup__isnull=True)
    elif comp.isdigit():
        qs = qs.filter(cup_id=int(comp))

    days = group_days(list(qs))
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
            "cups": cups,
            "comp": comp,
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
    """League player stats (cup games are on each cup's page)."""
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


def cups(request, number=None):
    """Every cup in the season."""
    season = get_season(number)
    if season is None:
        return no_season(request)
    return render(request, "league/cups.html", {"season": season, "nav": "cups", "cups": cup_summaries(season)})


def cup(request, number, cup_id):
    """One cup: its games by day and its own player stats."""
    season = get_season(number)
    cup_obj = get_object_or_404(Cup, pk=cup_id, season=season)
    games = list(cup_obj.fixtures.select_related("home", "away", "cup").order_by("kickoff", "id"))
    rows = player_rows(season, cup=cup_obj)
    return render(
        request,
        "league/cup.html",
        {
            "season": season,
            "nav": "cups",
            "cup": cup_obj,
            "winner": cup_obj.winner(),
            "days": group_days(games),
            "boards": season_leaderboards(season, limit=5, rows=rows),
            "live": is_live(season),
        },
    )


def club(request, number, club_id):
    season = get_season(number)
    club_obj = get_object_or_404(Club, pk=club_id)
    entry = get_object_or_404(SeasonTeam.objects.select_related("club"), season=season, club=club_obj)

    # League stats for this club's players, keyed by lower-case PSN
    stats_by_name = {row["key"]: row for row in player_rows(season) if row["club_id"] == club_obj.id}
    squad = []
    for player in entry.players.all():
        squad.append({"player": player, "stats": stats_by_name.get(player.psn.lower())})
    squad.sort(key=lambda s: (-(s["stats"]["goals"] if s["stats"] else -1), s["player"].psn.lower()))

    club_fixtures = list(
        season.fixtures.filter(Q(home=club_obj) | Q(away=club_obj))
        .select_related("home", "away", "cup")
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
    fixture = get_object_or_404(Fixture.objects.select_related("home", "away", "season", "forfeited_by", "cup"), pk=pk)
    lines = list(fixture.player_stats.all())
    home_lines = sorted([l for l in lines if l.club_id == fixture.home_id], key=lambda l: -(l.rating or 0))  # noqa: E741
    away_lines = sorted([l for l in lines if l.club_id == fixture.away_id], key=lambda l: -(l.rating or 0))  # noqa: E741
    under_review = fixture.integrity_issues.filter(status=IntegrityIssue.OPEN).exists()

    return render(
        request,
        "league/match.html",
        {
            "season": fixture.season,
            "nav": "cups" if fixture.cup_id else "fixtures",
            "fixture": fixture,
            "home_lines": home_lines,
            "away_lines": away_lines,
            "team_stats": team_stats(fixture, lines),
            "under_review": under_review,
        },
    )


def seasons(request):
    items = []
    for season in Season.objects.all():
        table_rows = season_table(season)
        leader = table_rows[0] if table_rows and table_rows[0]["played"] else None
        league = season.fixtures.filter(cup__isnull=True)
        total = league.exclude(status=Fixture.VOID).count()
        played = league.filter(status__in=Fixture.RESULT_STATUSES).count()
        cup_winners = [{"cup": c, "winner": c.winner()} for c in season.cups.all()]
        items.append(
            {
                "season": season,
                "leader": leader,
                "played": played,
                "total": total,
                "clubs": len(table_rows),
                "cups": cup_winners,
            }
        )
    return render(request, "league/seasons.html", {"items": items, "nav": "seasons", "season": Season.current()})


def search(request):
    """Search clubs (name, short name, stadium), cups and registered players."""
    query = request.GET.get("q", "").strip()
    season = Season.current()
    clubs, cup_results, players = [], [], []

    if len(query) >= 2:
        for club_obj in Club.objects.filter(
            Q(name__icontains=query) | Q(short_name__icontains=query) | Q(stadium__icontains=query)
        )[:20]:
            # Link to the club's page in the current season, else its latest season
            entry = (
                SeasonTeam.objects.filter(club=club_obj)
                .select_related("season")
                .order_by("-season__is_current", "-season__number")
                .first()
            )
            clubs.append({"club": club_obj, "season": entry.season if entry else None})

        cup_results = list(Cup.objects.filter(name__icontains=query).select_related("season")[:20])

        if season:
            players = list(
                RegisteredPlayer.objects.filter(
                    Q(psn__icontains=query) | Q(display_name__icontains=query), entry__season=season
                ).select_related("entry__club", "entry__season")[:30]
            )

    return render(
        request,
        "league/search.html",
        {
            "season": season,
            "nav": "search",
            "q": query,
            "clubs": clubs,
            "cups_found": cup_results,
            "players": players,
            "searched": len(query) >= 2,
        },
    )
