import csv
from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from routing.models import City, FuelStation
from routing.services.locations import normalize_city

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def read_cities(path):
    cities = {}
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            key = (normalize_city(row["CITY"]), row["STATE_CODE"])
            if key in cities:
                continue
            cities[key] = City(
                name=row["CITY"].strip(),
                name_key=key[0],
                state=row["STATE_CODE"],
                latitude=float(row["LATITUDE"]),
                longitude=float(row["LONGITUDE"]),
            )
    return cities


def read_cheapest_per_station(path):
    cheapest = {}
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            station_id = int(row["OPIS Truckstop ID"])
            price = Decimal(row["Retail Price"])
            current = cheapest.get(station_id)
            if current is None or price < current["price"]:
                cheapest[station_id] = {
                    "opis_id": station_id,
                    "name": row["Truckstop Name"].strip(),
                    "address": row["Address"].strip(),
                    "city": row["City"].strip(),
                    "state": row["State"].strip(),
                    "price": price.quantize(Decimal("0.0001")),
                }
    return cheapest.values()


class Command(BaseCommand):
    help = "Load US cities and fuel stations, locating each station by its city."

    @transaction.atomic
    def handle(self, *args, **options):
        cities = read_cities(DATA_DIR / "us_cities.csv")

        FuelStation.objects.all().delete()
        City.objects.all().delete()
        City.objects.bulk_create(cities.values(), batch_size=2000)

        stations = []
        skipped = 0
        for record in read_cheapest_per_station(DATA_DIR / "fuel_prices.csv"):
            city = cities.get((normalize_city(record["city"]), record["state"]))
            if city is None:
                skipped += 1
                continue
            stations.append(
                FuelStation(latitude=city.latitude, longitude=city.longitude, **record)
            )
        FuelStation.objects.bulk_create(stations, batch_size=2000)

        if options["verbosity"]:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Loaded {len(cities)} cities and {len(stations)} stations "
                    f"({skipped} skipped: no US city match)."
                )
            )
