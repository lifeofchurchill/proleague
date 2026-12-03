"""
python manage.py ea_check 78431

Checks whether THIS computer can download match data from EA, before match
night. It tries the normal way first, then imitates other browsers, and tells
you which one worked.
"""
from datetime import datetime
from datetime import timezone as dt_timezone

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from league.services import ea_client


class Command(BaseCommand):
    help = "Check that this computer can download match data from EA."

    def add_arguments(self, parser):
        parser.add_argument("club_id", help="Any club's EA club ID")
        parser.add_argument("--platform", default=settings.EA_DEFAULT_PLATFORM)

    def handle(self, *args, **options):
        club_id, platform = options["club_id"], options["platform"]

        if ea_client.browser_requests is None:
            self.stdout.write(
                self.style.WARNING("curl_cffi is not installed, so EA will probably refuse us. Run:\n"
                                   "  python -m pip install -r requirements.txt")
            )
            attempts = [None]
        else:
            # The default first, then other browsers to imitate
            attempts = [ea_client.DEFAULT_IMPERSONATE] + [
                b for b in ("chrome", "edge", "safari", "firefox") if b != ea_client.DEFAULT_IMPERSONATE
            ]

        for browser in attempts:
            label = ea_client.client_name(browser)
            try:
                matches = ea_client.fetch_club_matches(club_id, platform, impersonate=browser)
            except ea_client.EAError as exc:
                self.stdout.write(f"  {label}: refused ({exc})")
                continue

            self.stdout.write(self.style.SUCCESS(f"  {label}: OK, {len(matches)} recent match(es) found"))
            if matches:
                latest = matches[-1]
                played = datetime.fromtimestamp(latest["timestamp"], tz=dt_timezone.utc)
                score = "  vs  ".join(f"{c['name'] or club} {c['goals']}" for club, c in latest["clubs"].items())
                self.stdout.write(f"  Latest: {score}  ({played:%a %d %b %H:%M} GMT)")
            if browser and browser != ea_client.DEFAULT_IMPERSONATE:
                self.stdout.write(self.style.WARNING(f"  Add this line to .env (and to Vercel): EA_IMPERSONATE={browser}"))
            self.stdout.write(self.style.SUCCESS("This computer can import results."))
            return

        raise CommandError(
            "EA refused every attempt from this computer. On match night use the "
            "'Paste EA data' box on each match's page in the Control room."
        )