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

    last_error = None
    for _attempt in range(2):  # try once, then retry once on timeout or 5xx
        try:
            response = requests.get(url, params=params, timeout=settings.OSRM_TIMEOUT_SECONDS)
        except requests.RequestException as error:
            last_error = error
            continue  # timeout / connection problem: retry once

        if response.status_code >= 500:
            last_error = RoutingServiceError(
                f"OSRM server error (HTTP {response.status_code}), retrying..."
            )
            continue  # 5xx: retry once

        try:
            response.raise_for_status()
            payload = response.json()
        except ValueError as error:
            raise RoutingServiceError(f"Routing service returned invalid JSON: {error}") from error
        except requests.HTTPError as error:
            # 4xx responses are not retried.
            raise RoutingServiceError(f"Routing service error: {error}") from error
        break
    else:
        raise RoutingServiceError(f"Routing service unavailable: {last_error}") from last_error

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
