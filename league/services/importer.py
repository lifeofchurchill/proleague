"""
Puts EA match data into the league: scores, player stats and integrity checks.

Match-night flow:
  1. Games are played (21:00 and 21:30 GMT).
  2. Someone runs the import (command, button or automatic URL).
  3. For every fixture still waiting for a result, we fetch the home club's
     recent EA matches and look for one against the away club, played around
     the scheduled kick-off.
  4. The score and every player's stats are saved.
  5. Every player EA lists is checked against that club's team sheet. Anyone
     not registered (or registered to another club) becomes an IntegrityIssue
     for the admin to decide on (award a forfeit, or dismiss).
"""
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..models import Fixture, ImportLog, IntegrityIssue, MatchRawData, PlayerMatchStat, RegisteredPlayer
from .ea_client import EAError, fetch_club_matches
from .ea_parser import involves

logger = logging.getLogger(__name__)


class ImportProblem(Exception):
    """A match can't be applied to a fixture (wrong clubs, already used, ...)."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def club_keys(fixture):
    """The two EA club IDs of a fixture, as strings."""
    return str(fixture.home.ea_club_id).strip(), str(fixture.away.ea_club_id).strip()


def match_time(match):
    """EA timestamp (unix seconds) -> aware datetime, or None."""
    if not match.get("timestamp"):
        return None
    return datetime.fromtimestamp(match["timestamp"], tz=dt_timezone.utc)


def in_window(match, fixture):
    """Was this EA match played close enough to the fixture's kick-off?"""
    played = match_time(match)
    if played is None:
        return False
    earliest = fixture.kickoff - timedelta(hours=settings.EA_MATCH_WINDOW_BEFORE_HOURS)
    latest = fixture.kickoff + timedelta(hours=settings.EA_MATCH_WINDOW_AFTER_HOURS)
    return earliest <= played <= latest


def candidates_from(matches, fixture, used_ids=(), ignore_window=False):
    """EA matches between the fixture's two clubs, oldest first."""
    home_key, away_key = club_keys(fixture)
    found = [
        m
        for m in matches
        if involves(m, home_key, away_key)
        and m["match_id"] not in used_ids
        and (ignore_window or in_window(m, fixture))
    ]
    return sorted(found, key=lambda m: m["timestamp"])


def describe(match, fixture):
    """A short summary of an EA match from the fixture's side (for the control room)."""
    home_key, away_key = club_keys(fixture)
    return {
        "match_id": match["match_id"],
        "time": match_time(match),
        "home_goals": match["clubs"].get(home_key, {}).get("goals"),
        "away_goals": match["clubs"].get(away_key, {}).get("goals"),
        "players": sum(len(rows) for rows in match["players"].values()),
        "in_window": in_window(match, fixture),
    }


