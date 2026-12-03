"""
Tests for cups, penalties, stadiums, raw EA data, match stats, search and the
new page layout.  Run with:  python manage.py test league
"""
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from league.models import Club, Cup, Fixture, MatchRawData, RegisteredPlayer, Season, SeasonTeam
from league.services.ea_parser import parse_matches
from league.services.fixtures import generate_fixtures
from league.services.importer import apply_match, clear_result
from league.services.leaderboards import player_rows, season_leaderboards
from league.services.match_stats import team_stats
from league.services.standings import season_table


def ea_payload(match_id, played_at, home_id, away_id, home_goals, away_goals, home_players, away_players, stadiums=("", "")):
    """EA-shaped data. players = [(psn, goals, assists, rating, shots, passes_made, pass_attempts)]"""

    def block(players):
        return {
            str(1000 + i): {
                "playername": name,
                "goals": str(goals),
                "assists": str(assists),
                "rating": str(rating),
                "shots": str(shots),
                "passesmade": str(made),
                "passattempts": str(attempts),
                "mom": "0",
                "pos": "forward",
            }
            for i, (name, goals, assists, rating, shots, made, attempts) in enumerate(players)
        }

    def details(name, stadium):
        return {"name": name, "customKit": {"stadName": stadium}} if stadium else {"name": name}

    return [
        {
            "matchId": match_id,
            "timestamp": int(played_at.timestamp()),
            "clubs": {
                home_id: {"goals": str(home_goals), "details": details("Home", stadiums[0])},
                away_id: {"goals": str(away_goals), "details": details("Away", stadiums[1])},
            },
            "players": {home_id: block(home_players), away_id: block(away_players)},
        }
    ]


