"""
End-to-end tests with a real (temporary) database.
Run with:  python manage.py test league

They check the full match-night flow without calling EA: a fake EA payload
goes through the real import code, then the table, leaderboards, forfeits,
new-season copy and every page are checked.
"""
import json
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from league.models import Club, Fixture, IntegrityIssue, RegisteredPlayer, Season, SeasonTeam
from league.services.ea_parser import parse_matches
from league.services.fixtures import FixtureError, generate_fixtures
from league.services.importer import apply_match, award_forfeit, clear_result
from league.services.leaderboards import season_leaderboards
from league.services.seasons import start_next_season
from league.services.standings import season_table


def ea_payload(match_id, played_at, home_id, away_id, home_goals, away_goals, home_players, away_players):
    """A list shaped like EA's clubs/matches response. players = [(psn, goals, assists, rating, motm)]"""

    def block(players):
        return {
            str(1000 + i): {
                "playername": name,
                "goals": str(goals),
                "assists": str(assists),
                "rating": str(rating),
                "mom": "1" if motm else "0",
                "pos": "forward",
            }
            for i, (name, goals, assists, rating, motm) in enumerate(players)
        }

    return [
        {
            "matchId": match_id,
            "timestamp": int(played_at.timestamp()),
            "clubs": {
                home_id: {"goals": str(home_goals), "details": {"name": "Home"}},
                away_id: {"goals": str(away_goals), "details": {"name": "Away"}},
            },
            "players": {home_id: block(home_players), away_id: block(away_players)},
        }
    ]


