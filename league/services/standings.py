"""
Builds a season's league table from its results (see table_math.py for the maths).
"""
from ..models import Fixture
from .table_math import compute_table


def season_table(season):
    """
    One row per club, sorted. Each row is a dict with: position, club, played,
    won, drawn, lost, gf, ga, gd, points, deduction, form.
    """
    entries = list(season.entries.select_related("club"))
    clubs = {entry.club_id: entry.club for entry in entries}
    deductions = {entry.club_id: entry.points_deduction for entry in entries if entry.points_deduction}

    results = list(
        season.fixtures.filter(
            cup__isnull=True,  # league games only: cup games never touch the table
            status__in=Fixture.RESULT_STATUSES,
            home_goals__isnull=False,
            away_goals__isnull=False,
        )
        .order_by("kickoff", "id")
        .values_list("home_id", "away_id", "home_goals", "away_goals")
    )

    rows = compute_table(
        list(clubs.keys()),
        results,
        deductions=deductions,
        names={club_id: club.name for club_id, club in clubs.items()},
    )
    for row in rows:
        row["club"] = clubs[row["club_id"]]
    return rows
