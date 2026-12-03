"""
Database tables for the league.

How the pieces fit (real-world picture):
  Club            -> a Pro Clubs team. Lives across seasons (same EA club ID).
  ClubCrest       -> the club's uploaded logo (stored in the database).
  Season          -> Season 7, Season 8... Old seasons are never deleted, so
                     their table, fixtures and stats stay viewable forever.
  Cup             -> a cup competition inside a season (Super Cup, a knockout
                     cup...). Its games are fixtures with `cup` set, and they
                     never count towards the league table or league stats.
  SeasonTeam      -> "this club is taking part in this season" + its team sheet.
  RegisteredPlayer-> one PSN on a club's team sheet for one season.
  Fixture         -> one scheduled match (and its result once played).
  PlayerMatchStat -> one player's numbers in one match (from EA).
  IntegrityIssue  -> a player EA says played, who is NOT on that club's team sheet.
  MatchRawData    -> EA's full data for each imported match (kept for later stats).
  ImportLog       -> a record of every EA import run (handy on match night).

The league table and the leaderboards are NOT stored. They are calculated from
fixtures and player stats each time, so they are always correct.
"""
from datetime import datetime

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.urls import reverse
from django.utils import timezone

PLATFORM_CHOICES = [
    ("common-gen5", "PS5 / Xbox Series / PC"),
    ("nx", "Nintendo Switch"),
]

POSITION_CHOICES = [
    ("GK", "Goalkeeper"),
    ("DEF", "Defender"),
    ("MID", "Midfielder"),
    ("ATT", "Attacker"),
]
POSITION_CODES = {code for code, _ in POSITION_CHOICES}

hex_colour = RegexValidator(r"^#[0-9a-fA-F]{6}$", "Use a hex colour like #1f6feb")


