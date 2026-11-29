"""
PD3 hardening tests for the core feature (Trip Logger & Fare Checker).

Run with:  python manage.py test
"""

import io
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.core.files.uploadedfile import SimpleUploadedFile
from django.template.loader import render_to_string
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import User

from .fare_check import recheck_trips
from .models import CommissionRate, Platform, Trip

PASSWORD = "Str0ng-Pass!2026"
TEMP_PRIVATE = tempfile.mkdtemp(prefix="rg-private-")


def png_upload(name="receipt.png"):
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), (200, 30, 60)).save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class HardeningBase(TestCase):
    def setUp(self):
        self.rider = User.objects.create_user("rider1", "rider1@example.com", PASSWORD)
        self.other = User.objects.create_user("rider2", "rider2@example.com", PASSWORD)
        self.admin = User.objects.create_user("admin1", "admin1@example.com", PASSWORD, role=User.Role.ADMIN)
        self.maxim = Platform.objects.get(code="MAXIM")

    def make_trip(self, rider=None, **extra):
        values = dict(
            rider=rider or self.rider, platform=self.maxim, service_type="RIDE",
            trip_date=timezone.localdate(), pickup_location="A", dropoff_location="B",
            gross_fare=Decimal("200"), commission_deducted=Decimal("30"), net_received=Decimal("170"),
        )
        values.update(extra)
        return Trip.objects.create(**values)

    def form_data(self, **overrides):
        data = {
            "platform": self.maxim.pk, "service_type": "RIDE", "trip_date": timezone.localdate().isoformat(),
            "pickup_location": "SM City Cebu", "dropoff_location": "IT Park", "distance_km": "5",
            "gross_fare": "200.00", "commission_deducted": "30.00", "other_deductions": "",
            "tips": "", "net_received": "170.00", "notes": "",
        }
        data.update(overrides)
        return data


@override_settings(PRIVATE_MEDIA_ROOT=TEMP_PRIVATE)
class ReceiptSecurityTests(HardeningBase):
    """ISS-02: receipts are encrypted at rest and only the owner or an admin can see them."""

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_PRIVATE, ignore_errors=True)

    def upload_trip(self):
        self.client.force_login(self.rider)
        data = self.form_data()
        data["receipt_photo"] = png_upload()
        self.client.post(reverse("trips:create"), data)
        return Trip.objects.get(rider=self.rider)

    def test_receipt_is_encrypted_on_disk(self):
        trip = self.upload_trip()
        with open(trip.receipt_photo.path, "rb") as fh:
            raw = fh.read()
        self.assertFalse(raw.startswith(b"\x89PNG"), "receipt must not be stored as a plain PNG")
        self.assertNotIn("media", trip.receipt_photo.path.replace("private_media", ""))

    def test_owner_can_view_receipt(self):
        trip = self.upload_trip()
        response = self.client.get(reverse("trips:receipt", args=[trip.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"\x89PNG"))
        self.assertEqual(response["Cache-Control"], "private, no-store")

    def test_other_rider_cannot_view_receipt(self):
        trip = self.upload_trip()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("trips:receipt", args=[trip.pk])).status_code, 404)

    def test_admin_can_view_receipt(self):
        trip = self.upload_trip()
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("trips:receipt", args=[trip.pk])).status_code, 200)

    def test_anonymous_redirected_from_receipt(self):
        trip = self.upload_trip()
        self.client.logout()
        response = self.client.get(reverse("trips:receipt", args=[trip.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])

    def test_deleting_trip_removes_receipt_file(self):
        trip = self.upload_trip()
        path = trip.receipt_photo.path
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("trips:delete", args=[trip.pk]))
        self.assertFalse(Trip.objects.exists())
        import os
        self.assertFalse(os.path.exists(path))


