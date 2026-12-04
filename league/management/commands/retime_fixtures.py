"""
Move fixtures that are already drawn to a new kick-off time.

    python manage.py retime_fixtures 21:30 21:45 --dry-run   # show what would move
    python manage.py retime_fixtures 21:30 21:45             # move them
    python manage.py retime_fixtures 21:30 21:45 --season 7  # a season other than the current one

Moves every scheduled league fixture at 21:30 to 21:45 on the same day.
Played games, forfeits, postponed games and cup games are left alone.
It also updates the season's "Kick-off times" setting so future draws match.

Run it from your laptop: your .env points at the live (Neon) database, so the
change shows on the site straight away. No redeploy needed for this part.
"""
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from league.models import Season
from league.services.retime import move_times, parse_time


class Command(BaseCommand):
    help = "Move drawn league fixtures from one kick-off time to another (e.g. 21:30 -> 21:45)."

    def add_arguments(self, parser):
        parser.add_argument("old", help="Current kick-off time, 24h, e.g. 21:30")
        parser.add_argument("new", help="New kick-off time, 24h, e.g. 21:45")
        parser.add_argument("--season", type=int, help="Season number (default: the current season)")
        parser.add_argument("--dry-run", action="store_true", help="Only list the fixtures, change nothing")

    def handle(self, *args, **options):
        try:
            old, new = parse_time(options["old"]), parse_time(options["new"])
        except ValueError:
            raise CommandError("Use 24h times like 21:30 and 21:45.")

        if options["season"]:
            season = Season.objects.filter(number=options["season"]).first()
        else:
            season = Season.objects.filter(is_current=True).first()
        if not season:
            raise CommandError("Season not found. Pass --season <number>.")

        dry = options["dry_run"]
        moves = move_times(season, {old: new}, dry_run=dry)

        verb = "Would move" if dry else "Moved"
        for fixture, before, after in moves:
            self.stdout.write(
                f"  {before:%a %d %b}  {before:%H:%M} -> {after:%H:%M}   {fixture.home} vs {fixture.away}"
            )
        self.stdout.write(self.style.SUCCESS(f"{verb} {len(moves)} fixture(s) in {season}."))

        # Keep the season setting in step so a future redraw uses the new time.
        # .update() skips the signal, which would otherwise try the same move again.
        if not dry:
            slots = [part.strip() for part in season.kickoff_times.split(",") if part.strip()]
            fixed = [options["new"].strip() if part == options["old"].strip() else part for part in slots]
            if fixed != slots:
                Season.objects.filter(pk=season.pk).update(kickoff_times=",".join(fixed))
                self.stdout.write(f"Season kick-off times are now {','.join(fixed)}.")