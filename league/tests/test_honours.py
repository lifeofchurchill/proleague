"""
Tests for club honours (league titles and cup wins on the club page).
Run with:  python manage.py test league
"""
from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from league.models import Club, Cup, Fixture, Season, SeasonTeam
from league.services.honours import club_honours
from league.services.importer import set_manual_score


class HonoursTests(TestCase):
    def setUp(self):
        self.season = Season.objects.create(number=7, is_current=True, start_date=date(2026, 12, 5))
        self.alpha = Club.objects.create(name="Alpha FC", ea_club_id="111")
        self.bravo = Club.objects.create(name="Bravo FC", ea_club_id="222")
        for club in (self.alpha, self.bravo):
            SeasonTeam.objects.create(season=self.season, club=club)
        self.cup = Cup.objects.create(season=self.season, name="Super Cup")
        self.final = Fixture.objects.create(
            season=self.season, cup=self.cup, stage="Final",
            kickoff=timezone.now() - timedelta(hours=2), home=self.alpha, away=self.bravo,
        )

    def test_no_honours_before_anything_is_won(self):
        self.assertEqual(club_honours(self.alpha), [])

    def test_cup_win_goes_to_the_winner_only(self):
        set_manual_score(self.final, 2, 0)
        self.assertEqual([h["title"] for h in club_honours(self.alpha)], ["Super Cup"])
        self.assertEqual(club_honours(self.bravo), [])

    def test_cup_win_on_penalties(self):
        set_manual_score(self.final, 1, 1, 3, 5)
        self.assertEqual([h["title"] for h in club_honours(self.bravo)], ["Super Cup"])
        self.assertEqual(club_honours(self.alpha), [])

    def test_league_title_only_once_season_is_finished(self):
        league_game = Fixture.objects.create(
            season=self.season, kickoff=timezone.now() - timedelta(hours=1), home=self.alpha, away=self.bravo
        )
        set_manual_score(league_game, 3, 0)
        self.assertEqual(club_honours(self.alpha), [])  # season still running
        self.season.is_finished = True
        self.season.save()
        self.assertEqual([h["title"] for h in club_honours(self.alpha)], ["League champions"])

    def test_honours_shown_on_club_page_in_later_seasons(self):
        set_manual_score(self.final, 2, 0)
        next_season = Season.objects.create(number=8, is_current=True)
        SeasonTeam.objects.create(season=next_season, club=self.alpha)
        page = self.client.get(reverse("league:club", args=[8, self.alpha.id])).content.decode()
        self.assertIn("Honours", page)
        self.assertIn("Super Cup", page)
        self.assertIn("Season 7", page)
        # The loser's page shows no honours block
        page = self.client.get(reverse("league:club", args=[7, self.bravo.id])).content.decode()
        self.assertNotIn('class="honours"', page)