class RequestHardeningTests(HardeningBase):
    def test_get_on_delete_only_shows_confirmation(self):
        trip = self.make_trip()
        self.client.force_login(self.rider)
        response = self.client.get(reverse("trips:delete", args=[trip.pk]))
        self.assertContains(response, "Delete this trip?")
        self.assertTrue(Trip.objects.filter(pk=trip.pk).exists())

    def test_post_to_read_only_view_is_rejected(self):
        self.client.force_login(self.rider)
        self.assertEqual(self.client.post(reverse("trips:list")).status_code, 405)

    def test_csrf_token_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.rider)
        response = client.post(reverse("trips:create"), self.form_data())
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "Form expired", status_code=403)
        self.assertFalse(Trip.objects.exists())

    def test_unknown_trip_id_shows_custom_404(self):
        self.client.force_login(self.rider)
        response = self.client.get(reverse("trips:detail", args=[999999]))
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Page not found", status_code=404)
        self.assertNotContains(response, "Traceback", status_code=404)

    def test_non_numeric_id_does_not_crash(self):
        self.client.force_login(self.rider)
        response = self.client.get("/trips/abc/edit/")
        self.assertEqual(response.status_code, 404)

    def test_other_riders_trip_edit_is_404_and_unchanged(self):
        trip = self.make_trip(rider=self.other)
        self.client.force_login(self.rider)
        response = self.client.post(reverse("trips:edit", args=[trip.pk]), self.form_data(gross_fare="999"))
        self.assertEqual(response.status_code, 404)
        trip.refresh_from_db()
        self.assertEqual(trip.gross_fare, Decimal("200.00"))

    def test_user_input_is_escaped(self):
        trip = self.make_trip(notes="<script>alert('x')</script>")
        self.client.force_login(self.rider)
        response = self.client.get(reverse("trips:detail", args=[trip.pk]))
        self.assertNotContains(response, "<script>alert")
        self.assertContains(response, "&lt;script&gt;")

    def test_custom_500_page_renders_without_context(self):
        html = render_to_string("500.html")
        self.assertIn("Something went wrong", html)

    def test_trip_list_queries_do_not_grow_with_trips(self):
        for _ in range(3):
            self.make_trip()
        self.client.force_login(self.rider)
        with self.assertNumQueries(5) as ctx:
            self.client.get(reverse("trips:list"))
        for _ in range(7):
            self.make_trip()
        with self.assertNumQueries(len(ctx.captured_queries)):
            self.client.get(reverse("trips:list"))

    def test_successful_create_redirects_after_post(self):
        self.client.force_login(self.rider)
        response = self.client.post(reverse("trips:create"), self.form_data())
        self.assertEqual(response.status_code, 302)  # POST/redirect/GET: refresh cannot resubmit
        self.assertEqual(Trip.objects.count(), 1)


class DatabaseConstraintTests(HardeningBase):
    """Bad records are rejected by PostgreSQL even when forms are bypassed."""

    def assert_rejected(self, **values):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_trip(**values)

    def test_commission_above_gross_rejected(self):
        self.assert_rejected(gross_fare=Decimal("100"), commission_deducted=Decimal("150"))

    def test_negative_amount_rejected(self):
        self.assert_rejected(net_received=Decimal("-1"))

    def test_zero_gross_rejected(self):
        self.assert_rejected(gross_fare=Decimal("0"), commission_deducted=Decimal("0"))

    def test_rate_percent_over_100_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            CommissionRate.objects.create(
                platform=self.maxim, service_type="RIDE", commission_percent=Decimal("150"),
                effective_from=timezone.localdate(), source_note="test source",
            )

    def test_invalid_role_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user("x", "x@example.com", PASSWORD, role="SUPERHERO")

    def test_platform_with_trips_cannot_be_deleted(self):
        from django.db.models import ProtectedError
        self.make_trip()
        with self.assertRaises(ProtectedError):
            self.maxim.delete()


class RateRulesTests(HardeningBase):
    """ISS-01 and ISS-03."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def rate_data(self, **overrides):
        data = {"platform": self.maxim.pk, "service_type": "RIDE", "commission_percent": "15",
                "effective_from": (timezone.localdate() - timedelta(days=10)).isoformat(),
                "source_note": "Maxim driver announcement", "source_url": "", "is_verified": ""}
        data.update(overrides)
        return data

    def test_source_note_required(self):
        response = self.client.post(reverse("adminpanel:rate_create"), self.rate_data(source_note="x"))
        self.assertContains(response, "at least 10 characters")
        self.assertFalse(CommissionRate.objects.exists())

    def test_verified_rate_needs_source_link(self):
        response = self.client.post(reverse("adminpanel:rate_create"), self.rate_data(is_verified="on"))
        self.assertContains(response, "Add a link to the official source")
        self.assertFalse(CommissionRate.objects.exists())

    def test_unverified_rate_warning_shown_to_rider(self):
        self.client.post(reverse("adminpanel:rate_create"), self.rate_data())
        trip = self.make_trip()
        self.client.force_login(self.rider)
        response = self.client.get(reverse("trips:detail", args=[trip.pk]))
        self.assertContains(response, "has not been verified")

    def test_recheck_only_touches_trips_from_effective_date(self):
        old = self.make_trip(trip_date=timezone.localdate() - timedelta(days=30), commission_deducted=Decimal("60"),
                             net_received=Decimal("140"))
        new = self.make_trip(commission_deducted=Decimal("60"), net_received=Decimal("140"))
        old_checked = old.checked_at
        CommissionRate.objects.create(platform=self.maxim, service_type="RIDE", commission_percent=Decimal("15"),
                                      effective_from=timezone.localdate() - timedelta(days=10), source_note="test source")
        count = recheck_trips(self.maxim, "RIDE", since=timezone.localdate() - timedelta(days=10))
        self.assertEqual(count, 1)
        old.refresh_from_db()
        new.refresh_from_db()
        self.assertEqual(old.checked_at, old_checked)
        self.assertEqual(old.check_status, Trip.CheckStatus.NO_RATE)
        self.assertEqual(new.check_status, Trip.CheckStatus.FLAGGED)