class Season(models.Model):
    number = models.PositiveIntegerField(unique=True, help_text="7 for Season 7.")
    name = models.CharField(max_length=80, blank=True, help_text="Optional. Leave empty to show 'Season <number>'.")
    is_current = models.BooleanField(
        default=False, help_text="The season the home page shows. Ticking this un-ticks every other season."
    )
    is_finished = models.BooleanField(default=False, help_text="Tick when the season is over (shows the champion).")

    # Settings used when the fixtures are drawn
    start_date = models.DateField(null=True, blank=True, help_text="First match day.")
    match_weekdays = models.CharField(
        max_length=20, default="5,6", help_text="Match days, comma separated: 0=Mon 1=Tue 2=Wed 3=Thu 4=Fri 5=Sat 6=Sun."
    )
    kickoff_times = models.CharField(
        max_length=60,
        default="21:00,21:30",
        help_text="Kick-off slots each match day (24h, GMT), comma separated. Each slot holds one round.",
    )
    legs = models.PositiveSmallIntegerField(
        default=2,
        choices=[(1, "Play each team once"), (2, "Play each team twice (home and away)")],
    )
    back_to_back_legs = models.BooleanField(
        default=False, help_text="Two legs only: play both games against the same opponent on the same night."
    )

    # Rules
    forfeit_goals = models.PositiveSmallIntegerField(default=3, help_text="Forfeit score. 3 means the match is awarded 3-0.")
    rating_min_games = models.PositiveSmallIntegerField(
        default=3, help_text="Minimum games to appear in the average-rating leaderboard."
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-number"]

    def __str__(self):
        return self.display_name

    @property
    def display_name(self):
        return self.name or f"Season {self.number}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Only one season can be "current": switch the others off.
        if self.is_current:
            Season.objects.exclude(pk=self.pk).filter(is_current=True).update(is_current=False)

    def get_absolute_url(self):
        return reverse("league:season_home", args=[self.number])

    # -- helpers used by the fixture generator ------------------------------
    def weekday_list(self):
        return [int(part) for part in self.match_weekdays.split(",") if part.strip()]

    def kickoff_time_list(self):
        return [datetime.strptime(part.strip(), "%H:%M").time() for part in self.kickoff_times.split(",") if part.strip()]

    def clean(self):
        errors = {}
        try:
            days = self.weekday_list()
            if not days or any(day < 0 or day > 6 for day in days):
                raise ValueError
        except ValueError:
            errors["match_weekdays"] = "Use numbers 0-6 separated by commas, e.g. 5,6 for Saturday and Sunday."
        try:
            if not self.kickoff_time_list():
                raise ValueError
        except ValueError:
            errors["kickoff_times"] = "Use 24h times separated by commas, e.g. 21:00,21:30."
        if errors:
            raise ValidationError(errors)

    @classmethod
    def current(cls):
        """The season marked current, or the newest one if none is marked."""
        return cls.objects.filter(is_current=True).first() or cls.objects.first()


class Cup(models.Model):
    """
    A cup competition inside a season: Super Cup, a knockout cup, ...

    Its games are ordinary fixtures with `cup` set, so imports, integrity checks
    and forfeits work exactly like league games. They are kept out of the league
    table and the league leaderboards; each cup gets its own page instead.
    """

    season = models.ForeignKey(Season, on_delete=models.CASCADE, related_name="cups")
    name = models.CharField(max_length=60, help_text="e.g. Super Cup")
    order = models.PositiveSmallIntegerField(default=0, help_text="Position in the menu (lowest first).")

    class Meta:
        ordering = ["order", "id"]
        constraints = [models.UniqueConstraint(fields=["season", "name"], name="unique_cup_name_per_season")]

    def __str__(self):
        return f"{self.name} ({self.season})"

    def get_absolute_url(self):
        return reverse("league:cup", args=[self.season.number, self.pk])

    def final(self):
        """The cup's final: the fixture whose stage is 'Final' (None if not set up yet)."""
        return self.fixtures.filter(stage__iexact="final").select_related("home", "away").first()

    def winner(self):
        """The club that won the final, or None while it's undecided."""
        final = self.final()
        if final is None or final.winner_id is None:
            return None
        return final.home if final.winner_id == final.home_id else final.away


class Club(models.Model):
    name = models.CharField(max_length=80, unique=True)
    short_name = models.CharField(max_length=12, blank=True, help_text="Optional short name/initials for the badge.")
    ea_club_id = models.CharField(
        "EA club ID",
        max_length=20,
        blank=True,
        help_text="The club's ID on EA's servers. Needed for automatic result imports. "
        "Find it in the Control room > Find EA club ID.",
    )
    platform = models.CharField(max_length=20, choices=PLATFORM_CHOICES, default="common-gen5")
    stadium = models.CharField(
        max_length=80,
        blank=True,
        help_text="Home stadium. Filled in from EA automatically (import or sync_stadiums); type here to override.",
    )
    color = models.CharField(
        max_length=7, default="#1f6feb", validators=[hex_colour], help_text="Badge colour (hex), used when there's no logo."
    )
    # Changes every time a new logo is uploaded; empty = no logo.
    # It goes into the logo's URL so browsers fetch the new logo instead of a cached old one.
    crest_version = models.CharField(max_length=12, blank=True, default="", editable=False)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def crest_src(self):
        """URL of the uploaded logo, or "" when the club has none."""
        if not self.crest_version:
            return ""
        return reverse("league:club_crest", args=[self.pk, self.crest_version])

    @property
    def initials(self):
        if self.short_name:
            return self.short_name[:3].upper()
        words = [word for word in self.name.split() if word]
        return ("".join(word[0] for word in words[:2]) or "?").upper()

    def clean(self):
        self.ea_club_id = (self.ea_club_id or "").strip()
        if self.ea_club_id:
            if not self.ea_club_id.isdigit():
                raise ValidationError({"ea_club_id": "EA club IDs are numbers only."})
            clash = Club.objects.filter(ea_club_id=self.ea_club_id).exclude(pk=self.pk).first()
            if clash:
                raise ValidationError({"ea_club_id": f"{clash} already uses this EA club ID."})


class ClubCrest(models.Model):
    """
    A club's logo image, stored in the database (Neon).

    Why the database and not a file? Vercel can't keep uploaded files: its disk
    is wiped on every deploy. Why a separate table and not a column on Club?
    Club is loaded on almost every page (tables, fixtures, stats). Keeping the
    image bytes here means those pages never drag the images along; the image is
    only read when a browser actually asks for it.
    """

    club = models.OneToOneField(Club, on_delete=models.CASCADE, related_name="crest")
    image = models.BinaryField()  # small PNG, resized on upload (services/crests.py)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Logo of {self.club}"


class SeasonTeam(models.Model):
    """A club entered into a season. Its team sheet hangs off this."""

    season = models.ForeignKey(Season, on_delete=models.CASCADE, related_name="entries")
    club = models.ForeignKey(Club, on_delete=models.PROTECT, related_name="season_entries")
    points_deduction = models.IntegerField(default=0, help_text="Points taken off this club in this season.")
    deduction_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["club__name"]
        verbose_name = "season team (team sheet)"
        verbose_name_plural = "season teams (team sheets)"
        constraints = [models.UniqueConstraint(fields=["season", "club"], name="one_entry_per_club_per_season")]

    def __str__(self):
        return f"{self.club} – {self.season}"


class RegisteredPlayer(models.Model):
    """A PSN on a club's team sheet. EA imports are checked against these."""

    entry = models.ForeignKey(SeasonTeam, on_delete=models.CASCADE, related_name="players", verbose_name="team sheet")
    psn = models.CharField(
        "PSN / EA ID", max_length=40, help_text="Exactly as it shows in game. Capital letters don't matter."
    )
    display_name = models.CharField(max_length=60, blank=True, help_text="Optional nickname shown on the site.")
    position = models.CharField(max_length=3, choices=POSITION_CHOICES, blank=True)
    is_captain = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["psn"]
        verbose_name = "registered player"
        constraints = [models.UniqueConstraint(Lower("psn"), "entry", name="unique_psn_per_team_sheet")]

    def __str__(self):
        return self.psn

    @property
    def name(self):
        return self.display_name or self.psn

    def save(self, *args, **kwargs):
        self.psn = (self.psn or "").strip()
        super().save(*args, **kwargs)

    def clean(self):
        # A PSN can only be on ONE team sheet per season (stops players doubling up).
        if self.entry_id and self.psn:
            clash = (
                RegisteredPlayer.objects.filter(entry__season_id=self.entry.season_id, psn__iexact=self.psn.strip())
                .exclude(pk=self.pk)
                .select_related("entry__club")
                .first()
            )
            if clash:
                raise ValidationError({"psn": f"{clash.psn} is already registered to {clash.entry.club} this season."})


class Fixture(models.Model):
    SCHEDULED = "scheduled"
    PLAYED = "played"
    FORFEIT = "forfeit"
    POSTPONED = "postponed"
    VOID = "void"
    STATUS_CHOICES = [
        (SCHEDULED, "Scheduled"),
        (PLAYED, "Played"),
        (FORFEIT, "Forfeit (awarded)"),
        (POSTPONED, "Postponed"),
        (VOID, "Void / cancelled"),
    ]
    RESULT_STATUSES = (PLAYED, FORFEIT)

    SOURCE_CHOICES = [
        ("", "—"),
        ("ea", "EA import"),
        ("pasted", "Pasted EA data"),
        ("manual", "Entered by admin"),
        ("forfeit", "Forfeit"),
    ]

    season = models.ForeignKey(Season, on_delete=models.CASCADE, related_name="fixtures")
    # Empty = a league game. Set = a cup game (kept out of the league table).
    cup = models.ForeignKey(
        Cup, on_delete=models.CASCADE, null=True, blank=True, related_name="fixtures",
        help_text="Leave empty for a league game.",
    )
    stage = models.CharField(max_length=40, blank=True, help_text="Cup games only, e.g. Final, Semi-final.")
    round_number = models.PositiveSmallIntegerField(default=1)
    kickoff = models.DateTimeField()
    home = models.ForeignKey(Club, on_delete=models.PROTECT, related_name="home_fixtures")
    away = models.ForeignKey(Club, on_delete=models.PROTECT, related_name="away_fixtures")

    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=SCHEDULED)
    home_goals = models.PositiveSmallIntegerField(null=True, blank=True)
    away_goals = models.PositiveSmallIntegerField(null=True, blank=True)
    # Penalty shoot-out, for a cup game that is level after full time
    home_pens = models.PositiveSmallIntegerField(
        "home penalties", null=True, blank=True, help_text="Cup game level at full time: shoot-out score."
    )
    away_pens = models.PositiveSmallIntegerField("away penalties", null=True, blank=True)
    forfeited_by = models.ForeignKey(
        Club,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="For a forfeit: the club that LOSES the match.",
    )
    stats_count = models.BooleanField(
        default=True, help_text="Untick to keep this match's player stats out of the leaderboards (automatic for forfeits)."
    )

    result_source = models.CharField(max_length=10, choices=SOURCE_CHOICES, blank=True, default="")
    ea_match_id = models.CharField("EA match ID", max_length=30, blank=True, default="", db_index=True)
    imported_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, help_text="Shown publicly on the match page (e.g. reason for a forfeit).")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["kickoff", "id"]
        constraints = [
            # The same EA match can never be counted for two fixtures
            models.UniqueConstraint(fields=["ea_match_id"], condition=~Q(ea_match_id=""), name="unique_ea_match_id"),
        ]

    def __str__(self):
        when = timezone.localtime(self.kickoff).strftime("%a %d %b %H:%M") if self.kickoff else "?"
        return f"{self.home} vs {self.away} ({when})"

    def get_absolute_url(self):
        return reverse("league:match", args=[self.pk])

    @property
    def has_result(self):
        return self.status in self.RESULT_STATUSES and self.home_goals is not None and self.away_goals is not None

    @property
    def has_pens(self):
        """Level after full time and decided on penalties."""
        return (
            self.has_result
            and self.home_goals == self.away_goals
            and self.home_pens is not None
            and self.away_pens is not None
        )

    @property
    def winner_id(self):
        if not self.has_result:
            return None
        if self.home_goals != self.away_goals:
            return self.home_id if self.home_goals > self.away_goals else self.away_id
        if self.has_pens and self.home_pens != self.away_pens:
            return self.home_id if self.home_pens > self.away_pens else self.away_id
        return None

    @property
    def competition_label(self):
        """'Round 3' for a league game, 'Super Cup · Final' for a cup game."""
        if self.cup_id:
            return f"{self.cup.name} · {self.stage}" if self.stage else self.cup.name
        return f"Round {self.round_number}"

    def result_for(self, club_id):
        """'W', 'D' or 'L' from one club's point of view ('' if not played). Shoot-outs count."""
        if not self.has_result:
            return ""
        winner = self.winner_id
        if winner is None:
            return "D"
        return "W" if winner == club_id else "L"

    def clean(self):
        errors = {}
        if self.home_id and self.home_id == self.away_id:
            errors["away"] = "A club can't play itself."
        if self.status == self.PLAYED and (self.home_goals is None or self.away_goals is None):
            errors["home_goals"] = "Enter both scores for a played match."
        if self.status == self.FORFEIT and self.forfeited_by_id not in (self.home_id, self.away_id):
            errors["forfeited_by"] = "Pick the club that forfeits (must be the home or away club)."
        if self.cup_id and self.season_id and self.cup.season_id != self.season_id:
            errors["cup"] = "That cup belongs to a different season."
        if (self.home_pens is not None or self.away_pens is not None) and (
            self.home_goals is None or self.home_goals != self.away_goals
        ):
            errors["home_pens"] = "Penalties only apply when the score is level after full time."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        # A forfeit always gets the forfeit score (e.g. 3-0 to the other club)
        if self.status == self.FORFEIT and self.forfeited_by_id in (self.home_id, self.away_id):
            goals = self.season.forfeit_goals
            if self.forfeited_by_id == self.home_id:
                self.home_goals, self.away_goals = 0, goals
            else:
                self.home_goals, self.away_goals = goals, 0
        # Penalties only make sense for a finished game that is level
        level = self.status in self.RESULT_STATUSES and self.home_goals is not None and self.home_goals == self.away_goals
        if not level:
            self.home_pens = self.away_pens = None
        super().save(*args, **kwargs)


