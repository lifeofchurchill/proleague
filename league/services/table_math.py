"""
League table maths. No Django imports, so it can be tested on its own.

The table is never stored in the database. It is worked out from the results
every time a page loads, so it can never get "out of sync": fix a score and the
table fixes itself.
"""

WIN_POINTS = 3
DRAW_POINTS = 1


def compute_table(team_ids, results, deductions=None, names=None, form_length=5):
    """
    team_ids   -> every club id taking part this season
    results    -> (home_id, away_id, home_goals, away_goals) tuples, oldest first
    deductions -> {club_id: points to take away} (e.g. a punishment)
    names      -> {club_id: name} used only as the very last tie-breaker

    Returns one dict per club, already sorted and numbered (row["position"]).
    Order: points, then goal difference, then goals scored, then wins, then name.
    """
    deductions = deductions or {}
    names = names or {}

    rows = {
        team_id: {
            "club_id": team_id,
            "played": 0,
            "won": 0,
            "drawn": 0,
            "lost": 0,
            "gf": 0,  # goals for
            "ga": 0,  # goals against
            "points": 0,
            "form": [],  # W / D / L, oldest first
        }
        for team_id in team_ids
    }

    for home, away, home_goals, away_goals in results:
        # Skip anything that isn't a finished match between two teams in this season
        if home not in rows or away not in rows:
            continue
        if home_goals is None or away_goals is None:
            continue

        # Update both teams from their own point of view
        for club, scored, conceded in ((home, home_goals, away_goals), (away, away_goals, home_goals)):
            row = rows[club]
            row["played"] += 1
            row["gf"] += scored
            row["ga"] += conceded
            if scored > conceded:
                row["won"] += 1
                row["points"] += WIN_POINTS
                row["form"].append("W")
            elif scored == conceded:
                row["drawn"] += 1
                row["points"] += DRAW_POINTS
                row["form"].append("D")
            else:
                row["lost"] += 1
                row["form"].append("L")

    table = []
    for row in rows.values():
        row["deduction"] = deductions.get(row["club_id"], 0)
        row["points"] -= row["deduction"]
        row["gd"] = row["gf"] - row["ga"]
        row["form"] = row["form"][-form_length:]  # only the last few games
        table.append(row)

    table.sort(
        key=lambda r: (
            -r["points"],
            -r["gd"],
            -r["gf"],
            -r["won"],
            str(names.get(r["club_id"], r["club_id"])).lower(),
        )
    )
    for position, row in enumerate(table, start=1):
        row["position"] = position
    return table
