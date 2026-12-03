from django.conf import settings


def league(request):
    """Values every template can use."""
    from .models import Season  # imported here so settings load before models

    return {
        "league_name": settings.LEAGUE_NAME,
        # A function, so the database is only asked when a page actually uses it
        "all_seasons": lambda: list(Season.objects.all()),
    }
