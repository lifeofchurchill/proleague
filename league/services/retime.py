"""
Moving kick-off times after the fixtures are drawn.

Real-world picture: when the draw runs, every fixture gets its own date and
time printed on it, copied from the season's "Kick-off times" (21:00,21:30).
After that, the season setting is only a template for the NEXT draw, so
changing it later doesn't touch fixtures that already exist. These helpers
go through the existing fixtures and move them.

Only league fixtures that haven't been played are moved. Played results,
forfeits, postponed games (they have their own new time) and cup games
(their times are set by hand) are left alone.
"""
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from league.models import Fixture


def parse_time(text):
    """'21:45' -> time(21, 45). Raises ValueError on anything else."""
    return datetime.strptime(text.strip(), "%H:%M").time()


def parse_slots(text):
    """'21:00,21:45' -> [time(21, 0), time(21, 45)]"""
    return [parse_time(part) for part in (text or "").split(",") if part.strip()]


def move_times(season, mapping, dry_run=False):
    """
    Move scheduled league fixtures of `season` by kick-off time.
    mapping = {old_time: new_time, ...}, e.g. {time(21, 30): time(21, 45)}

    Each fixture is looked at once, so a chain like 21:00->21:30 and
    21:30->22:00 can't move the same game twice.
    Returns a list of (fixture, old_local_datetime, new_local_datetime).
    """
    # Compare on hour:minute only, so seconds can never cause a miss
    wanted = {(old.hour, old.minute): new for old, new in mapping.items() if old != new}
    if not wanted:
        return []

    fixtures = (
        Fixture.objects.filter(season=season, cup__isnull=True, status=Fixture.SCHEDULED)
        .select_related("home", "away")
        .order_by("kickoff")
    )
    moves = []
    for fixture in fixtures:
        local = timezone.localtime(fixture.kickoff)  # GMT, from settings.TIME_ZONE
        new = wanted.get((local.hour, local.minute))
        if new is not None:
            moves.append((fixture, local, local.replace(hour=new.hour, minute=new.minute, second=0)))

    if not dry_run:
        with transaction.atomic():
            for fixture, _old, new_kickoff in moves:
                # .update() writes just the kick-off and skips the model's save() logic
                Fixture.objects.filter(pk=fixture.pk).update(kickoff=new_kickoff)
                fixture.kickoff = new_kickoff
    return moves


def apply_slot_change(season, old_text, new_text):
    """
    The season's "Kick-off times" changed, e.g. 21:00,21:30 -> 21:00,21:45.
    Move the drawn fixtures slot by slot: 1st old slot -> 1st new slot, and so on.
    If the number of slots changed (2 games a night -> 3), nothing is moved:
    that needs a fresh draw, not a time change.
    """
    try:
        old_slots, new_slots = parse_slots(old_text), parse_slots(new_text)
    except ValueError:
        return []
    if not old_slots or len(old_slots) != len(new_slots):
        return []
    return move_times(season, dict(zip(old_slots, new_slots)))