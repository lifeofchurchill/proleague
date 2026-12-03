"""
Django admin setup. This is where the league admin:
  - adds clubs (with their EA club ID)
  - creates seasons and enters clubs into them
  - types or pastes each club's team sheet (PSNs)
  - fixes any result by hand if needed
The match-night tools (import, forfeits, integrity) are in the Control room (/control/).
"""
from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from .models import (
    POSITION_CODES,
    Club,
    Fixture,
    ImportLog,
    IntegrityIssue,
    PlayerMatchStat,
    RegisteredPlayer,
    Season,
    SeasonTeam,
)
from .services.crest import remove_crest, save_crest
from .services.importer import clear_result
from .services.seasons import start_next_season

admin.site.site_header = f"{settings.LEAGUE_NAME} – Admin"
admin.site.site_title = settings.LEAGUE_NAME
admin.site.index_title = "League management"
admin.site.site_url = "/control/"  # "View site" link goes to the Control room


# ---------------------------------------------------------------------------
# Seasons
# ---------------------------------------------------------------------------
class SeasonTeamInline(admin.TabularInline):
    model = SeasonTeam
    extra = 0
    fields = ("club", "points_deduction", "deduction_reason")
    autocomplete_fields = ("club",)
    show_change_link = True  # link to the team sheet page


@admin.register(Season)
class SeasonAdmin(admin.ModelAdmin):
    list_display = ("display_name", "number", "is_current", "is_finished", "start_date", "team_count", "fixture_count")
    list_filter = ("is_current", "is_finished")
    inlines = [SeasonTeamInline]
    actions = ["make_current", "start_next_with_players", "start_next_teams_only"]
    fieldsets = (
        (None, {"fields": ("number", "name", "is_current", "is_finished")}),
        (
            "Fixture draw settings",
            {
                "fields": ("start_date", "match_weekdays", "kickoff_times", "legs", "back_to_back_legs"),
                "description": "Used by Control room > Draw fixtures.",
            },
        ),
        ("Rules", {"fields": ("forfeit_goals", "rating_min_games")}),
    )

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .annotate(_teams=Count("entries", distinct=True), _fixtures=Count("fixtures", distinct=True))
        )

    @admin.display(description="Clubs", ordering="_teams")
    def team_count(self, obj):
        return obj._teams

    @admin.display(description="Fixtures", ordering="_fixtures")
    def fixture_count(self, obj):
        return obj._fixtures

    @admin.action(description="Make the selected season the current season")
    def make_current(self, request, queryset):
        if queryset.count() != 1:
            self.message_user(request, "Select exactly one season.", messages.ERROR)
            return
        season = queryset.first()
        season.is_current = True
        season.save()
        self.message_user(request, f"{season} is now the current season.")

    def _start_next(self, request, queryset, copy_players):
        if queryset.count() != 1:
            self.message_user(request, "Select exactly one season (the one that just ended).", messages.ERROR)
            return
        old = queryset.first()
        new = start_next_season(old, copy_players=copy_players)
        self.message_user(
            request, f"{new} created and set as current. {old} is archived and still viewable on the site."
        )

    @admin.action(description="Start the next season (copy clubs AND team sheets)")
    def start_next_with_players(self, request, queryset):
        self._start_next(request, queryset, copy_players=True)

    @admin.action(description="Start the next season (copy clubs only, empty team sheets)")
    def start_next_teams_only(self, request, queryset):
        self._start_next(request, queryset, copy_players=False)


# ---------------------------------------------------------------------------
# Clubs
# ---------------------------------------------------------------------------
class ClubForm(forms.ModelForm):
    """Club form with a logo upload box (the image is stored in the database)."""

    crest_upload = forms.ImageField(
        required=False,
        label="Upload logo",
        help_text="PNG or JPG, max 5 MB. It's resized automatically. Leave empty to keep the current logo.",
    )
    remove_logo = forms.BooleanField(required=False, label="Remove the current logo")

    class Meta:
        model = Club
        fields = "__all__"

    def clean_crest_upload(self):
        upload = self.cleaned_data.get("crest_upload")
        if upload and upload.size > 5 * 1024 * 1024:
            raise forms.ValidationError("That image is over 5 MB. Please use a smaller one.")
        return upload


def badge_html(club, size=28):
    """Small preview of a club's logo (or its coloured initials) for the admin."""
    if club.crest_src:
        return format_html('<img src="{}" style="width:{}px;height:{}px;object-fit:contain">', club.crest_src, size, size)
    return format_html(
        '<span style="display:inline-grid;place-items:center;width:{}px;height:{}px;border-radius:50%;'
        'background:{};color:#fff;font-weight:700;font-size:11px">{}</span>',
        size,
        size,
        club.color,
        club.initials,
    )


