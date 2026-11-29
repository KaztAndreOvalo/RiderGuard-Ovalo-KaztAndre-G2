import mimetypes

from django.db import transaction
from django.views.decorators.http import require_GET, require_http_methods
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from accounts.decorators import rider_required

from .forms import TripFilterForm, TripForm
from .models import Trip


def _own_trip(request, pk):
    """A rider can only ever load their own trips; anyone else's id returns 404."""
    return get_object_or_404(Trip.objects.select_related("platform"), pk=pk, rider=request.user)


@rider_required
@require_GET
def trip_list(request):
    trips = Trip.objects.filter(rider=request.user).select_related("platform")
    filter_form = TripFilterForm(request.GET or None)
    trips = filter_form.filter(trips)
    page = Paginator(trips, 10).get_page(request.GET.get("page"))
    querystring = request.GET.copy()
    querystring.pop("page", None)
    return render(request, "trips/trip_list.html", {
        "page": page, "filter_form": filter_form, "querystring": querystring.urlencode(),
    })


@rider_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def trip_create(request):
    form = TripForm(request.POST or None, request.FILES or None, rider=request.user)
    if request.method == "POST":
        if form.is_valid():
            trip = form.save(commit=False)
            trip.rider = request.user
            trip.save()
            messages.success(request, "Trip logged successfully.")
            return redirect("trips:detail", pk=trip.pk)
        messages.error(request, "Please correct the errors below.")
    return render(request, "trips/trip_form.html", {"form": form, "title": "Log a trip"})


@rider_required
@require_GET
def trip_detail(request, pk):
    trip = _own_trip(request, pk)
    return render(request, "trips/trip_detail.html", {"trip": trip})


@rider_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def trip_edit(request, pk):
    trip = _own_trip(request, pk)
    form = TripForm(request.POST or None, request.FILES or None, instance=trip, rider=request.user)
    if request.method == "POST":
        if form.is_valid():
            form.save()
            messages.success(request, "Trip updated.")
            return redirect("trips:detail", pk=trip.pk)
        messages.error(request, "Please correct the errors below.")
    return render(request, "trips/trip_form.html", {"form": form, "trip": trip, "title": "Edit trip"})


@rider_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def trip_delete(request, pk):
    trip = _own_trip(request, pk)
    if request.method == "POST":
        receipt_name, storage = trip.receipt_photo.name, trip.receipt_photo.storage
        trip.delete()
        if receipt_name:
            # Remove the encrypted file only after the database delete has committed.
            transaction.on_commit(lambda: storage.delete(receipt_name))
        messages.success(request, "Trip deleted.")
        return redirect("trips:list")
    return render(request, "trips/trip_confirm_delete.html", {"trip": trip})


@login_required
@require_GET
def receipt_image(request, pk):
    """
    Decrypt and return a trip's receipt photo.

    Only the rider who logged the trip, or an admin, may see it; everyone else
    gets a 404 so the URL does not even reveal that the trip exists.
    """
    trip = get_object_or_404(Trip, pk=pk)
    if trip.rider_id != request.user.pk and not request.user.is_admin_role:
        raise Http404("Receipt not found")
    if not trip.receipt_photo:
        raise Http404("This trip has no receipt photo")
    try:
        data = trip.receipt_photo.storage.read_decrypted(trip.receipt_photo.name)
    except (FileNotFoundError, ValueError):
        raise Http404("Receipt file is missing or unreadable")
    content_type = mimetypes.guess_type(trip.receipt_photo.name)[0] or "application/octet-stream"
    response = HttpResponse(data, content_type=content_type)
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Disposition"] = "inline"
    return response