class LeagueFlowTests(TestCase):
    def setUp(self):
        self.season = Season.objects.create(number=7, is_current=True, start_date=date(2026, 12, 5))
        self.clubs = []
        for i, name in enumerate(["Alpha FC", "Bravo FC", "Charlie FC", "Delta FC"], start=1):
            club = Club.objects.create(name=name, ea_club_id=str(111 * i))
            entry = SeasonTeam.objects.create(season=self.season, club=club)
            prefix = name.split()[0].lower()
            for n in range(3):
                RegisteredPlayer.objects.create(entry=entry, psn=f"{prefix}_{n}")
            self.clubs.append(club)
        self.alpha, self.bravo, self.charlie, self.delta = self.clubs
        self.fixture = Fixture.objects.create(
            season=self.season, round_number=1, kickoff=timezone.now() - timedelta(hours=1), home=self.alpha, away=self.bravo
        )

    def import_sample(self, home_players=None):
        payload = ea_payload(
            "m1",
            self.fixture.kickoff + timedelta(minutes=20),
            "111",
            "222",
            2,
            1,
            home_players or [("Alpha_0", 2, 0, 8.5, True), ("ringer99", 0, 1, 7.0, False)],
            [("bravo_0", 1, 0, 7.2, False)],
        )
        return payload, apply_match(self.fixture, parse_matches(payload)[0])

    def test_import_saves_score_stats_and_flags_unregistered(self):
        _, issues = self.import_sample()
        self.fixture.refresh_from_db()
        self.assertEqual((self.fixture.home_goals, self.fixture.away_goals), (2, 1))
        self.assertEqual(self.fixture.status, Fixture.PLAYED)
        self.assertEqual(self.fixture.player_stats.count(), 3)
        # "Alpha_0" matches "alpha_0" on the sheet (case doesn't matter)
        self.assertIsNotNone(self.fixture.player_stats.get(player_name="Alpha_0").player)
        self.assertEqual([i.player_name for i in issues], ["ringer99"])
        self.assertEqual(issues[0].issue_type, IntegrityIssue.UNREGISTERED)

        table = season_table(self.season)
        self.assertEqual(table[0]["club"], self.alpha)
        self.assertEqual(table[0]["points"], 3)

        boards = season_leaderboards(self.season)
        self.assertEqual(boards["scorers"][0]["goals"], 2)
        self.assertEqual(boards["assists"][0]["psn"], "ringer99")

    def test_reimport_does_not_double_count(self):
        self.import_sample()
        self.import_sample()
        self.assertEqual(self.fixture.player_stats.count(), 3)
        self.assertEqual(season_leaderboards(self.season)["scorers"][0]["goals"], 2)

    def test_player_registered_to_other_club_is_flagged(self):
        _, issues = self.import_sample(home_players=[("charlie_0", 1, 0, 7.0, False)])
        self.assertEqual(issues[0].issue_type, IntegrityIssue.OTHER_CLUB)

    def test_forfeit(self):
        self.import_sample()
        award_forfeit(self.fixture, self.alpha, reason="Ineligible player")
        self.fixture.refresh_from_db()
        self.assertEqual((self.fixture.home_goals, self.fixture.away_goals), (0, 3))
        self.assertEqual(self.fixture.status, Fixture.FORFEIT)
        self.assertFalse(IntegrityIssue.objects.filter(status=IntegrityIssue.OPEN).exists())
        self.assertEqual(season_leaderboards(self.season)["scorers"], [])  # forfeited game's stats don't count
        self.assertEqual(season_table(self.season)[0]["club"], self.bravo)

    def test_clear_result(self):
        self.import_sample()
        clear_result(self.fixture)
        self.fixture.refresh_from_db()
        self.assertEqual(self.fixture.status, Fixture.SCHEDULED)
        self.assertEqual(self.fixture.player_stats.count(), 0)
        self.assertEqual(self.fixture.ea_match_id, "")

    def test_same_ea_match_cannot_count_twice(self):
        payload, _ = self.import_sample()
        other = Fixture.objects.create(
            season=self.season, round_number=2, kickoff=self.fixture.kickoff, home=self.alpha, away=self.bravo
        )
        from league.services.importer import ImportProblem

        with self.assertRaises(ImportProblem):
            apply_match(other, parse_matches(payload)[0])

    def test_generate_fixtures(self):
        self.fixture.delete()
        created, rounds = generate_fixtures(self.season, start_date=date(2026, 12, 5), shuffle=False)
        self.assertEqual((created, rounds), (12, 6))  # 4 clubs, home and away
        first = timezone.localtime(self.season.fixtures.order_by("kickoff").first().kickoff)
        self.assertEqual((first.weekday(), first.hour, first.minute), (5, 21, 0))  # Saturday 21:00
        with self.assertRaises(FixtureError):
            generate_fixtures(self.season)  # already drawn, replace not ticked

    def test_start_next_season_keeps_the_old_one(self):
        self.import_sample()
        new = start_next_season(self.season, copy_players=True)
        self.season.refresh_from_db()
        self.assertEqual(new.number, 8)
        self.assertTrue(new.is_current)
        self.assertFalse(self.season.is_current)
        self.assertTrue(self.season.is_finished)
        self.assertEqual(new.entries.count(), 4)
        self.assertEqual(RegisteredPlayer.objects.filter(entry__season=new).count(), 12)
        self.assertEqual(self.season.fixtures.count(), 1)  # old results untouched
        self.assertEqual(season_table(self.season)[0]["points"], 3)

    def test_public_pages(self):
        self.import_sample()
        urls = [
            reverse("league:home"),
            reverse("league:table"),
            reverse("league:fixtures"),
            reverse("league:fixtures") + f"?club={self.alpha.id}",
            reverse("league:stats"),
            reverse("league:stats") + "?sort=rating",
            reverse("league:seasons"),
            reverse("league:season_home", args=[7]),
            reverse("league:season_table", args=[7]),
            reverse("league:club", args=[7, self.alpha.id]),
            reverse("league:match", args=[self.fixture.id]),
        ]
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
        self.assertContains(self.client.get(reverse("league:table")), "Alpha FC")

    def test_home_page_without_any_season(self):
        Season.objects.all().delete()
        self.assertEqual(self.client.get(reverse("league:home")).status_code, 200)

    def test_control_room_and_admin_pages(self):
        self.import_sample()
        user = get_user_model().objects.create_user("boss", password="pw-12345", is_staff=True, is_superuser=True)
        self.client.force_login(user)
        pages = [
            reverse("league:control"),
            reverse("league:control_generate"),
            reverse("league:control_integrity"),
            reverse("league:control_find_club"),
            reverse("league:control_fixture", args=[self.fixture.id]),
            reverse("admin:league_season_changelist"),
            reverse("admin:league_season_change", args=[self.season.id]),
            reverse("admin:league_fixture_changelist"),
            reverse("admin:league_fixture_change", args=[self.fixture.id]),
            reverse("admin:league_seasonteam_change", args=[self.season.entries.first().id]),
            reverse("admin:league_club_changelist"),
            reverse("admin:league_integrityissue_changelist"),
        ]
        for url in pages:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_control_room_needs_login(self):
        response = self.client.get(reverse("league:control"))
        self.assertEqual(response.status_code, 302)

    def test_paste_ea_json_and_forfeit_from_control_room(self):
        user = get_user_model().objects.create_user("boss", password="pw-12345", is_staff=True)
        self.client.force_login(user)
        payload = ea_payload(
            "p1", self.fixture.kickoff, "111", "222", 3, 0, [("alpha_1", 3, 0, 9.1, True)], [("bravo_2", 0, 0, 6.0, False)]
        )
        url = reverse("league:control_fixture", args=[self.fixture.id])
        response = self.client.post(url, {"action": "paste", "payload": json.dumps(payload)})
        self.assertEqual(response.status_code, 302)
        self.fixture.refresh_from_db()
        self.assertEqual((self.fixture.home_goals, self.fixture.away_goals, self.fixture.result_source), (3, 0, "pasted"))

        self.client.post(url, {"action": "forfeit", "against": "away", "reason": "No show"})
        self.fixture.refresh_from_db()
        self.assertEqual(self.fixture.status, Fixture.FORFEIT)
        self.assertEqual(self.fixture.forfeited_by, self.bravo)

    def test_team_sheet_paste_in_admin(self):
        user = get_user_model().objects.create_user("boss", password="pw-12345", is_staff=True, is_superuser=True)
        self.client.force_login(user)
        entry = SeasonTeam.objects.get(season=self.season, club=self.delta)
        url = reverse("admin:league_seasonteam_change", args=[entry.id])
        data = {
            "season": self.season.id,
            "club": self.delta.id,
            "points_deduction": 0,
            "deduction_reason": "",
            "bulk_players": "NewGuy_1\nNewGuy_2, Kofi, GK\ndelta_0",
            "players-TOTAL_FORMS": "0",
            "players-INITIAL_FORMS": "0",
            "players-MIN_NUM_FORMS": "0",
            "players-MAX_NUM_FORMS": "1000",
        }
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(entry.players.count(), 5)  # 3 existing + 2 new (delta_0 skipped)

        # A PSN already on another club's sheet is refused
        data["bulk_players"] = "alpha_0"
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already registered to Alpha FC")

    @override_settings(IMPORT_KEY="secret-key")
    def test_cron_url_needs_the_key(self):
        self.assertEqual(self.client.get(reverse("league:cron_import")).status_code, 403)
        self.assertEqual(self.client.get(reverse("league:cron_import") + "?key=wrong").status_code, 403)
