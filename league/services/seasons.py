"""
Moving to a new season.

Nothing from the old season is touched or deleted: its table, fixtures,
results and stats stay exactly as they were and remain viewable from the
season switcher. We only create the next season and (optionally) copy the
clubs and their team sheets over as a starting point.
"""
from django.db import transaction
from django.db.models import Max

from ..models import RegisteredPlayer, Season, SeasonTeam


@transaction.atomic
def start_next_season(previous, copy_players=True, make_current=True):
    next_number = (Season.objects.aggregate(top=Max("number"))["top"] or previous.number) + 1

    new_season = Season.objects.create(
        number=next_number,
        is_current=make_current,  # Season.save() un-marks the old current season
        match_weekdays=previous.match_weekdays,
        kickoff_times=previous.kickoff_times,
        legs=previous.legs,
        back_to_back_legs=previous.back_to_back_legs,
        forfeit_goals=previous.forfeit_goals,
        rating_min_games=previous.rating_min_games,
    )

    previous.is_finished = True
    previous.save(update_fields=["is_finished"])

    for old_entry in previous.entries.select_related("club").prefetch_related("players"):
        new_entry = SeasonTeam.objects.create(season=new_season, club=old_entry.club)
        if copy_players:
            RegisteredPlayer.objects.bulk_create(
                [
                    RegisteredPlayer(
                        entry=new_entry,
                        psn=player.psn,
                        display_name=player.display_name,
                        position=player.position,
                        is_captain=player.is_captain,
                    )
                    for player in old_entry.players.all()
                ]
            )
    return new_season
