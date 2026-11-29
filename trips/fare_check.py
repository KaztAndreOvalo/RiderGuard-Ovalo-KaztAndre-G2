"""
Fare Checker: compares a logged trip against the reference commission rate.

A trip is FLAGGED when either:
  1. the commission deducted is higher than the reference rate allows, or
  2. the net amount received is lower than gross - deductions + tips
     (money went missing between the breakdown and the payout).

Small differences are ignored: the tolerance is ₱1.00 or 1% of the gross fare,
whichever is larger, so rounding by the platform does not cause false flags.
"""

from bisect import bisect_right
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

CENT = Decimal("0.01")
MIN_TOLERANCE = Decimal("1.00")
TOLERANCE_PERCENT = Decimal("1")


def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def tolerance_for(gross_fare):
    return max(MIN_TOLERANCE, money(gross_fare * TOLERANCE_PERCENT / 100))


def find_rate(platform, service_type, on_date):
    """The reference rate that applied to this platform/service on the trip date."""
    from .models import CommissionRate

    return (
        CommissionRate.objects.filter(
            platform=platform, service_type=service_type, effective_from__lte=on_date
        )
        .order_by("-effective_from")
        .first()
    )


_LOOKUP = object()


def run_fare_check(trip, rate=_LOOKUP):
    """Fill in the trip's fare-check fields. Does not save the trip.

    Pass ``rate`` (a CommissionRate or None) to skip the database lookup; the
    bulk re-check uses this so it needs no query per trip.
    """
    from .models import Trip

    gross = money(trip.gross_fare)
    commission = money(trip.commission_deducted)
    other = money(trip.other_deductions or 0)
    tips = money(trip.tips or 0)
    net = money(trip.net_received)
    tolerance = tolerance_for(gross)
    reasons = []

    if rate is _LOOKUP:
        rate = find_rate(trip.platform_id, trip.service_type, trip.trip_date) if trip.platform_id else None
    trip.applied_rate = rate

    if rate is not None:
        expected = money(gross * rate.commission_percent / 100)
        overcharge = commission - expected
        trip.expected_commission = expected
        trip.commission_overcharge = overcharge
        if overcharge > tolerance:
            reasons.append(
                f"Commission was ₱{overcharge:,.2f} more than expected: the {rate.platform} "
                f"reference rate is {rate.commission_percent}% (₱{expected:,.2f}), "
                f"but ₱{commission:,.2f} was deducted."
            )
    else:
        trip.expected_commission = None
        trip.commission_overcharge = None

    expected_net = gross - commission - other + tips
    shortfall = expected_net - net
    trip.net_shortfall = shortfall if shortfall > 0 else Decimal("0.00")
    if shortfall > tolerance:
        reasons.append(
            f"You received ₱{shortfall:,.2f} less than your breakdown adds up to "
            f"(₱{gross:,.2f} gross - ₱{commission + other:,.2f} deductions + ₱{tips:,.2f} tips "
            f"= ₱{expected_net:,.2f}, but only ₱{net:,.2f} was received)."
        )

    if reasons:
        trip.check_status = Trip.CheckStatus.FLAGGED
    elif rate is None:
        trip.check_status = Trip.CheckStatus.NO_RATE
    else:
        trip.check_status = Trip.CheckStatus.OK
    trip.flag_reasons = "\n".join(reasons)
    trip.checked_at = timezone.now()
    return trip


CHECK_FIELDS = [
    "applied_rate", "expected_commission", "commission_overcharge", "net_shortfall",
    "check_status", "flag_reasons", "checked_at",
]


def recheck_trips(platform, service_type, since=None, batch_size=500):
    """
    Re-run the check for the trips a rate change can affect (fixes PD2 issue ISS-03).

    - Only trips dated on/after ``since`` are touched (a rate never applies earlier).
    - All rates for the platform/service are loaded once; each trip's rate is found
      in memory, so there is no query per trip.
    - Results are written with bulk_update in batches inside one transaction.

    Returns the number of trips re-checked.
    """
    from .models import CommissionRate, Trip

    rates = list(
        CommissionRate.objects.filter(platform=platform, service_type=service_type).order_by("effective_from")
    )
    dates = [r.effective_from for r in rates]

    def rate_for(day):
        i = bisect_right(dates, day)
        return rates[i - 1] if i else None

    trips = Trip.objects.filter(platform=platform, service_type=service_type)
    if since is not None:
        trips = trips.filter(trip_date__gte=since)

    count = 0
    batch = []
    with transaction.atomic():
        for trip in trips.only(
            "id", "platform_id", "service_type", "trip_date", "gross_fare", "commission_deducted",
            "other_deductions", "tips", "net_received",
        ).iterator(chunk_size=batch_size):
            run_fare_check(trip, rate=rate_for(trip.trip_date))
            batch.append(trip)
            if len(batch) >= batch_size:
                Trip.objects.bulk_update(batch, CHECK_FIELDS)
                count += len(batch)
                batch = []
        if batch:
            Trip.objects.bulk_update(batch, CHECK_FIELDS)
            count += len(batch)
    return count
