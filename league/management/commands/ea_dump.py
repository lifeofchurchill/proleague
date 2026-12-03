"""
python manage.py ea_dump 78431

Saves a club's latest EA match, exactly as EA sends it, to a file in this
folder (ea_match_<id>.json), and lists every field name EA included. Send the
file to whoever is decoding extra stats (shots on target, xG...): it shows
exactly what FC 27 gives us.
"""
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from league.services.ea_client import EAError, fetch_club_matches


def field_names(data, prefix=""):
    """Every key path in the JSON, e.g. players.<id>.<id>.shots -> 'players.*.*.shots'."""
    names = set()
    if isinstance(data, dict):
        for key, value in data.items():
            part = "*" if str(key).isdigit() else str(key)
            path = f"{prefix}.{part}" if prefix else part
            names.add(path)
            names |= field_names(value, path)
    elif isinstance(data, list):
        for item in data[:3]:
            names |= field_names(item, f"{prefix}[]")
    return names


class Command(BaseCommand):
    help = "Save a club's latest EA match as raw JSON and list its fields."

    def add_arguments(self, parser):
        parser.add_argument("club_id", help="The club's EA club ID")
        parser.add_argument("--platform", default=settings.EA_DEFAULT_PLATFORM)

    def handle(self, *args, **options):
        try:
            matches = fetch_club_matches(options["club_id"], options["platform"])
        except EAError as exc:
            raise CommandError(f"EA request failed: {exc}")
        if not matches:
            raise CommandError("EA has no recent friendly matches for that club.")

        latest = matches[-1]["raw"]
        path = Path.cwd() / f"ea_match_{latest.get('matchId', 'latest')}.json"
        path.write_text(json.dumps(latest, indent=2), encoding="utf-8")

        self.stdout.write(self.style.SUCCESS(f"Saved: {path}"))
        self.stdout.write("Fields EA sent:")
        for name in sorted(field_names(latest)):
            self.stdout.write(f"  {name}")
