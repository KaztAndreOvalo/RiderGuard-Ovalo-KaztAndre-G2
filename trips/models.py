from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from .storage import receipt_storage


class ServiceType(models.TextChoices):
    RIDE = "RIDE", "Ride-hailing"
    DELIVERY = "DELIVERY", "Parcel delivery"
    FOOD = "FOOD", "Food delivery"


class Platform(models.Model):
    """A ride-hailing / delivery platform such as Maxim, MoveIt or Grab."""

    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=60, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class CommissionRate(models.Model):
    """Reference commission rate for a platform and service, used by the Fare Checker."""

    # PROTECT: a platform with rate history cannot be deleted (deactivate it instead).
    platform = models.ForeignKey(Platform, on_delete=models.PROTECT, related_name="commission_rates")
    service_type = models.CharField(max_length=10, choices=ServiceType.choices)
    commission_percent = models.DecimalField(
        max_digits=5, decimal_places=2,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
        help_text="Percentage of the gross fare the platform keeps.",
    )
    effective_from = models.DateField(help_text="Date this rate started applying.")
    source_note = models.CharField(
        max_length=200,
        help_text="Where this rate comes from (e.g. platform announcement, LTFRB memo).",
    )
    source_url = models.URLField(blank=True, help_text="Link to the published source, if online.")
    is_verified = models.BooleanField(
        default=False,
        help_text="Tick only after checking the rate against the platform's official published source.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="commission_rates_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["platform__name", "service_type", "-effective_from"]
        constraints = [
            models.UniqueConstraint(
                fields=["platform", "service_type", "effective_from"],
                name="unique_rate_per_platform_service_date",
            ),
            models.CheckConstraint(
                condition=models.Q(commission_percent__gte=0) & models.Q(commission_percent__lte=100),
                name="rate_percent_between_0_and_100",
            ),
        ]

    def __str__(self):
        return f"{self.platform} {self.get_service_type_display()} {self.commission_percent}% (from {self.effective_from})"


class Trip(models.Model):
    """One trip or delivery logged by a rider, with its fare breakdown."""

    rider = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="trips")
    platform = models.ForeignKey(Platform, on_delete=models.PROTECT, related_name="trips")
    service_type = models.CharField(max_length=10, choices=ServiceType.choices, default=ServiceType.RIDE)
    trip_date = models.DateField()
    pickup_location = models.CharField(max_length=120)
    dropoff_location = models.CharField(max_length=120)
    distance_km = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.1")), MaxValueValidator(Decimal("500"))],
    )

    gross_fare = models.DecimalField(
        max_digits=9, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))], help_text="Total fare the passenger/customer paid."
    )
    commission_deducted = models.DecimalField(
        max_digits=9, decimal_places=2, validators=[MinValueValidator(Decimal("0"))], help_text="Commission the platform deducted, as shown on your breakdown."
    )
    other_deductions = models.DecimalField(
        max_digits=9, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(Decimal("0"))], 
        help_text="Other fees deducted (booking fee, insurance, etc.).",
    )
    tips = models.DecimalField(max_digits=9, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(Decimal("0"))])
    net_received = models.DecimalField(
        max_digits=9, decimal_places=2, validators=[MinValueValidator(Decimal("0"))], help_text="Amount actually credited to you for this trip."
    )

    # Stored encrypted outside the public media folder; served only by trips:receipt.
    receipt_photo = models.ImageField(upload_to="trip_receipts/%Y/%m/", storage=receipt_storage, blank=True)
    notes = models.TextField(blank=True)

    # --- Fare Checker results (filled in automatically on save) ---
    class CheckStatus(models.TextChoices):
        OK = "OK", "Fare OK"
        FLAGGED = "FLAGGED", "Flagged"
        NO_RATE = "NO_RATE", "No reference rate"

    applied_rate = models.ForeignKey(
        CommissionRate, on_delete=models.SET_NULL, null=True, blank=True, related_name="checked_trips",
    )
    expected_commission = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    commission_overcharge = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    net_shortfall = models.DecimalField(max_digits=9, decimal_places=2, default=Decimal("0.00"))
    check_status = models.CharField(max_length=10, choices=CheckStatus.choices, default=CheckStatus.NO_RATE)
    flag_reasons = models.TextField(blank=True)
    checked_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-trip_date", "-created_at"]
        indexes = [
            models.Index(fields=["rider", "-trip_date"]),
            models.Index(fields=["check_status"]),
        ]
        # Database-level guards: bad records are rejected even if a form is bypassed.
        constraints = [
            models.CheckConstraint(condition=models.Q(gross_fare__gt=0), name="trip_gross_fare_positive"),
            models.CheckConstraint(
                condition=models.Q(commission_deducted__gte=0) & models.Q(other_deductions__gte=0)
                & models.Q(tips__gte=0) & models.Q(net_received__gte=0),
                name="trip_amounts_not_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(commission_deducted__lte=models.F("gross_fare")),
                name="trip_commission_not_above_gross",
            ),
            models.CheckConstraint(
                condition=models.Q(distance_km__isnull=True) | models.Q(distance_km__gt=0),
                name="trip_distance_positive",
            ),
        ]

    def __str__(self):
        return f"{self.platform} trip on {self.trip_date} ({self.rider})"

    def save(self, *args, **kwargs):
        from .fare_check import run_fare_check

        run_fare_check(self)
        super().save(*args, **kwargs)

    @property
    def is_flagged(self):
        return self.check_status == self.CheckStatus.FLAGGED

    @property
    def flag_reason_list(self):
        return [r for r in self.flag_reasons.splitlines() if r.strip()]

    @property
    def total_deductions(self):
        return self.commission_deducted + self.other_deductions

    @property
    def commission_percent_charged(self):
        if not self.gross_fare:
            return Decimal("0")
        return (self.commission_deducted / self.gross_fare * 100).quantize(Decimal("0.01"))
