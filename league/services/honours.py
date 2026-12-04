"""
A club's honours: every trophy it has won, worked out from results.

Nothing is typed in by hand. The site looks at:
  - League titles: every FINISHED season where the club ended top of the table.
  - Cup wins: every cup whose Final the club won (penalties count).
So the moment a final is imported, or a season is marked finished, the trophy
appears on the club's page, and it stays there in every later season.
"""
from django.db.models import Q
from django.urls import reverse

from ..models import Cup, Fixture, SeasonTeam
from .standings import season_table


def club_honours(club):
    """
    [{"title": "League champions", "season": <Season>, "url": "...", "kind": "league"}, ...]
    Newest season first; in a season, the league title before cups.
    """
    honours = []

    # League titles: finished seasons the club finished top of
    for entry in SeasonTeam.objects.filter(club=club, season__is_finished=True).select_related("season"):
        rows = season_table(entry.season)
        if rows and rows[0]["played"] and rows[0]["club_id"] == club.id:
            honours.append(
                {
                    "title": "League champions",
                    "season": entry.season,
                    "url": reverse("league:season_table", args=[entry.season.number]),
                    "kind": "league",
                }
            )

    # Cup wins: cups whose final this club played; Cup.winner() decides who won
    cup_ids = (
        Fixture.objects.filter(cup__isnull=False, stage__iexact="final", status__in=Fixture.RESULT_STATUSES)
        .filter(Q(home=club) | Q(away=club))
        .values_list("cup_id", flat=True)
        .distinct()
    )
    for cup in Cup.objects.filter(id__in=list(cup_ids)).select_related("season"):
        winner = cup.winner()
        if winner is not None and winner.id == club.id:
            honours.append({"title": cup.name, "season": cup.season, "url": cup.get_absolute_url(), "kind": "cup"})

    honours.sort(key=lambda h: (-h["season"].number, h["kind"] != "league", h["title"].lower()))
    return honours