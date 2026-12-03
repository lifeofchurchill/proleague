"""
The Control room: staff-only pages for match night.

  /control/                 dashboard: import button, games waiting for results, issues
  /control/fixtures/draw/   draw the season's fixtures
  /control/fixture/<id>/    tools for one match: fetch from EA, paste EA JSON,
                            type a score, award a forfeit, reschedule, clear
  /control/integrity/       unregistered players flagged by the importer
  /control/find-club/       look up a club's EA club ID
  /control/cron-import/     secret URL a free cron service can hit to auto-import

Staff log in at /admin/ (same account as the Django admin).
"""
import json
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from .forms import GenerateFixturesForm, ManualScoreForm, NewSeasonForm
from .models import PLATFORM_CHOICES, Fixture, ImportLog, IntegrityIssue, RegisteredPlayer, Season
from .services import importer
from .services.ea_client import EAError, fetch_club_matches, matches_url, search_clubs, search_url
from .services.ea_parser import parse_matches
from .services.fixtures import FixtureError, generate_fixtures
from .services.seasons import start_next_season


def _first_match_day(season):
    """Next date (from today) that is one of the season's match days."""
    day = timezone.localdate()
    try:
        weekdays = set(season.weekday_list()) or {5}
    except ValueError:
        weekdays = {5}
    for _ in range(14):
        if day.weekday() in weekdays:
            return day
        day += timedelta(days=1)
    return timezone.localdate()


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
@staff_member_required
def dashboard(request):
    season = Season.current()

    if request.method == "POST" and request.POST.get("action") == "import_all":
        summary = importer.run_import(season=season, trigger="button")
        level = messages.SUCCESS if summary["imported"] else messages.INFO
        for line in summary["messages"]:
            messages.add_message(request, level, line)
        return redirect("league:control")

    context = {"season": season, "logs": ImportLog.objects.all()[:6], "new_season_form": NewSeasonForm()}
    if season:
        now = timezone.now()
        fixtures = season.fixtures.select_related("home", "away", "cup")
        context.update(
            {
                "awaiting": fixtures.filter(status=Fixture.SCHEDULED, kickoff__lte=now).order_by("kickoff", "id"),
                "upcoming": fixtures.filter(status=Fixture.SCHEDULED, kickoff__gt=now).order_by("kickoff", "id")[:10],
                "postponed": fixtures.filter(status=Fixture.POSTPONED).order_by("kickoff", "id"),
                "open_issues": IntegrityIssue.objects.filter(fixture__season=season, status=IntegrityIssue.OPEN)
                .select_related("fixture__home", "fixture__away", "club"),
                "entries": season.entries.select_related("club").annotate(n_players=Count("players")),
                "player_count": RegisteredPlayer.objects.filter(entry__season=season).count(),
                "fixture_count": fixtures.count(),
                "played_count": fixtures.filter(status__in=Fixture.RESULT_STATUSES).count(),
                "cups": list(season.cups.all()),
            }
        )
    return render(request, "league/control/dashboard.html", context)


# ---------------------------------------------------------------------------
# Draw fixtures
# ---------------------------------------------------------------------------
@staff_member_required
def generate(request):
    season = Season.current()
    if season is None:
        messages.error(request, "Create a season first (Admin > Seasons > Add).")
        return redirect("league:control")

    form = GenerateFixturesForm(
        request.POST or None,
        initial={"start_date": season.start_date or _first_match_day(season), "shuffle": True},
    )
    if request.method == "POST" and form.is_valid():
        try:
            created, rounds = generate_fixtures(
                season,
                start_date=form.cleaned_data["start_date"],
                shuffle=form.cleaned_data["shuffle"],
                replace=form.cleaned_data["replace"],
            )
        except FixtureError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Drew {created} fixtures over {rounds} rounds for {season}.")
            return redirect("league:season_fixtures", number=season.number)

    return render(
        request,
        "league/control/generate.html",
        {
            "season": season,
            "form": form,
            # League games only: the draw never touches cup games
            "existing": season.fixtures.filter(cup__isnull=True).count(),
            "club_count": season.entries.count(),
            "has_results": season.fixtures.filter(cup__isnull=True, status__in=Fixture.RESULT_STATUSES).exists(),
        },
    )


# ---------------------------------------------------------------------------
# One match
# ---------------------------------------------------------------------------
def _live_matches(fixture):
    """Fetch EA matches between the two clubs (home club first, then away)."""
    home_key, away_key = importer.club_keys(fixture)
    if not home_key or not away_key:
        raise importer.ImportProblem("Both clubs need an EA club ID first (Admin > Clubs).")
    matches = fetch_club_matches(fixture.home.ea_club_id, fixture.home.platform)
    found = importer.candidates_from(matches, fixture, ignore_window=True)
    if not found:
        matches = fetch_club_matches(fixture.away.ea_club_id, fixture.away.platform)
        found = importer.candidates_from(matches, fixture, ignore_window=True)
    return found


