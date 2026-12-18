import numpy as np

EARTH_RADIUS_MILES = 3958.8
MILES_PER_DEGREE = EARTH_RADIUS_MILES * np.pi / 180.0
METERS_PER_MILE = 1609.344


def haversine_miles(latitudes_a, longitudes_a, latitudes_b, longitudes_b):
    lat_a, lon_a, lat_b, lon_b = map(np.radians, (latitudes_a, longitudes_a, latitudes_b, longitudes_b))
    half_chord = (
        np.sin((lat_b - lat_a) / 2) ** 2
        + np.cos(lat_a) * np.cos(lat_b) * np.sin((lon_b - lon_a) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(half_chord))


def cumulative_miles(latitudes, longitudes):
    steps = haversine_miles(latitudes[:-1], longitudes[:-1], latitudes[1:], longitudes[1:])
    return np.concatenate(([0.0], np.cumsum(steps)))


def sample_indices(cumulative, spacing_miles):
    targets = np.arange(0.0, cumulative[-1], spacing_miles)
    indices = np.searchsorted(cumulative, targets)
    indices = np.concatenate((indices, [len(cumulative) - 1]))
    return np.unique(np.clip(indices, 0, len(cumulative) - 1))