@admin.register(Club)
class ClubAdmin(admin.ModelAdmin):
    form = ClubForm
    list_display = ("badge", "name", "short_name", "ea_club_id", "platform")
    list_display_links = ("badge", "name")
    search_fields = ("name", "short_name", "ea_club_id")  # needed for autocomplete boxes
    list_filter = ("platform",)
    readonly_fields = ("current_logo",)
    fields = ("name", "short_name", "ea_club_id", "platform", "current_logo", "crest_upload", "remove_logo", "color")

    @admin.display(description="")
    def badge(self, obj):
        return badge_html(obj)

    @admin.display(description="Current logo")
    def current_logo(self, obj):
        if obj is None or not obj.pk:
            return "–"
        if not obj.crest_src:
            return format_html("{} &nbsp;No logo yet, the coloured initials are shown instead.", badge_html(obj, 48))
        return badge_html(obj, 96)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)  # save the club first so it has an ID
        if form.cleaned_data.get("remove_logo"):
            remove_crest(obj)
        upload = form.cleaned_data.get("crest_upload")
        if upload:
            save_crest(obj, upload)


# ---------------------------------------------------------------------------
# Team sheets
# ---------------------------------------------------------------------------
class RegisteredPlayerInline(admin.TabularInline):
    model = RegisteredPlayer
    extra = 0
    fields = ("psn", "display_name", "position", "is_captain")


class SeasonTeamForm(forms.ModelForm):
    """Adds a 'paste the whole team sheet' box to the season team page."""

    bulk_players = forms.CharField(
        required=False,
        label="Quick add players",
        widget=forms.Textarea(attrs={"rows": 10, "placeholder": "Striker_99\nKeeperGH, Kofi, GK\nMidMaestro, , MID"}),
        help_text=(
            "Paste the team sheet, one player per line. Each line is: PSN  or  PSN, nickname, position "
            "(GK / DEF / MID / ATT). Players already on this sheet are skipped."
        ),
    )

    class Meta:
        model = SeasonTeam
        fields = "__all__"

    def clean(self):
        cleaned = super().clean()
        season = cleaned.get("season")
        parsed, seen, errors = [], set(), []

        for line_number, line in enumerate((cleaned.get("bulk_players") or "").splitlines(), start=1):
            parts = [part.strip() for part in line.split(",")]
            psn = parts[0] if parts else ""
            if not psn:
                continue
            if psn.lower() in seen:
                errors.append(f"Line {line_number}: {psn} is listed twice.")
                continue
            seen.add(psn.lower())
            position = parts[2].upper() if len(parts) > 2 else ""
            if position and position not in POSITION_CODES:
                errors.append(f"Line {line_number}: position must be GK, DEF, MID or ATT (got '{position}').")
                continue
            parsed.append({"psn": psn, "display_name": parts[1] if len(parts) > 1 else "", "position": position})

        # The same PSN can't be on two clubs' sheets in one season
        if season and parsed:
            others = RegisteredPlayer.objects.filter(entry__season=season).select_related("entry__club")
            if self.instance.pk:
                others = others.exclude(entry=self.instance)
            taken = {player.psn.lower(): player.entry.club for player in others}
            for row in parsed:
                club = taken.get(row["psn"].lower())
                if club:
                    errors.append(f"{row['psn']} is already registered to {club} this season.")

        if errors:
            self.add_error("bulk_players", forms.ValidationError(errors))
        self.parsed_players = parsed
        return cleaned


@admin.register(SeasonTeam)
class SeasonTeamAdmin(admin.ModelAdmin):
    form = SeasonTeamForm
    list_display = ("club", "season", "player_count", "points_deduction")
    list_filter = ("season",)
    search_fields = ("club__name",)
    autocomplete_fields = ("club",)
    inlines = [RegisteredPlayerInline]
    fields = ("season", "club", "points_deduction", "deduction_reason", "bulk_players")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("club", "season").annotate(_players=Count("players"))

    @admin.display(description="Players", ordering="_players")
    def player_count(self, obj):
        return obj._players

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)  # saves the inline rows first
        rows = getattr(form, "parsed_players", [])
        if not rows:
            return
        entry = form.instance
        existing = {player.psn.lower() for player in entry.players.all()}
        new_players = [RegisteredPlayer(entry=entry, **row) for row in rows if row["psn"].lower() not in existing]
        RegisteredPlayer.objects.bulk_create(new_players)
        self.message_user(request, f"Added {len(new_players)} player(s) to {entry.club}'s team sheet.")