class CupTests(TestCase):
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
        self.super_cup = Cup.objects.create(season=self.season, name="Super Cup")
        self.final = Fixture.objects.create(
            season=self.season, cup=self.super_cup, stage="Final",
            kickoff=timezone.now() - timedelta(hours=1), home=self.alpha, away=self.bravo,
        )

    def import_final(self, home_goals=2, away_goals=1, stadiums=("Alpha Park", "Bravo Bowl")):
        payload = ea_payload(
            "cup1", self.final.kickoff + timedelta(minutes=20), "111", "222", home_goals, away_goals,
            [("alpha_0", home_goals, 0, 8.4, 5, 30, 40), ("alpha_1", 0, 1, 7.1, 1, 25, 28)],
            [("bravo_0", away_goals, 0, 6.9, 3, 20, 30)],
            stadiums=stadiums,
        )
        apply_match(self.final, parse_matches(payload)[0])
        self.final.refresh_from_db()
        return payload

    def test_cup_games_stay_out_of_league_table_and_stats(self):
        self.import_final()
        table = season_table(self.season)
        self.assertTrue(all(row["played"] == 0 for row in table))
        self.assertEqual(player_rows(self.season), [])  # league stats: nothing
        cup_rows = player_rows(self.season, cup=self.super_cup)
        self.assertEqual(season_leaderboards(self.season, rows=cup_rows)["scorers"][0]["goals"], 2)

    def test_cup_winner_and_penalties(self):
        self.import_final(home_goals=1, away_goals=1)
        self.assertIsNone(self.super_cup.winner())  # level, no shoot-out yet
        self.final.home_pens, self.final.away_pens = 3, 4
        self.final.save()
        self.final.refresh_from_db()
        self.assertTrue(self.final.has_pens)
        self.assertEqual(self.super_cup.winner(), self.bravo)
        self.assertEqual(self.final.result_for(self.bravo.id), "W")
        self.assertEqual(self.final.result_for(self.alpha.id), "L")

    def test_penalties_dropped_when_score_not_level(self):
        self.import_final(home_goals=2, away_goals=1)
        self.final.home_pens, self.final.away_pens = 5, 4
        self.final.save()
        self.final.refresh_from_db()
        self.assertIsNone(self.final.home_pens)

    def test_stadiums_filled_from_ea_and_raw_data_kept(self):
        self.import_final()
        self.alpha.refresh_from_db()
        self.bravo.refresh_from_db()
        self.assertEqual((self.alpha.stadium, self.bravo.stadium), ("Alpha Park", "Bravo Bowl"))
        self.assertEqual(MatchRawData.objects.get(fixture=self.final).data["matchId"], "cup1")
        # A stadium typed by the admin is never overwritten by EA
        self.alpha.stadium = "The Fortress"
        self.alpha.save()
        clear_result(self.final)
        self.assertFalse(MatchRawData.objects.filter(fixture=self.final).exists())
        self.import_final()
        self.alpha.refresh_from_db()
        self.assertEqual(self.alpha.stadium, "The Fortress")

    def test_team_stats(self):
        self.import_final()
        rows = {r["label"]: r for r in team_stats(self.final, list(self.final.player_stats.all()))}
        self.assertEqual((rows["Shots"]["home"], rows["Shots"]["away"]), (6, 3))
        self.assertEqual(rows["Pass accuracy"]["home"], "81%")  # 55 of 68
        self.assertEqual(rows["Shots"]["home_share"] + rows["Shots"]["away_share"], 100)

    def test_league_draw_leaves_cup_games_alone(self):
        self.import_final()  # a cup result must not block the league draw
        created, rounds = generate_fixtures(self.season, start_date=date(2026, 12, 5), shuffle=False)
        self.assertEqual((created, rounds), (12, 6))
        self.assertTrue(Fixture.objects.filter(pk=self.final.pk).exists())
        generate_fixtures(self.season, start_date=date(2026, 12, 5), replace=True)
        self.assertTrue(Fixture.objects.filter(pk=self.final.pk).exists())

    def test_pages(self):
        self.import_final()
        generate_fixtures(self.season, start_date=date(2026, 12, 5), shuffle=False)
        urls = [
            reverse("league:home"),
            reverse("league:fixtures"),
            reverse("league:fixtures") + "?comp=league",
            reverse("league:fixtures") + f"?comp={self.super_cup.id}",
            reverse("league:cups"),
            reverse("league:cup", args=[7, self.super_cup.id]),
            reverse("league:match", args=[self.final.id]),
            reverse("league:club", args=[7, self.alpha.id]),
            reverse("league:seasons"),
            reverse("league:search") + "?q=alp",
            reverse("league:search") + "?q=super",
            reverse("league:search"),
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)

        home = self.client.get(reverse("league:home")).content.decode()
        self.assertNotIn("Goal king", home)  # stats live on the Player stats page now
        self.assertIn("Super Cup", home)

        match = self.client.get(reverse("league:match", args=[self.final.id])).content.decode()
        self.assertIn("Match stats", match)
        self.assertIn("Alpha Park", match)

        search = self.client.get(reverse("league:search") + "?q=alpha_1").content.decode()
        self.assertIn("alpha_1", search)

        fixtures = self.client.get(reverse("league:fixtures")).content.decode()
        self.assertIn("slot-head", fixtures)  # days split into kick-off slots

    def test_admin_and_control_pages(self):
        user = get_user_model().objects.create_user("boss", password="pw-12345", is_staff=True, is_superuser=True)
        self.client.force_login(user)
        pages = [
            reverse("admin:league_cup_changelist"),
            reverse("admin:league_cup_add"),
            reverse("admin:league_cup_change", args=[self.super_cup.id]),
            reverse("admin:league_club_change", args=[self.alpha.id]),
            reverse("admin:league_fixture_change", args=[self.final.id]),
            reverse("league:control"),
            reverse("league:control_fixture", args=[self.final.id]),
        ]
        for url in pages:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_add_cup_game_from_cup_admin_page(self):
        user = get_user_model().objects.create_user("boss", password="pw-12345", is_staff=True, is_superuser=True)
        self.client.force_login(user)
        url = reverse("admin:league_cup_change", args=[self.super_cup.id])
        data = {
            "season": self.season.id,
            "name": "Super Cup",
            "order": 0,
            "fixtures-TOTAL_FORMS": "2",
            "fixtures-INITIAL_FORMS": "1",
            "fixtures-MIN_NUM_FORMS": "0",
            "fixtures-MAX_NUM_FORMS": "1000",
            # the existing final, unchanged
            "fixtures-0-id": self.final.id,
            "fixtures-0-cup": self.super_cup.id,
            "fixtures-0-stage": "Final",
            "fixtures-0-kickoff_0": timezone.localtime(self.final.kickoff).strftime("%d/%m/%Y"),
            "fixtures-0-kickoff_1": timezone.localtime(self.final.kickoff).strftime("%H:%M:%S"),
            "fixtures-0-home": self.alpha.id,
            "fixtures-0-away": self.bravo.id,
            "fixtures-0-status": "scheduled",
            # a new game
            "fixtures-1-cup": self.super_cup.id,
            "fixtures-1-stage": "Semi-final",
            "fixtures-1-kickoff_0": "04/12/2026",
            "fixtures-1-kickoff_1": "21:00:00",
            "fixtures-1-home": self.charlie.id,
            "fixtures-1-away": self.delta.id,
            "fixtures-1-status": "scheduled",
        }
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302, response.content.decode()[:3000] if response.status_code != 302 else "")
        game = Fixture.objects.get(cup=self.super_cup, stage="Semi-final")
        self.assertEqual(game.season, self.season)  # season filled in automatically
        self.assertEqual(season_table(self.season)[0]["played"], 0)

    def test_manual_penalties_in_control_room(self):
        user = get_user_model().objects.create_user("boss", password="pw-12345", is_staff=True)
        self.client.force_login(user)
        url = reverse("league:control_fixture", args=[self.final.id])
        self.client.post(url, {"action": "manual", "home_goals": 2, "away_goals": 2, "home_pens": 5, "away_pens": 4})
        self.final.refresh_from_db()
        self.assertEqual((self.final.home_pens, self.final.away_pens), (5, 4))
        self.assertEqual(self.super_cup.winner(), self.alpha)
