"""
WSGI entry point. Vercel's Python runtime looks for a variable called `app`.
"""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()
app = application  # name Vercel expects
