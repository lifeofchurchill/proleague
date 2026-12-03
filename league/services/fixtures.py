"""
Draws the season's fixtures and saves them.
The maths (who plays who, which slot) is in roundrobin.py.
"""
import random

from django.db import transaction
from django.utils import timezone

from ..models import Fixture
from .roundrobin import build_slots, round_robin


class FixtureError(Exception):
    """The fixtures can't be drawn (not enough teams, results already in, ...)."""


@transaction.atomic
def generate_fixtures(season, start_date=None, shuffle=True, replace=False):
    """
    Draw every fixture for `season`. Returns (fixtures_created, rounds).

    shuffle=True  -> random draw, different every time you click
    replace=True  -> delete the fixtures already drawn first
                     (only allowed while no result has been entered)
    """
    # Only league fixtures are drawn here; cup games are added by hand and never touched
    league = season.fixtures.filter(cup__isnull=True)
    if league.filter(status__in=Fixture.RESULT_STATUSES).exists():
        raise FixtureError("League results are already in for this season, so the fixtures can't be redrawn.")
    if league.exists() and not replace:
        raise FixtureError("Fixtures are already drawn. Tick 'Replace' to redraw them.")

    club_ids = list(season.entries.values_list("club_id", flat=True))
    if len(club_ids) < 2:
        raise FixtureError("Add at least two clubs to the season first.")

    if shuffle:
        random.shuffle(club_ids)

    rounds = round_robin(club_ids, legs=season.legs, back_to_back=season.back_to_back_legs)

    start = start_date or season.start_date or timezone.localdate()
    try:
        slots = build_slots(start, season.weekday_list(), season.kickoff_time_list(), len(rounds))
    except ValueError as exc:
        raise FixtureError(f"Check the season's match days / kick-off times: {exc}")

    league.delete()

    new_fixtures = []
    for round_number, (pairs, slot) in enumerate(zip(rounds, slots), start=1):
        kickoff = timezone.make_aware(slot)  # GMT (Africa/Accra), from settings.TIME_ZONE
        for home_id, away_id in pairs:
            new_fixtures.append(
                Fixture(season=season, round_number=round_number, kickoff=kickoff, home_id=home_id, away_id=away_id)
            )
    Fixture.objects.bulk_create(new_fixtures)

    if season.start_date != start:
        season.start_date = start
        season.save(update_fields=["start_date"])

    return len(new_fixtures), len(rounds)
