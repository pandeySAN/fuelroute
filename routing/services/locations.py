import re
from dataclasses import dataclass

from routing.exceptions import LocationError
from routing.models import City

COORDINATE_PATTERN = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")
CITY_PATTERN = re.compile(r"^\s*(?P<city>[^,]+?)\s*,\s*(?P<state>[A-Za-z]{2})\s*$")

USA_LATITUDE_RANGE = (24.4, 49.6)
USA_LONGITUDE_RANGE = (-125.0, -66.9)


@dataclass(frozen=True)
class Location:
    label: str
    latitude: float
    longitude: float


def normalize_city(name):
    name = name.strip().lower().replace(".", "")
    name = re.sub(r"^saint\b", "st", name)
    return re.sub(r"\s+", " ", name)


def within_usa(latitude, longitude):
    return (
        USA_LATITUDE_RANGE[0] <= latitude <= USA_LATITUDE_RANGE[1]
        and USA_LONGITUDE_RANGE[0] <= longitude <= USA_LONGITUDE_RANGE[1]
    )


def resolve_location(text):
    coordinate_match = COORDINATE_PATTERN.match(text)
    if coordinate_match:
        latitude, longitude = (float(value) for value in coordinate_match.groups())
        if not within_usa(latitude, longitude):
            raise LocationError(f"Coordinates '{text}' are outside the contiguous USA.")
        return Location(label=f"{latitude:.4f}, {longitude:.4f}", latitude=latitude, longitude=longitude)

    city_match = CITY_PATTERN.match(text)
    if not city_match:
        raise LocationError(
            f"Could not read '{text}'. Use 'City, ST' (for example 'Dallas, TX') or 'latitude,longitude'."
        )

    state = city_match.group("state").upper()
    city = City.objects.filter(name_key=normalize_city(city_match.group("city")), state=state).first()
    if city is None:
        raise LocationError(f"No US city found for '{text}'.")
    if not within_usa(city.latitude, city.longitude):
        raise LocationError(f"'{text}' is outside the contiguous USA.")
    return Location(label=f"{city.name}, {city.state}", latitude=city.latitude, longitude=city.longitude)