def _describe_all(matches, fixture):
    """Summaries for the template, newest first, marking matches used elsewhere."""
    used = {
        f.ea_match_id: f
        for f in Fixture.objects.filter(ea_match_id__in=[m["match_id"] for m in matches])
        .exclude(pk=fixture.pk)
        .select_related("home", "away")
    }
    items = []
    for match in sorted(matches, key=lambda m: -m["timestamp"]):
        item = importer.describe(match, fixture)
        item["used_by"] = used.get(match["match_id"])
        items.append(item)
    return items


def _report(request, fixture, issues):
    messages.success(request, f"Saved: {fixture.home} {fixture.home_goals}-{fixture.away_goals} {fixture.away}.")
    if issues:
        names = ", ".join(issue.player_name for issue in issues)
        messages.warning(request, f"{len(issues)} player(s) not on the team sheet: {names}. Decide below.")


@staff_member_required
def fixture_tools(request, pk):
    fixture = get_object_or_404(Fixture.objects.select_related("home", "away", "season", "forfeited_by", "cup"), pk=pk)
    candidates, candidate_mode, pasted = None, "", ""
    score_form = ManualScoreForm(
        initial={
            "home_goals": fixture.home_goals or 0,
            "away_goals": fixture.away_goals or 0,
            "home_pens": fixture.home_pens,
            "away_pens": fixture.away_pens,
        }
    )

    if request.method == "POST":
        action = request.POST.get("action", "")
        try:
            if action == "fetch":
                # Ask EA (from the server) for recent matches between the two clubs
                found = _live_matches(fixture)
                if found:
                    candidates, candidate_mode = _describe_all(found, fixture), "fetch"
                else:
                    messages.info(request, "EA has no recent match between these two clubs.")

            elif action == "use":
                match_id = request.POST.get("match_id", "")
                match = next((m for m in _live_matches(fixture) if m["match_id"] == match_id), None)
                if match is None:
                    messages.error(request, "That EA match is no longer in EA's list. Try the paste option.")
                else:
                    _report(request, fixture, importer.apply_match(fixture, match, source="ea"))
                    return redirect("league:control_fixture", pk=fixture.pk)

            elif action == "paste":
                # Admin opened the EA link in their own browser and pasted the page here
                pasted = request.POST.get("payload", "").strip()
                matches = importer.candidates_from(parse_matches(json.loads(pasted)), fixture, ignore_window=True)
                match_id = request.POST.get("match_id", "").strip()
                if match_id:
                    matches = [m for m in matches if m["match_id"] == match_id]
                if not matches:
                    messages.error(request, "No match between these two clubs in that data. Did you open the right club's link?")
                elif len(matches) > 1:
                    candidates, candidate_mode = _describe_all(matches, fixture), "paste"
                    messages.info(request, "That data has several games between these clubs. Pick the right one below.")
                else:
                    issues = importer.apply_match(fixture, matches[0], source="pasted")
                    ImportLog.objects.create(trigger="paste", imported=1, summary=f"{fixture}: pasted EA data")
                    _report(request, fixture, issues)
                    return redirect("league:control_fixture", pk=fixture.pk)

            elif action == "manual":
                score_form = ManualScoreForm(request.POST)
                if score_form.is_valid():
                    data = score_form.cleaned_data
                    importer.set_manual_score(
                        fixture, data["home_goals"], data["away_goals"], data.get("home_pens"), data.get("away_pens")
                    )
                    messages.success(request, "Score saved.")
                    return redirect("league:control_fixture", pk=fixture.pk)

            elif action == "forfeit":
                loser = fixture.home if request.POST.get("against") == "home" else fixture.away
                importer.award_forfeit(fixture, loser, reason=request.POST.get("reason", "").strip(), user=request.user)
                messages.success(request, f"Forfeit: {loser} lose {fixture.home_goals}-{fixture.away_goals}.")
                return redirect("league:control_fixture", pk=fixture.pk)

            elif action == "reschedule":
                when = parse_datetime(request.POST.get("kickoff", ""))
                if when is None:
                    messages.error(request, "Pick a date and time.")
                else:
                    fixture.kickoff = timezone.make_aware(when) if timezone.is_naive(when) else when
                    fixture.status = Fixture.SCHEDULED
                    fixture.save(update_fields=["kickoff", "status", "updated_at"])
                    messages.success(request, "New kick-off time saved.")
                    return redirect("league:control_fixture", pk=fixture.pk)

            elif action == "postpone":
                fixture.status = Fixture.POSTPONED
                fixture.save(update_fields=["status", "updated_at"])
                messages.success(request, "Marked as postponed.")
                return redirect("league:control_fixture", pk=fixture.pk)

            elif action == "clear":
                importer.clear_result(fixture)
                messages.success(request, "Result cleared. The fixture is back to scheduled.")
                return redirect("league:control_fixture", pk=fixture.pk)

        except EAError as exc:
            messages.error(request, f"EA didn't answer ({exc}). Open the EA link below in your browser and paste the data instead.")
        except importer.ImportProblem as exc:
            messages.error(request, str(exc))
        except json.JSONDecodeError:
            pasted = ""
            messages.error(request, "That isn't valid EA data. Open the link, select everything on the page, copy and paste it.")

    ea_links = []
    for club in (fixture.home, fixture.away):
        if club.ea_club_id:
            for match_type in settings.EA_MATCH_TYPES:
                ea_links.append({"club": club, "type": match_type, "url": matches_url(club.ea_club_id, club.platform, match_type)})

    return render(
        request,
        "league/control/fixture.html",
        {
            "season": fixture.season,
            "fixture": fixture,
            "candidates": candidates,
            "candidate_mode": candidate_mode,
            "pasted": pasted,
            "score_form": score_form,
            "ea_links": ea_links,
            "issues": fixture.integrity_issues.select_related("club"),
            "lines": fixture.player_stats.select_related("club").order_by("club_id", "-rating"),
            "kickoff_value": timezone.localtime(fixture.kickoff).strftime("%Y-%m-%dT%H:%M"),
        },
    )


