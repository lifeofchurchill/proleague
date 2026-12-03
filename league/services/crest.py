"""
Club logo uploads.

Every uploaded logo is:
  1. opened with Pillow (this also proves it really is an image),
  2. turned the right way up (phone photos are often stored sideways),
  3. shrunk to fit inside 256 x 256 (badges are tiny; a 3 MB phone photo
     would make every page slow on mobile data),
  4. saved as PNG, which keeps transparent backgrounds.
"""
import hashlib
from io import BytesIO

from PIL import Image, ImageOps

from ..models import ClubCrest

MAX_SIZE = 256  # pixels, longest side


def process_crest(uploaded_file):
    """Uploaded image file -> small PNG bytes."""
    uploaded_file.seek(0)
    image = Image.open(uploaded_file)
    image = ImageOps.exif_transpose(image)  # fix sideways phone photos
    image = image.convert("RGBA")  # RGBA = colours + transparency
    image.thumbnail((MAX_SIZE, MAX_SIZE), Image.Resampling.LANCZOS)  # shrink, keep proportions
    output = BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


def save_crest(club, uploaded_file):
    """Store a new logo for `club` (replaces the old one)."""
    data = process_crest(uploaded_file)
    ClubCrest.objects.update_or_create(club=club, defaults={"image": data})
    # A short fingerprint of the image; it changes whenever the logo changes
    club.crest_version = hashlib.sha1(data).hexdigest()[:10]
    club.save(update_fields=["crest_version"])


def remove_crest(club):
    """Delete the club's logo; the coloured initials badge shows again."""
    ClubCrest.objects.filter(club=club).delete()
    club.crest_version = ""
    club.save(update_fields=["crest_version"])