"""
Serves club logos stored in the database.

URL: /crest/<club id>/<version>.png
The version changes whenever a new logo is uploaded, so the browser can keep
each logo cached for a year: a new logo simply gets a new URL.
"""
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_GET

from .models import ClubCrest


@require_GET
def club_crest(request, club_id, version):
    crest = ClubCrest.objects.filter(club_id=club_id).only("image").first()
    if crest is None:
        raise Http404("No logo for this club")
    response = HttpResponse(bytes(crest.image), content_type="image/png")
    response["Cache-Control"] = "public, max-age=31536000, immutable"  # cache for a year
    return response