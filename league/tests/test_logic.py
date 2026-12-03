"""
Tests for the pure-Python logic (no database needed).
Run with:  python manage.py test league
"""
import unittest
from collections import Counter
from datetime import date, time

from league.services.ea_parser import involves, parse_matches
from league.services.roundrobin import build_slots, round_robin
from league.services.table_math import compute_table


class RoundRobinTests(unittest.TestCase):
    def check_league(self, n_teams, legs, back_to_back=False):
        teams = list(range(1, n_teams + 1))
        rounds = round_robin(teams, legs=legs, back_to_back=back_to_back)
        meetings = Counter()
        for pairs in rounds:
            playing = [team for pair in pairs for team in pair]
            # nobody plays twice in the same round
            self.assertEqual(len(playing), len(set(playing)))
            for home, away in pairs:
                self.assertNotEqual(home, away)
                meetings[frozenset((home, away))] += 1
        # every pair of teams meets exactly `legs` times
        self.assertEqual(len(meetings), n_teams * (n_teams - 1) // 2)
        self.assertTrue(all(count == legs for count in meetings.values()))
        return rounds

    def test_even_and_odd_leagues(self):
        for n in (2, 3, 4, 5, 8, 9, 10, 16):
            self.check_league(n, legs=1)
            self.check_league(n, legs=2)
            self.check_league(n, legs=2, back_to_back=True)

    def test_back_to_back_puts_return_leg_next(self):
        rounds = round_robin([1, 2, 3, 4], legs=2, back_to_back=True)
        first, second = rounds[0], rounds[1]
        self.assertEqual(sorted((a, h) for h, a in first), sorted(second))

    def test_home_games_balanced_in_double_round_robin(self):
        rounds = round_robin(list(range(1, 11)), legs=2)
        homes = Counter(home for pairs in rounds for home, _ in pairs)
        self.assertEqual(set(homes.values()), {9})


class SlotTests(unittest.TestCase):
    def test_two_games_on_saturday_and_sunday(self):
        # 2026-12-05 is a Saturday
        slots = build_slots(date(2026, 12, 5), [5, 6], [time(21, 0), time(21, 30)], 5)
        self.assertEqual(
            [(s.strftime("%a"), s.strftime("%H:%M")) for s in slots],
            [("Sat", "21:00"), ("Sat", "21:30"), ("Sun", "21:00"), ("Sun", "21:30"), ("Sat", "21:00")],
        )
        self.assertEqual(slots[-1].date(), date(2026, 12, 12))

    def test_start_mid_week_jumps_to_next_match_day(self):
        slots = build_slots(date(2026, 12, 3), [5, 6], [time(21, 0)], 1)  # a Thursday
        self.assertEqual(slots[0].date(), date(2026, 12, 5))


class TableTests(unittest.TestCase):
    def test_points_order_and_tiebreakers(self):
        results = [
            (1, 2, 3, 0),  # 1 beats 2
            (3, 4, 1, 1),  # draw
            (2, 3, 2, 1),  # 2 beats 3
            (4, 1, 0, 1),  # 1 beats 4
        ]
        table = compute_table([1, 2, 3, 4], results, names={1: "A", 2: "B", 3: "C", 4: "D"})
        self.assertEqual([row["club_id"] for row in table], [1, 2, 3, 4])
        leader = table[0]
        self.assertEqual((leader["played"], leader["won"], leader["points"], leader["gd"]), (2, 2, 6, 4))
        self.assertEqual(table[0]["form"], ["W", "W"])

    def test_points_deduction(self):
        table = compute_table([1, 2], [(1, 2, 1, 0)], deductions={1: 3})
        self.assertEqual(table[0]["club_id"], 1)  # same points (0) but better goal difference
        self.assertEqual(table[0]["points"], 0)


class ParserTests(unittest.TestCase):
    sample = [
        {
            "matchId": "9001",
            "timestamp": 1764968400,
            "clubs": {
                "111": {"goals": "2", "details": {"name": "Home FC"}},
                "222": {"goals": "1", "details": {"name": "Away FC"}},
            },
            "players": {
                "111": {
                    "1": {"playername": "Striker99", "goals": "2", "assists": "0", "rating": "8.90", "mom": "1", "pos": "forward"},
                    "2": {"playername": "Keeper1", "goals": "0", "rating": "6.5", "pos": "goalkeeper", "cleansheetsgk": "0"},
                },
                "222": {
                    "3": {"playername": "AwayMan", "goals": "1", "assists": "0", "rating": "7.1", "mom": "0"},
                },
            },
        }
    ]

    def test_parse(self):
        matches = parse_matches(self.sample)
        self.assertEqual(len(matches), 1)
        match = matches[0]
        self.assertEqual(match["match_id"], "9001")
        self.assertEqual(match["clubs"]["111"]["goals"], 2)
        striker = match["players"]["111"][0]
        self.assertEqual((striker["name"], striker["goals"], striker["rating"], striker["motm"]), ("Striker99", 2, 8.9, True))
        self.assertTrue(involves(match, "222", "111"))
        self.assertFalse(involves(match, "111", "333"))

    def test_accepts_single_match_and_junk(self):
        self.assertEqual(len(parse_matches(self.sample[0])), 1)
        self.assertEqual(parse_matches("nonsense"), [])
        self.assertEqual(parse_matches({"error": "x"}), [])


if __name__ == "__main__":
    unittest.main()