# ---------------------------------------------------------------------------
# Writing results
# ---------------------------------------------------------------------------
@transaction.atomic
def apply_match(fixture, match, source="ea"):
    """
    Save one EA match as the result of `fixture`.
    Returns the list of NEW integrity issues it raised.
    Safe to run again on the same fixture: old stats are replaced.
    """
    home_key, away_key = club_keys(fixture)
    if not home_key or not away_key:
        raise ImportProblem("Both clubs need an EA club ID before results can be imported.")
    if not involves(match, home_key, away_key):
        raise ImportProblem("That EA match was not between these two clubs. Check both clubs' EA club IDs.")

    clash = Fixture.objects.filter(ea_match_id=match["match_id"]).exclude(pk=fixture.pk).first()
    if clash:
        raise ImportProblem(f"That EA match is already used for {clash}.")

    # 1) The score
    fixture.home_goals = match["clubs"][home_key]["goals"]
    fixture.away_goals = match["clubs"][away_key]["goals"]
    fixture.status = Fixture.PLAYED
    fixture.forfeited_by = None
    fixture.stats_count = True
    fixture.result_source = source
    fixture.ea_match_id = match["match_id"]
    fixture.imported_at = timezone.now()
    fixture.save()

    # Keep EA's full data for this match (EA itself forgets it after 10 games)
    if match.get("raw"):
        MatchRawData.objects.update_or_create(
            fixture=fixture, defaults={"ea_match_id": match["match_id"], "data": match["raw"]}
        )

    # Fill in each club's stadium from EA the first time we see it
    for club, key in ((fixture.home, home_key), (fixture.away, away_key)):
        stadium = match["clubs"][key].get("stadium", "")
        if stadium and not club.stadium:
            club.stadium = stadium[:80]
            club.save(update_fields=["stadium"])

    # 2) Start the player stats fresh (re-importing must not double count)
    fixture.player_stats.all().delete()
    fixture.integrity_issues.filter(status=IntegrityIssue.OPEN).delete()

    # Every PSN registered this season, keyed in lower case
    registered = {
        player.psn.strip().lower(): player
        for player in RegisteredPlayer.objects.filter(entry__season_id=fixture.season_id).select_related("entry__club")
    }

    stat_rows = []
    new_issues = []
    for club, key in ((fixture.home, home_key), (fixture.away, away_key)):
        seen = set()
        for p in match["players"].get(key, []):
            lookup = p["name"].lower()
            if not lookup or lookup in seen:
                continue
            seen.add(lookup)

            reg = registered.get(lookup)
            on_this_sheet = reg is not None and reg.entry.club_id == club.id
            stat_rows.append(
                PlayerMatchStat(
                    fixture=fixture,
                    club=club,
                    player=reg if on_this_sheet else None,
                    player_name=p["name"],
                    ea_player_id=p["ea_player_id"],
                    position=p["position"],
                    goals=p["goals"],
                    assists=p["assists"],
                    rating=p["rating"],
                    motm=p["motm"],
                    shots=p["shots"],
                    passes_made=p["passes_made"],
                    pass_attempts=p["pass_attempts"],
                    tackles_made=p["tackles_made"],
                    tackle_attempts=p["tackle_attempts"],
                    saves=p["saves"],
                    red_cards=p["red_cards"],
                    clean_sheet=p["clean_sheet"],
                )
            )

            # 3) Integrity check against the team sheets
            if on_this_sheet:
                continue
            if reg is None:
                issue_type, detail = IntegrityIssue.UNREGISTERED, "Not on any team sheet this season"
            else:
                issue_type, detail = IntegrityIssue.OTHER_CLUB, f"Registered to {reg.entry.club}"
            # get_or_create: an issue the admin already dismissed stays dismissed
            issue, created = IntegrityIssue.objects.get_or_create(
                fixture=fixture,
                club=club,
                player_name=p["name"],
                defaults={"issue_type": issue_type, "detail": detail},
            )
            if created:
                new_issues.append(issue)

    PlayerMatchStat.objects.bulk_create(stat_rows)
    return new_issues


@transaction.atomic
def award_forfeit(fixture, against_club, reason="", user=None):
    """`against_club` loses the match by the season's forfeit score (e.g. 3-0)."""
    if against_club.pk not in (fixture.home_id, fixture.away_id):
        raise ImportProblem("The forfeiting club must be the home or away club.")
    fixture.status = Fixture.FORFEIT
    fixture.forfeited_by = against_club
    fixture.stats_count = False  # nobody's stats count from a forfeited game
    fixture.result_source = "forfeit"
    if reason:
        fixture.notes = reason
    fixture.save()  # Fixture.save() fills in the forfeit score

    fixture.integrity_issues.filter(status=IntegrityIssue.OPEN, club=against_club).update(
        status=IntegrityIssue.FORFEIT, resolved_at=timezone.now(), resolved_by=user
    )


@transaction.atomic
def set_manual_score(fixture, home_goals, away_goals, home_pens=None, away_pens=None):
    """Admin typed the score in (keeps any player stats already imported)."""
    fixture.home_goals = home_goals
    fixture.away_goals = away_goals
    fixture.home_pens = home_pens  # Fixture.save() clears these unless the score is level
    fixture.away_pens = away_pens
    fixture.status = Fixture.PLAYED
    fixture.forfeited_by = None
    fixture.stats_count = True
    fixture.result_source = "manual"
    fixture.save()


