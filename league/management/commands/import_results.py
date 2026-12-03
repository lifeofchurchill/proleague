"""
python manage.py import_results

Pulls the latest results from EA for every fixture that is waiting for one.
Run it after each game (or after both games of the night).

Examples:
  python manage.py import_results                     # current season, all pending games
  python manage.py import_results --season 7
  python manage.py import_results --fixture 42         # one fixture (ignores the time window)
  python manage.py import_results --fixture 42 --match 7712345678   # force a specific EA match
"""
from django.core.management.base import BaseCommand, CommandError

from league.models import Fixture, Season
from league.services import importer
from league.services.ea_client import EAError, fetch_club_matches


class Command(BaseCommand):
    help = "Import match results and player stats from EA for fixtures waiting for a result."

    def add_arguments(self, parser):
        parser.add_argument("--season", type=int, help="Season number (default: current season)")
        parser.add_argument("--fixture", type=int, help="Only this fixture ID (see the URL of its match page)")
        parser.add_argument("--match", help="EA match ID to use for --fixture")

    def handle(self, *args, **options):
        if options["fixture"]:
            return self.import_one(options["fixture"], options.get("match"))

        season = None
        if options["season"]:
            season = Season.objects.filter(number=options["season"]).first()
            if season is None:
                raise CommandError(f"There is no Season {options['season']}.")
        else:
            season = Season.current()

        self.stdout.write(f"Importing results for {season or 'all seasons'} ...")
        summary = importer.run_import(season=season, trigger="command")
        for line in summary["messages"]:
            self.stdout.write(f"  {line}")
        style = self.style.SUCCESS if summary["imported"] else self.style.WARNING
        self.stdout.write(style(f"Done: {summary['imported']} result(s) imported, {summary['issues']} integrity issue(s)."))
        if summary["issues"]:
            self.stdout.write(self.style.WARNING("Check /control/integrity/ to decide on the flagged players."))

    def import_one(self, fixture_id, match_id=None):
        fixture = Fixture.objects.select_related("home", "away", "season").filter(pk=fixture_id).first()
        if fixture is None:
            raise CommandError(f"No fixture with ID {fixture_id}.")

        if not match_id:
            summary = importer.run_import(fixtures=[fixture], trigger="command", ignore_window=True)
            for line in summary["messages"]:
                self.stdout.write(f"  {line}")
            return

        try:
            matches = fetch_club_matches(fixture.home.ea_club_id, fixture.home.platform)
            matches += fetch_club_matches(fixture.away.ea_club_id, fixture.away.platform)
        except EAError as exc:
            raise CommandError(f"EA request failed: {exc}")

        match = next((m for m in matches if m["match_id"] == str(match_id)), None)
        if match is None:
            raise CommandError("That EA match ID isn't in either club's recent matches.")
        try:
            issues = importer.apply_match(fixture, match, source="ea")
        except importer.ImportProblem as exc:
            raise CommandError(str(exc))
        self.stdout.write(self.style.SUCCESS(f"{fixture}: {fixture.home_goals}-{fixture.away_goals} imported."))
        for issue in issues:
            self.stdout.write(self.style.WARNING(f"  Not on team sheet: {issue.player_name} ({issue.club})"))
