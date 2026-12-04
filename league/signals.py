"""
Keeps drawn fixtures in step with the season's kick-off times.

If the admin changes a season's "Kick-off times" from 21:00,21:30 to
21:00,21:45 and saves, every scheduled league fixture at 21:30 moves to
21:45 by itself. Like a club secretary updating every printed fixture card
the moment the kick-off time changes, instead of only the template.

Loaded from LeagueConfig.ready() in apps.py.
"""
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from .models import Season
from .services.retime import apply_slot_change


@receiver(pre_save, sender=Season)
def remember_old_kickoff_times(sender, instance, raw=False, **kwargs):
    """Before saving, note what the kick-off times were in the database."""
    instance._old_kickoff_times = None
    if instance.pk and not raw:
        instance._old_kickoff_times = (
            Season.objects.filter(pk=instance.pk).values_list("kickoff_times", flat=True).first()
        )


@receiver(post_save, sender=Season)
def move_fixtures_to_new_times(sender, instance, created, raw=False, **kwargs):
    """After saving, move the fixtures if the kick-off times changed."""
    old = getattr(instance, "_old_kickoff_times", None)
    if raw or created or not old or old == instance.kickoff_times:
        return
    apply_slot_change(instance, old, instance.kickoff_times)