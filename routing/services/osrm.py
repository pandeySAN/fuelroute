import requests
from django.conf import settings
from django.core.cache import cache

from routing.exceptions import RoutingServiceError


def cache_key(start, finish):
    return "osrm-route:{:.4f},{:.4f};{:.4f},{:.4f}".format(
        start.longitude, start.latitude, finish.longitude, finish.latitude
    )


def fetch_route(start, finish):
    key = cache_key(start, finish)
    cached = cache.get(key)
    if cached is not None:
        return cached

    coordinates = f"{start.longitude},{start.latitude};{finish.longitude},{finish.latitude}"
    url = f"{settings.OSRM_BASE_URL}/route/v1/driving/{coordinates}"
    params = {"overview": "full", "geometries": "geojson", "steps": "false"}

    try:
        response = requests.get(url, params=params, timeout=settings.OSRM_TIMEOUT_SECONDS)
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as error:
        raise RoutingServiceError(f"Routing service unavailable: {error}") from error

    if payload.get("code") != "Ok" or not payload.get("routes"):
        message = payload.get("message") or payload.get("code") or "unknown error"
        raise RoutingServiceError(f"No drivable route found ({message}).")

    best = payload["routes"][0]
    route = {
        "coordinates": best["geometry"]["coordinates"],
        "distance_meters": best["distance"],
        "duration_seconds": best["duration"],
    }
    cache.set(key, route, settings.ROUTE_CACHE_SECONDS)
    return route
