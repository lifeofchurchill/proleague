"""
Tests for club logo uploads (stored in the database, served at /crest/...).
Run with:  python manage.py test league
"""
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from league.models import Club, ClubCrest


def fake_logo(size=(900, 600), fmt="PNG"):
    """Make an image file in memory, like a logo someone would upload."""
    buffer = BytesIO()
    mode = "RGBA" if fmt == "PNG" else "RGB"
    Image.new(mode, size, (20, 120, 60)).save(buffer, format=fmt)
    return SimpleUploadedFile(f"logo.{fmt.lower()}", buffer.getvalue(), content_type=f"image/{fmt.lower()}")


class ClubLogoTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("boss", password="pw-12345", is_staff=True, is_superuser=True)
        self.client.force_login(user)
        self.club = Club.objects.create(name="Alpha FC", ea_club_id="111")
        self.url = reverse("admin:league_club_change", args=[self.club.id])

    def post_club(self, **extra):
        """Submit the club's admin page like a person clicking Save."""
        data = {"name": "Alpha FC", "short_name": "", "ea_club_id": "111", "platform": "common-gen5", "color": "#1f6feb"}
        data.update(extra)
        return self.client.post(self.url, data)

    def test_upload_is_resized_stored_and_served(self):
        response = self.post_club(crest_upload=fake_logo(fmt="JPEG"))
        self.assertEqual(response.status_code, 302)  # saved, back to the club list

        self.club.refresh_from_db()
        self.assertTrue(self.club.crest_version)
        stored = Image.open(BytesIO(bytes(self.club.crest.image)))
        self.assertEqual(stored.format, "PNG")
        self.assertLessEqual(max(stored.size), 256)

        served = self.client.get(self.club.crest_src)
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served["Content-Type"], "image/png")

        # The admin page shows the current logo
        self.assertContains(self.client.get(self.url), self.club.crest_src)

    def test_new_logo_gets_a_new_url(self):
        self.post_club(crest_upload=fake_logo(size=(300, 300)))
        self.club.refresh_from_db()
        first = self.club.crest_src
        self.post_club(crest_upload=fake_logo(size=(200, 100)))
        self.club.refresh_from_db()
        self.assertNotEqual(first, self.club.crest_src)
        self.assertEqual(ClubCrest.objects.count(), 1)  # replaced, not duplicated

    def test_remove_logo(self):
        self.post_club(crest_upload=fake_logo())
        self.post_club(remove_logo="on")
        self.club.refresh_from_db()
        self.assertEqual(self.club.crest_version, "")
        self.assertFalse(ClubCrest.objects.exists())

    def test_rejects_files_that_are_not_images(self):
        junk = SimpleUploadedFile("logo.png", b"definitely not an image", content_type="image/png")
        response = self.post_club(crest_upload=junk)
        self.assertEqual(response.status_code, 200)  # form shown again with an error
        self.club.refresh_from_db()
        self.assertEqual(self.club.crest_version, "")

    def test_unknown_logo_is_404(self):
        self.assertEqual(self.client.get(reverse("league:club_crest", args=[self.club.id, "abc123"])).status_code, 404)