@admin.register(RegisteredPlayer)
class RegisteredPlayerAdmin(admin.ModelAdmin):
    list_display = ("psn", "display_name", "position", "is_captain", "club", "season")
    list_filter = ("entry__season", "entry__club", "position")
    search_fields = ("psn", "display_name")
    list_select_related = ("entry__club", "entry__season")

    @admin.display(ordering="entry__club__name")
    def club(self, obj):
        return obj.entry.club

    @admin.display(ordering="entry__season__number")
    def season(self, obj):
        return obj.entry.season


# ---------------------------------------------------------------------------
# Fixtures and results
# ---------------------------------------------------------------------------
class PlayerMatchStatInline(admin.TabularInline):
    model = PlayerMatchStat
    extra = 0
    fields = ("club", "player_name", "position", "goals", "assists", "rating", "motm", "clean_sheet", "red_cards")


class IntegrityIssueInline(admin.TabularInline):
    model = IntegrityIssue
    extra = 0
    fields = ("club", "player_name", "issue_type", "detail", "status")
    readonly_fields = ("club", "player_name", "issue_type", "detail")
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Fixture)
class FixtureAdmin(admin.ModelAdmin):
    list_display = ("kickoff", "round_number", "home", "score", "away", "status", "result_source", "open_issues", "tools")
    list_filter = ("season", "status", "round_number")
    search_fields = ("home__name", "away__name", "ea_match_id")
    date_hierarchy = "kickoff"
    autocomplete_fields = ("home", "away", "forfeited_by")
    readonly_fields = ("imported_at", "updated_at")
    inlines = [PlayerMatchStatInline, IntegrityIssueInline]
    actions = ["clear_results", "mark_postponed"]
    fieldsets = (
        (None, {"fields": ("season", "round_number", "kickoff", "home", "away")}),
        ("Result", {"fields": ("status", "home_goals", "away_goals", "forfeited_by", "stats_count", "notes")}),
        ("Import details", {"fields": ("result_source", "ea_match_id", "imported_at", "updated_at"), "classes": ("collapse",)}),
    )

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("home", "away", "season")
            .annotate(_open=Count("integrity_issues", filter=Q(integrity_issues__status=IntegrityIssue.OPEN)))
        )

    @admin.display(description="Score")
    def score(self, obj):
        if obj.home_goals is None or obj.away_goals is None:
            return "vs"
        return f"{obj.home_goals} – {obj.away_goals}"

    @admin.display(description="Issues", ordering="_open")
    def open_issues(self, obj):
        return format_html('<b style="color:#c62828">{} open</b>', obj._open) if obj._open else "–"

    @admin.display(description="")
    def tools(self, obj):
        return format_html('<a href="{}">Match tools →</a>', reverse("league:control_fixture", args=[obj.pk]))

    @admin.action(description="Clear result (back to scheduled, deletes imported stats)")
    def clear_results(self, request, queryset):
        for fixture in queryset:
            clear_result(fixture)
        self.message_user(request, f"Cleared {queryset.count()} result(s).")

    @admin.action(description="Mark as postponed")
    def mark_postponed(self, request, queryset):
        updated = queryset.filter(status=Fixture.SCHEDULED).update(status=Fixture.POSTPONED)
        self.message_user(request, f"{updated} fixture(s) postponed. Edit the kick-off time and set them back to Scheduled when rearranged.")


@admin.register(PlayerMatchStat)
class PlayerMatchStatAdmin(admin.ModelAdmin):
    list_display = ("player_name", "club", "fixture", "goals", "assists", "rating", "motm")
    list_filter = ("fixture__season", "club", "motm")
    search_fields = ("player_name",)
    list_select_related = ("club", "fixture__home", "fixture__away")


@admin.register(IntegrityIssue)
class IntegrityIssueAdmin(admin.ModelAdmin):
    list_display = ("created_at", "player_name", "club", "fixture", "issue_type", "status")
    list_filter = ("status", "issue_type", "fixture__season")
    search_fields = ("player_name", "club__name")
    list_select_related = ("club", "fixture__home", "fixture__away")
    actions = ["dismiss"]

    @admin.action(description="Dismiss selected issues (no action needed)")
    def dismiss(self, request, queryset):
        updated = queryset.filter(status=IntegrityIssue.OPEN).update(
            status=IntegrityIssue.DISMISSED, resolved_at=timezone.now(), resolved_by=request.user
        )
        self.message_user(request, f"Dismissed {updated} issue(s).")


@admin.register(ImportLog)
class ImportLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "trigger", "imported", "ok")
    list_filter = ("trigger", "ok")
    readonly_fields = ("created_at", "trigger", "imported", "ok", "summary")

    def has_add_permission(self, request):
        return False