# ---------------------------------------------------------------------------
# Integrity issues
# ---------------------------------------------------------------------------
@staff_member_required
def integrity(request):
    season = Season.current()

    if request.method == "POST":
        issue = get_object_or_404(IntegrityIssue.objects.select_related("fixture", "club"), pk=request.POST.get("issue"))
        action = request.POST.get("action")
        if action == "forfeit":
            reason = f"{issue.club} fielded an ineligible player ({issue.player_name})."
            importer.award_forfeit(issue.fixture, issue.club, reason=reason, user=request.user)
            messages.success(request, f"Forfeit awarded against {issue.club}.")
        elif action == "dismiss":
            issue.status = IntegrityIssue.DISMISSED
            issue.resolved_at = timezone.now()
            issue.resolved_by = request.user
            issue.save()
            messages.success(request, f"Dismissed: {issue.player_name}.")
        elif action == "reopen":
            issue.status = IntegrityIssue.OPEN
            issue.resolved_at = None
            issue.resolved_by = None
            issue.save()
        return redirect("league:control_integrity")

    issues = IntegrityIssue.objects.select_related("fixture__home", "fixture__away", "club", "resolved_by")
    if season:
        issues = issues.filter(fixture__season=season)
    return render(
        request,
        "league/control/integrity.html",
        {
            "season": season,
            "open_issues": [i for i in issues if i.status == IntegrityIssue.OPEN],
            "closed_issues": [i for i in issues if i.status != IntegrityIssue.OPEN][:50],
        },
    )


# ---------------------------------------------------------------------------
# Find a club's EA ID
# ---------------------------------------------------------------------------
@staff_member_required
def find_club(request):
    query = request.GET.get("q", "").strip()
    platform = request.GET.get("platform") or settings.EA_DEFAULT_PLATFORM
    results, error = [], ""
    if query:
        try:
            results = search_clubs(query, platform)
        except EAError as exc:
            error = str(exc)
    return render(
        request,
        "league/control/find_club.html",
        {
            "season": Season.current(),
            "q": query,
            "platform": platform,
            "platforms": PLATFORM_CHOICES,
            "results": results,
            "error": error,
            "browser_url": search_url(query, platform) if query else "",
        },
    )


# ---------------------------------------------------------------------------
# New season
# ---------------------------------------------------------------------------
@staff_member_required
@require_POST
def new_season(request):
    season = Season.current()
    form = NewSeasonForm(request.POST)
    if season is None:
        messages.error(request, "There is no season yet. Create one in the admin.")
    elif not form.is_valid():
        messages.error(request, "Tick the confirmation box to start a new season.")
    else:
        new = start_next_season(season, copy_players=form.cleaned_data["copy_players"])
        messages.success(
            request,
            f"{new} is live. {season} is archived (still viewable). Next: check the team sheets, then draw the fixtures.",
        )
    return redirect("league:control")


# ---------------------------------------------------------------------------
# Automatic import URL (for a free cron service like cron-job.org)
# ---------------------------------------------------------------------------
def cron_import(request):
    key = request.GET.get("key", "")
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        key = key or auth[7:]
    if not settings.IMPORT_KEY or not constant_time_compare(key, settings.IMPORT_KEY):
        return HttpResponseForbidden("Wrong or missing key.")
    summary = importer.run_import(season=Season.current(), trigger="cron")
    return JsonResponse(summary)
