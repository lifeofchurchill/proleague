"""
Fixture maths for the league: who plays who, and when.

This file has NO Django imports on purpose, so the logic can be tested on its
own (see league/tests/test_logic.py). The Django side that saves the fixtures
lives in services/fixtures.py.
"""
from datetime import datetime, timedelta


def round_robin(team_ids, legs=2, back_to_back=False):
    """
    Build the full list of rounds for a league.

    Returns a list of rounds; each round is a list of (home_id, away_id) pairs.
    Every team plays at most once per round.

    How it works (the "circle method" used by real leagues):
      - Line the teams up in a circle. Keep the first team fixed.
      - Pair team 1 with the last team, team 2 with the second-last, and so on.
      - Rotate everyone except the fixed team one place, and pair again.
      - After (n - 1) rotations every team has met every other team once.

    legs=2 adds the return fixtures (home and away swapped).
    back_to_back=True plays both legs on the same night (round 1 leg 1, then
    round 1 leg 2, ...). Otherwise all first legs are played before any second leg.
    """
    teams = list(team_ids)
    if len(teams) < 2:
        return []

    # With an odd number of teams we add a "bye" (None). Whoever is paired
    # with the bye simply sits that round out.
    if len(teams) % 2:
        teams.append(None)

    n = len(teams)
    rotation = teams[:]
    first_leg = []

    for round_index in range(n - 1):
        pairs = []
        for i in range(n // 2):
            a = rotation[i]
            b = rotation[n - 1 - i]
            if a is None or b is None:
                continue  # bye: no match for this team this round

            # Swap home/away on alternate rounds so nobody gets every home game
            if i == 0:
                home, away = (a, b) if round_index % 2 == 0 else (b, a)
            else:
                home, away = (a, b) if i % 2 == 1 else (b, a)
            pairs.append((home, away))
        first_leg.append(pairs)

        # Rotate: first team stays put, last team jumps into position 1
        rotation = [rotation[0], rotation[-1]] + rotation[1:-1]

    if legs < 2:
        return first_leg

    # Second leg = the same rounds with home and away swapped
    second_leg = [[(away, home) for home, away in pairs] for pairs in first_leg]

    if back_to_back:
        rounds = []
        for first, second in zip(first_leg, second_leg):
            rounds.append(first)
            rounds.append(second)
        return rounds

    return first_leg + second_leg


def build_slots(start_date, weekdays, kickoff_times, count):
    """
    Produce `count` kick-off datetimes (naive, local time), one per round.

    start_date    -> first possible match day (a date)
    weekdays      -> which days matches happen, Python style: 0=Mon ... 5=Sat, 6=Sun
    kickoff_times -> list of datetime.time, e.g. [21:00, 21:30] = 2 games a night

    Example: Sat & Sun at 21:00 and 21:30 gives 4 slots per weekend:
             Sat 21:00, Sat 21:30, Sun 21:00, Sun 21:30, next Sat 21:00 ...
    """
    if count <= 0:
        return []
    if not weekdays:
        raise ValueError("Pick at least one match day of the week.")
    if not kickoff_times:
        raise ValueError("Add at least one kick-off time.")

    days = set(weekdays)
    times = sorted(kickoff_times)
    slots = []
    day = start_date
    while len(slots) < count:
        if day.weekday() in days:
            for kickoff in times:
                slots.append(datetime.combine(day, kickoff))
                if len(slots) == count:
                    break
        day += timedelta(days=1)
    return slots
