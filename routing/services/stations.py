from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from routing.models import FuelStation
from routing.services.geo import MILES_PER_DEGREE, sample_indices

CHUNK_SIZE = 400
SAMPLE_SPACING_MILES = 1.0


@dataclass(frozen=True)
class StationIndex:
    records: tuple
    latitudes: np.ndarray
    longitudes: np.ndarray
    prices: np.ndarray


@dataclass(frozen=True)
class CorridorStation:
    record: dict
    mile: float
    price: float
    miles_off_route: float


@lru_cache(maxsize=1)
def get_station_index():
    records = tuple(
        FuelStation.objects.order_by("id").values(
            "opis_id", "name", "address", "city", "state", "price", "latitude", "longitude"
        )
    )
    return StationIndex(
        records=records,
        latitudes=np.array([record["latitude"] for record in records]),
        longitudes=np.array([record["longitude"] for record in records]),
        prices=np.array([float(record["price"]) for record in records]),
    )


def find_corridor_stations(index, latitudes, longitudes, cumulative, radius_miles):
    if not len(index.records):
        return []

    sampled = sample_indices(cumulative, SAMPLE_SPACING_MILES)
    sample_lat, sample_lon, sample_miles = latitudes[sampled], longitudes[sampled], cumulative[sampled]

    lat_margin = radius_miles / MILES_PER_DEGREE
    lon_margin = lat_margin / np.cos(np.radians(np.abs(sample_lat).max()))
    in_box = (
        (index.latitudes >= sample_lat.min() - lat_margin)
        & (index.latitudes <= sample_lat.max() + lat_margin)
        & (index.longitudes >= sample_lon.min() - lon_margin)
        & (index.longitudes <= sample_lon.max() + lon_margin)
    )
    candidates = np.flatnonzero(in_box)

    found = []
    for start in range(0, len(candidates), CHUNK_SIZE):
        chunk = candidates[start:start + CHUNK_SIZE]
        lat_gap = (index.latitudes[chunk, None] - sample_lat[None, :]) * MILES_PER_DEGREE
        lon_scale = np.cos(np.radians(index.latitudes[chunk]))[:, None]
        lon_gap = (index.longitudes[chunk, None] - sample_lon[None, :]) * MILES_PER_DEGREE * lon_scale
        distances = np.sqrt(lat_gap ** 2 + lon_gap ** 2)
        nearest = distances.argmin(axis=1)
        nearest_distance = distances[np.arange(len(chunk)), nearest]
        for position in np.flatnonzero(nearest_distance <= radius_miles):
            station = chunk[position]
            found.append(
                CorridorStation(
                    record=index.records[station],
                    mile=float(sample_miles[nearest[position]]),
                    price=float(index.prices[station]),
                    miles_off_route=float(nearest_distance[position]),
                )
            )

    found.sort(key=lambda station: station.mile)
    return found
