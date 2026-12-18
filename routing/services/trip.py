import numpy as np
from django.conf import settings

from routing.services.geo import METERS_PER_MILE, cumulative_miles, sample_indices
from routing.services.locations import resolve_location
from routing.services.osrm import fetch_route
from routing.services.planner import plan_fuel_stops, prune_minor_stops
from routing.services.stations import find_corridor_stations, get_station_index

OUTPUT_SPACING_MILES = 0.5


def location_payload(location):
    return {"label": location.label, "latitude": location.latitude, "longitude": location.longitude}


def stop_payload(order, purchase):
    station = purchase.station
    record = station.record
    return {
        "order": order,
        "opis_id": record["opis_id"],
        "name": record["name"],
        "address": record["address"],
        "city": record["city"],
        "state": record["state"],
        "latitude": record["latitude"],
        "longitude": record["longitude"],
        "mile_marker": round(station.mile, 1),
        "miles_off_route": round(station.miles_off_route, 1),
        "price_per_gallon": round(station.price, 3),
        "gallons": round(purchase.gallons, 2),
        "cost": round(purchase.cost, 2),
    }


def build_map(route_coordinates, start, finish, stops):
    features = [
        {
            "type": "Feature",
            "properties": {"kind": "route"},
            "geometry": {"type": "LineString", "coordinates": route_coordinates},
        },
        {
            "type": "Feature",
            "properties": {"kind": "start", "label": start.label},
            "geometry": {"type": "Point", "coordinates": [start.longitude, start.latitude]},
        },
        {
            "type": "Feature",
            "properties": {"kind": "finish", "label": finish.label},
            "geometry": {"type": "Point", "coordinates": [finish.longitude, finish.latitude]},
        },
    ]
    for stop in stops:
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "kind": "fuel_stop",
                    "order": stop["order"],
                    "name": stop["name"],
                    "price_per_gallon": stop["price_per_gallon"],
                    "gallons": stop["gallons"],
                    "cost": stop["cost"],
                },
                "geometry": {"type": "Point", "coordinates": [stop["longitude"], stop["latitude"]]},
            }
        )
    return {"type": "FeatureCollection", "features": features}


def plan_trip(start_text, finish_text):
    start = resolve_location(start_text)
    finish = resolve_location(finish_text)
    route = fetch_route(start, finish)

    coordinates = np.array(route["coordinates"])
    longitudes, latitudes = coordinates[:, 0], coordinates[:, 1]
    cumulative = cumulative_miles(latitudes, longitudes)
    total_miles = route["distance_meters"] / METERS_PER_MILE
    cumulative = cumulative * (total_miles / cumulative[-1]) if cumulative[-1] else cumulative

    corridor = find_corridor_stations(
        get_station_index(), latitudes, longitudes, cumulative, settings.CORRIDOR_RADIUS_MILES
    )
    purchases = plan_fuel_stops(
        corridor,
        total_miles,
        settings.VEHICLE_RANGE_MILES,
        settings.VEHICLE_MPG,
        settings.FUEL_PRICE_TOLERANCE,
    )
    purchases = prune_minor_stops(
        purchases,
        total_miles,
        settings.VEHICLE_RANGE_MILES,
        settings.VEHICLE_MPG,
        settings.FUEL_PRICE_TOLERANCE,
        settings.STOP_PENALTY_DOLLARS,
    )
    stops = [stop_payload(order, purchase) for order, purchase in enumerate(purchases, start=1)]

    kept = sample_indices(cumulative, OUTPUT_SPACING_MILES)
    route_coordinates = [[round(lon, 5), round(lat, 5)] for lon, lat in coordinates[kept]]

    return {
        "start": location_payload(start),
        "finish": location_payload(finish),
        "distance_miles": round(total_miles, 1),
        "duration_hours": round(route["duration_seconds"] / 3600, 2),
        "vehicle": {
            "range_miles": settings.VEHICLE_RANGE_MILES,
            "miles_per_gallon": settings.VEHICLE_MPG,
        },
        "assumptions": [
            f"The vehicle starts with a full {settings.VEHICLE_RANGE_MILES}-mile tank that is not charged to the trip.",
            "Station locations are approximated by the centre of their city.",
            f"Only stations within {settings.CORRIDOR_RADIUS_MILES} miles of the route are considered.",
        ],
        "trip_gallons": round(total_miles / settings.VEHICLE_MPG, 2),
        "fuel_stops": stops,
        "total_gallons_purchased": round(sum(stop["gallons"] for stop in stops), 2),
        "total_fuel_cost": round(sum(purchase.cost for purchase in purchases), 2),
        "map": build_map(route_coordinates, start, finish, stops),
    }
