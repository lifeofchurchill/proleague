from django.apps import AppConfig


class LeagueConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "league"
    verbose_name = "League"

    def ready(self):
        # Switch on the signal that moves drawn fixtures when a season's
        # kick-off times are changed in the admin (see league/signals.py)
        from . import signals  # noqa: F401