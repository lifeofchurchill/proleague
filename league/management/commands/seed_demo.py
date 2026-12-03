"""
python manage.py seed_demo          # create a demo season with results
python manage.py seed_demo --delete # remove all demo data again

Fills the site with 8 made-up clubs, team sheets, a full fixture list and
results for every game "already played", so you can see every page working
on your laptop before the real season starts.

The fake results go through the REAL import code (same as EA data would),
including one unregistered player so you can try the integrity tools.

Only use this on your laptop's SQLite database, not on the live Neon database.
"""
import random
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from league.models import Club, Cup, Fixture, RegisteredPlayer, Season, SeasonTeam
from league.services.ea_parser import parse_match
from league.services.fixtures import generate_fixtures
from league.services.importer import apply_match

DEMO_NUMBER = 900
DEMO_CLUBS = [
    ("Demo Osu Stallions", "#d32f2f"),
    ("Demo Tema Harbour FC", "#1565c0"),
    ("Demo Kumasi Kings", "#f9a825"),
    ("Demo Volta Vipers", "#2e7d32"),
    ("Demo Labadi Waves", "#00838f"),
    ("Demo Madina Rovers", "#6a1b9a"),
    ("Demo Cape Coast Castle", "#4e342e"),
    ("Demo Legon Lions", "#ef6c00"),
]
POSITIONS = ["goalkeeper", "defender", "defender", "defender", "midfielder", "midfielder", "midfielder", "forward", "forward", "forward", "midfielder"]


def fake_ea_match(match_id, played_at, home, away, home_psns, away_psns, ringer=None):
    """Build a dict shaped exactly like EA's JSON for one match."""
    home_goals, away_goals = random.choice([0, 1, 1, 2, 2, 3, 4]), random.choice([0, 1, 1, 2, 2, 3])

    def squad(psns, goals, conceded, extra=None):
        names = list(psns[:11])
        if extra:
            names[-1] = extra  # someone not on the team sheet
        outfield = names[1:]
        scorers = [random.choice(outfield) for _ in range(goals)]
        assisters = [random.choice(outfield) for _ in range(max(goals - 1, 0))]
        players = {}
        for i, name in enumerate(names):
            players[str(100000 + i)] = {
                "playername": name,
                "pos": POSITIONS[i],
                "goals": str(scorers.count(name)),
                "assists": str(assisters.count(name)),
                "rating": f"{min(10.0, random.uniform(5.8, 8.6) + scorers.count(name) * 0.6):.2f}",
                "mom": "0",
                "shots": str(random.randint(0, 4) + scorers.count(name)),
                "passesmade": str(random.randint(10, 40)),
                "passattempts": str(random.randint(40, 50)),
                "tacklesmade": str(random.randint(0, 6)),
                "tackleattempts": str(random.randint(6, 10)),
                "saves": str(random.randint(1, 6)) if i == 0 else "0",
                "redcards": "1" if random.random() < 0.01 else "0",
                "cleansheetsgk": "1" if i == 0 and conceded == 0 else "0",
            }
        return players

    home_players = squad(home_psns, home_goals, away_goals, extra=ringer)
    away_players = squad(away_psns, away_goals, home_goals)

    # Man of the match = best rating on the pitch
    best = max(
        [(float(p["rating"]), side, pid) for side, group in (("h", home_players), ("a", away_players)) for pid, p in group.items()]
    )
    (home_players if best[1] == "h" else away_players)[best[2]]["mom"] = "1"

    return {
        "matchId": str(match_id),
        "timestamp": int(played_at.timestamp()),
        "clubs": {
            home.ea_club_id: {"goals": str(home_goals), "details": {"name": home.name, "customKit": {"stadName": home.name[5:] + " Arena"}}},
            away.ea_club_id: {"goals": str(away_goals), "details": {"name": away.name, "customKit": {"stadName": away.name[5:] + " Arena"}}},
        },
        "players": {home.ea_club_id: home_players, away.ea_club_id: away_players},
    }


class Command(BaseCommand):
    help = "Create (or --delete) a demo season with fake results, for testing on your laptop."

    def add_arguments(self, parser):
        parser.add_argument("--delete", action="store_true", help="Remove the demo season and demo clubs")

    @transaction.atomic
    def handle(self, *args, **options):
        # Always start clean
        Season.objects.filter(number=DEMO_NUMBER).delete()
        Club.objects.filter(name__startswith="Demo ").delete()
        if options["delete"]:
            self.stdout.write(self.style.SUCCESS("Demo data removed."))
            return

        random.seed(7)
        make_current = not Season.objects.filter(is_current=True).exists()
        season = Season.objects.create(number=DEMO_NUMBER, name="Demo Season", is_current=make_current)

        squads = {}
        for index, (name, colour) in enumerate(DEMO_CLUBS):
            club = Club.objects.create(name=name, ea_club_id=str(990001 + index), color=colour)
            entry = SeasonTeam.objects.create(season=season, club=club)
            tag = "".join(word[0] for word in name.split()[1:]).lower()
            psns = [f"{tag}_player{n:02d}" for n in range(1, 15)]
            RegisteredPlayer.objects.bulk_create(
                [RegisteredPlayer(entry=entry, psn=psn, is_captain=(n == 0), position="GK" if n == 0 else "") for n, psn in enumerate(psns)]
            )
            squads[club.id] = psns

        # Start two weeks ago so roughly half the season is "played"
        today = timezone.localdate()
        start = today - timedelta(days=14)
        created, rounds = generate_fixtures(season, start_date=start, shuffle=True)

        now = timezone.now()
        played = 0
        for number, fixture in enumerate(season.fixtures.select_related("home", "away").order_by("kickoff")):
            if fixture.kickoff > now - timedelta(hours=1):
                continue
            ringer = "unknown_ringer_77" if played == 3 else None
            raw = fake_ea_match(
                8800000 + number,
                fixture.kickoff + timedelta(minutes=22),
                fixture.home,
                fixture.away,
                squads[fixture.home_id],
                squads[fixture.away_id],
                ringer=ringer,
            )
            apply_match(fixture, parse_match(raw), source="ea")
            played += 1

        # A demo Super Cup final tomorrow night, to see how cups look
        clubs = list(Club.objects.filter(name__startswith="Demo ").order_by("name")[:2])
        super_cup = Cup.objects.create(season=season, name="Demo Super Cup")
        kickoff = timezone.make_aware(datetime.combine(timezone.localdate() + timedelta(days=1), time(21, 0)))
        Fixture.objects.create(season=season, cup=super_cup, stage="Final", kickoff=kickoff, home=clubs[0], away=clubs[1])

        self.stdout.write(self.style.SUCCESS(f"Demo season ready: {created} fixtures over {rounds} rounds, {played} played."))
        if make_current:
            self.stdout.write("It is the current season, so it shows on the home page.")
        else:
            self.stdout.write(f"Open it at /season/{DEMO_NUMBER}/ (your real season stays current).")
        self.stdout.write("Remove it any time with: python manage.py seed_demo --delete")