@transaction.atomic
def clear_result(fixture):
    """Back to 'scheduled', as if the game was never imported."""
    fixture.player_stats.all().delete()
    fixture.integrity_issues.all().delete()
    MatchRawData.objects.filter(fixture=fixture).delete()
    fixture.status = Fixture.SCHEDULED
    fixture.home_goals = None
    fixture.away_goals = None
    fixture.home_pens = None
    fixture.away_pens = None
    fixture.forfeited_by = None
    fixture.stats_count = True
    fixture.result_source = ""
    fixture.ea_match_id = ""
    fixture.imported_at = None
    fixture.save()


# ---------------------------------------------------------------------------
# The automatic import
# ---------------------------------------------------------------------------
def pending_fixtures(season=None, now=None):
    """Fixtures that should have been played by now but have no result yet."""
    now = now or timezone.now()
    qs = Fixture.objects.filter(
        status=Fixture.SCHEDULED,
        ea_match_id="",
        # could have kicked off (teams sometimes start a bit early) ...
        kickoff__lte=now + timedelta(hours=settings.EA_MATCH_WINDOW_BEFORE_HOURS),
        # ... but not so long ago that EA has forgotten the match
        kickoff__gte=now - timedelta(days=7),
    )
    if season is not None:
        qs = qs.filter(season=season)
    return qs.select_related("home", "away", "season").order_by("kickoff", "id")


def _load_club(club):
    """Fetch one club's recent EA matches. Errors are returned, not raised."""
    try:
        return club.ea_club_id, fetch_club_matches(club.ea_club_id, club.platform)
    except EAError as exc:
        return club.ea_club_id, exc


def run_import(season=None, fixtures=None, trigger="command", ignore_window=False):
    """
    Import every pending fixture. Returns a summary dict:
    {"imported": 3, "issues": 1, "messages": ["Club A vs Club B: 2-1 imported", ...]}
    """
    fixtures = list(fixtures) if fixtures is not None else list(pending_fixtures(season))
    if not fixtures:
        message = "Nothing to import: no fixture is waiting for a result right now."
        ImportLog.objects.create(trigger=trigger, imported=0, ok=True, summary=message)
        return {"imported": 0, "issues": 0, "messages": [message]}

    used_ids = set(Fixture.objects.exclude(ea_match_id="").values_list("ea_match_id", flat=True))
    cache = {}

    # Fetch every home club's matches at the same time (much faster on match night)
    home_clubs = {f.home.ea_club_id: f.home for f in fixtures if f.home.ea_club_id}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for key, result in pool.map(_load_club, home_clubs.values()):
            cache[key] = result

    def matches_for(club):
        if club.ea_club_id not in cache:
            cache[club.ea_club_id] = _load_club(club)[1]
        return cache[club.ea_club_id]

    messages, imported, issue_count, ok = [], 0, 0, True

    # Oldest fixture first: if two clubs meet twice in a night, the earlier
    # EA match goes to the earlier fixture.
    for fixture in sorted(fixtures, key=lambda f: (f.kickoff, f.id)):
        label = f"{fixture.home} vs {fixture.away}"
        if not fixture.home.ea_club_id or not fixture.away.ea_club_id:
            messages.append(f"{label}: skipped – both clubs need an EA club ID.")
            continue

        found, errors = [], []
        for club in (fixture.home, fixture.away):  # try the away club if the home club's list fails
            result = matches_for(club)
            if isinstance(result, Exception):
                errors.append(f"{club}: {result}")
                continue
            found = candidates_from(result, fixture, used_ids, ignore_window)
            if found:
                break

        if not found:
            if errors:
                ok = False
                messages.append(f"{label}: EA request failed ({'; '.join(errors)}).")
            else:
                messages.append(f"{label}: no EA match found yet.")
            continue

        match = found[0]
        try:
            issues = apply_match(fixture, match, source="ea")
        except ImportProblem as exc:
            ok = False
            messages.append(f"{label}: {exc}")
            continue

        used_ids.add(match["match_id"])
        imported += 1
        issue_count += len(issues)
        line = f"{label}: {fixture.home_goals}-{fixture.away_goals} imported"
        if issues:
            names = ", ".join(issue.player_name for issue in issues)
            line += f" – {len(issues)} unregistered player(s) flagged: {names}"
        messages.append(line)

    ImportLog.objects.create(trigger=trigger, imported=imported, ok=ok, summary="\n".join(messages))
    logger.info("EA import (%s): %s imported", trigger, imported)
    return {"imported": imported, "issues": issue_count, "messages": messages}
