"""
python manage.py sync_stadiums            # fill in stadiums that are still empty
python manage.py sync_stadiums --overwrite   # replace every stadium with EA's

Looks at each club's recent EA matches and copies the stadium name the club
set in game. Run it from your laptop (EA blocks Vercel). Clubs that haven't
played a friendly recently get skipped: type their stadium in the admin.
"""
from django.core.management.base import BaseCommand

from league.models import Club
from league.services.ea_client import EAError, fetch_club_matches


class Command(BaseCommand):
    help = "Fill in each club's home stadium from its recent EA matches."

    def add_arguments(self, parser):
        parser.add_argument("--overwrite", action="store_true", help="Replace stadiums that are already filled in")

    def handle(self, *args, **options):
        clubs = Club.objects.exclude(ea_club_id="")
        if not options["overwrite"]:
            clubs = clubs.filter(stadium="")

        updated = 0
        for club in clubs:
            try:
                matches = fetch_club_matches(club.ea_club_id, club.platform)
            except EAError as exc:
                self.stdout.write(f"  {club}: EA request failed ({exc})")
                continue

            # Newest match first; take the first one that names this club's stadium
            stadium = next(
                (m["clubs"].get(str(club.ea_club_id), {}).get("stadium", "") for m in reversed(matches)
                 if m["clubs"].get(str(club.ea_club_id), {}).get("stadium")),
                "",
            )
            if not stadium:
                self.stdout.write(f"  {club}: no stadium name in EA's recent matches. Type it in the admin.")
                continue
            club.stadium = stadium[:80]
            club.save(update_fields=["stadium"])
            updated += 1
            self.stdout.write(self.style.SUCCESS(f"  {club}: {stadium}"))

        self.stdout.write(self.style.SUCCESS(f"Done: {updated} stadium(s) filled in."))
