import time

import requests
from django.core.management.base import BaseCommand

from routing.models import FuelStation

NOMINATIM_BASE_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "fuelroute-geocode-stations/1.0"

NO_MATCH = "no_match"
REQUEST_ERROR = "request_error"


def geocode_address(address, city, state):
    """Geocode a single address with Nominatim (a free geocoder).

    Returns ("ok", lat, lon), ("no_match",) or ("request_error",).
    """
    params = {
        "street": address,
        "city": city,
        "state": state,
        "country": "USA",
        "format": "json",
        "limit": 1,
    }
    try:
        response = requests.get(
            NOMINATIM_BASE_URL,
            params=params,
            headers={"User-Agent": USER_AGENT},
            timeout=20,
        )
        response.raise_for_status()
        results = response.json()
    except requests.RequestException as error:
        return (REQUEST_ERROR, str(error))
    except ValueError as error:
        return (REQUEST_ERROR, f"invalid JSON: {error}")

    if not results:
        return (NO_MATCH,)
    return ("ok", float(results[0]["lat"]), float(results[0]["lon"]))


class Command(BaseCommand):
    help = (
        "Geocode fuel stations by address + city + state with Nominatim (a free "
        "geocoder) and store the coordinates on FuelStation. Opt-in only: never "
        "run during API requests, and load_data keeps using city centres when "
        "coordinates are absent."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--all",
            action="store_true",
            help="Re-geocode every station. Default: only stations without coordinates.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Maximum number of stations to geocode (useful for a first run).",
        )
        parser.add_argument(
            "--delay",
            type=float,
            default=1.1,
            help="Seconds to sleep between geocoder requests (Nominatim asks for <= 1 request/s).",
        )

    def handle(self, *args, **options):
        delay = options["delay"]
        if options["all"]:
            stations = FuelStation.objects.all()
        else:
            stations = FuelStation.objects.filter(latitude__isnull=True).filter(longitude__isnull=True)
        if options["limit"]:
            stations = stations[: options["limit"]]

        stations = list(stations)
        if not stations:
            self.stdout.write("No stations to geocode.")
            return

        self.stdout.write(
            f"Geocoding {len(stations)} station(s) with Nominatim (delay {delay}s)..."
        )
        done = no_match = failed = 0
        for position, station in enumerate(stations, start=1):
            outcome = geocode_address(station.address, station.city, station.state)
            if outcome[0] == "ok":
                _, lat, lon = outcome
                station.latitude, station.longitude = lat, lon
                station.save(update_fields=["latitude", "longitude"])
                done += 1
            elif outcome[0] == "no_match":
                no_match += 1
            else:
                failed += 1
                self.stderr.write(f"  {station.address}, {station.city}, {station.state}: {outcome[1]}")
            if position % 25 == 0 or position == len(stations):
                self.stdout.write(
                    f"  {position}/{len(stations)} done={done} no_match={no_match} failed={failed}"
                )
            if position < len(stations):
                time.sleep(delay)

        self.stdout.write(
            self.style.SUCCESS(
                f"Geocoded {done} station(s); {no_match} had no match; {failed} requests failed."
            )
        )
