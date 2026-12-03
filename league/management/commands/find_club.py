"""
python manage.py find_club "Kenkey Boys"

Searches EA for a club by name and prints its EA club ID, which you then
put on the club in the admin so results can be imported automatically.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from league.services.ea_client import EAError, search_clubs, search_url


class Command(BaseCommand):
    help = "Find a club's EA club ID by its name."

    def add_arguments(self, parser):
        parser.add_argument("name", help="Club name as it appears in game")
        parser.add_argument("--platform", default=settings.EA_DEFAULT_PLATFORM, help="common-gen5 (default) or nx")

    def handle(self, *args, **options):
        try:
            results = search_clubs(options["name"], options["platform"])
        except EAError as exc:
            self.stdout.write(f"Open this in your browser instead:\n  {search_url(options['name'], options['platform'])}")
            raise CommandError(f"EA request failed: {exc}")

        if not results:
            self.stdout.write(self.style.WARNING("No clubs found with that name."))
            return
        for club in results:
            self.stdout.write(f"{club['club_id']:>12}  {club['name']}  ({club['platform']})")