class MatchRawData(models.Model):
    """
    EA's complete data for an imported match, exactly as EA sent it.

    EA only keeps a club's last 10 matches, so this is our permanent copy: when
    more of EA's coded stats (shots on target, xG...) get decoded, old matches
    can show them too. Kept in its own table so fixture lists never load it.
    """

    fixture = models.OneToOneField(Fixture, on_delete=models.CASCADE, related_name="raw")
    ea_match_id = models.CharField(max_length=30, blank=True)
    data = models.JSONField()
    saved_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "raw EA match data"
        verbose_name_plural = "raw EA match data"

    def __str__(self):
        return f"EA data for {self.fixture}"


class PlayerMatchStat(models.Model):
    """One player's line in one match, as reported by EA."""

    fixture = models.ForeignKey(Fixture, on_delete=models.CASCADE, related_name="player_stats")
    club = models.ForeignKey(Club, on_delete=models.PROTECT, related_name="match_stats")
    player = models.ForeignKey(
        RegisteredPlayer, on_delete=models.SET_NULL, null=True, blank=True, related_name="match_stats"
    )
    player_name = models.CharField(max_length=40, help_text="Name exactly as EA reported it.")
    ea_player_id = models.CharField(max_length=30, blank=True)
    position = models.CharField(max_length=20, blank=True)

    goals = models.PositiveSmallIntegerField(default=0)
    assists = models.PositiveSmallIntegerField(default=0)
    rating = models.FloatField(null=True, blank=True)
    motm = models.BooleanField("MOTM", default=False)
    shots = models.PositiveSmallIntegerField(default=0)
    passes_made = models.PositiveSmallIntegerField(default=0)
    pass_attempts = models.PositiveSmallIntegerField(default=0)
    tackles_made = models.PositiveSmallIntegerField(default=0)
    tackle_attempts = models.PositiveSmallIntegerField(default=0)
    saves = models.PositiveSmallIntegerField(default=0)
    red_cards = models.PositiveSmallIntegerField(default=0)
    clean_sheet = models.BooleanField(default=False, help_text="Goalkeeper clean sheet.")

    class Meta:
        ordering = ["-rating", "player_name"]
        constraints = [
            models.UniqueConstraint(fields=["fixture", "club", "player_name"], name="one_stat_line_per_player_per_match")
        ]

    def __str__(self):
        return f"{self.player_name} ({self.club}) – {self.fixture}"


