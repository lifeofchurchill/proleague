"""
Tests for moving kick-off times after the draw.  Run with:  python manage.py test league
"""
from datetime import date
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from league.models import Club, Fixture, Season, SeasonTeam
from league.services.fixtures import generate_fixtures


class RetimeTests(TestCase):
    def setUp(self):
        self.season = Season.objects.create(number=7, is_current=True, start_date=date(2026, 12, 5),
                                            kickoff_times="21:00,21:30")
        for i in range(1, 5):
            club = Club.objects.create(name=f"Club {i}", ea_club_id=str(100 + i))
            SeasonTeam.objects.create(season=self.season, club=club)
        generate_fixtures(self.season, start_date=date(2026, 12, 5), shuffle=False)

    def times(self):
        """Count of league fixtures per local kick-off time, e.g. {'21:00': 6, '21:30': 6}"""
        counts = {}
        for kickoff in Fixture.objects.filter(season=self.season).values_list("kickoff", flat=True):
            key = timezone.localtime(kickoff).strftime("%H:%M")
            counts[key] = counts.get(key, 0) + 1
        return counts

    def test_command_moves_scheduled_fixtures_and_updates_setting(self):
        before = self.times()
        played = Fixture.objects.filter(season=self.season, kickoff__hour=21, kickoff__minute=30).first()
        played.status = Fixture.PLAYED
        played.home_goals, played.away_goals = 1, 0
        played.save()

        call_command("retime_fixtures", "21:30", "21:45", stdout=StringIO())

        after = self.times()
        self.assertEqual(after["21:00"], before["21:00"])        # first slot untouched
        self.assertEqual(after["21:45"], before["21:30"] - 1)    # scheduled ones moved
        self.assertEqual(after["21:30"], 1)                      # the played game stays put
        self.season.refresh_from_db()
        self.assertEqual(self.season.kickoff_times, "21:00,21:45")

    def test_dry_run_changes_nothing(self):
        before = self.times()
        call_command("retime_fixtures", "21:30", "21:45", "--dry-run", stdout=StringIO())
        self.assertEqual(self.times(), before)

    def test_changing_season_setting_moves_fixtures(self):
        before = self.times()
        self.season.kickoff_times = "21:00,21:45"
        self.season.save()
        after = self.times()
        self.assertEqual(after, {"21:00": before["21:00"], "21:45": before["21:30"]})

    def test_chained_change_moves_each_game_once(self):
        before = self.times()
        self.season.kickoff_times = "21:30,22:00"   # 21:00 -> 21:30 and 21:30 -> 22:00
        self.season.save()
        self.assertEqual(self.times(), {"21:30": before["21:00"], "22:00": before["21:30"]})

    def test_different_number_of_slots_moves_nothing(self):
        before = self.times()
        self.season.kickoff_times = "20:00,21:00,22:00"
        self.season.save()
        self.assertEqual(self.times(), before)