class IntegrityIssue(models.Model):
    """Raised when EA shows a player who is not on that club's team sheet."""

    UNREGISTERED = "unregistered"
    OTHER_CLUB = "other_club"
    TYPE_CHOICES = [
        (UNREGISTERED, "Not on any team sheet"),
        (OTHER_CLUB, "Registered to another club"),
    ]

    OPEN = "open"
    FORFEIT = "forfeit"
    DISMISSED = "dismissed"
    STATUS_CHOICES = [
        (OPEN, "Open – needs a decision"),
        (FORFEIT, "Forfeit awarded"),
        (DISMISSED, "Dismissed"),
    ]

    fixture = models.ForeignKey(Fixture, on_delete=models.CASCADE, related_name="integrity_issues")
    club = models.ForeignKey(Club, on_delete=models.CASCADE, related_name="integrity_issues")
    player_name = models.CharField(max_length=40)
    issue_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    detail = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["fixture", "club", "player_name"], name="one_issue_per_player_per_match")
        ]

    def __str__(self):
        return f"{self.player_name} ({self.club}) in {self.fixture}"


class ImportLog(models.Model):
    """One run of the EA importer, so you can see what happened on match night."""

    created_at = models.DateTimeField(auto_now_add=True)
    trigger = models.CharField(max_length=20, help_text="command, button, cron, paste")
    imported = models.PositiveIntegerField(default=0)
    ok = models.BooleanField(default=True)
    summary = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{timezone.localtime(self.created_at):%d %b %H:%M} – {self.imported} imported ({self.trigger})"
