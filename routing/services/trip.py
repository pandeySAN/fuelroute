import numpy as np
from django.conf import settings

from routing.services.geo import METERS_PER_MILE, cumulative_miles, sample_indices
from routing.services.locations import resolve_location
from routing.services.osrm import fetch_route
from routing.services.planner import plan_fuel_stops, prune_minor_stops
from routing.services.stations import find_corridor_stations, get_station_index

OUTPUT_SPACING_MILES = 0.5


def starting_station(corridor):
    """Station nearest the start of the route (the corridor is sorted by mile
    marker), where the starting tank is assumed to be filled; None if the
    corridor has no stations."""
    if not corridor:
        return None
    return min(corridor, key=lambda station: (station.mile, station.miles_off_route))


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

    charge_initial = getattr(settings, "CHARGE_INITIAL_TANK", True)

    gallons_bought = sum(purchase.gallons for purchase in purchases)
    cost_bought = sum(purchase.cost for purchase in purchases)
    total_fuel_cost = round(cost_bought, 2)  # what is purchased at the planned stops

    corridor_prices = [station.price for station in corridor]
    average_corridor_price = sum(corridor_prices) / len(corridor_prices) if corridor_prices else None

    trip_gallons = total_miles / settings.VEHICLE_MPG
    initial_gallons = max(0.0, trip_gallons - gallons_bought)  # burned from the starting tank
    start_station = starting_station(corridor) if charge_initial else None

    if not charge_initial:
        initial_price = 0.0
    elif start_station is not None:
        initial_price = start_station.price
    elif average_corridor_price is not None:
        initial_price = average_corridor_price
    else:
        initial_price = 0.0
    initial_tank_cost = initial_gallons * initial_price if charge_initial else 0.0
    trip_cost_estimate = round(initial_tank_cost + cost_bought, 2)

    assumptions = [
        f"The vehicle gets {settings.VEHICLE_MPG} mpg with a {settings.VEHICLE_RANGE_MILES}-mile range.",
    ]
    if charge_initial:
        if start_station is not None:
            record = start_station.record
            assumptions.append(
                f"The starting tank ({initial_gallons:.2f} gal) is charged at ${start_station.price:.3f}/gal "
                f"at {record['name']} ({record['city']}, {record['state']}), the station nearest the "
                "start. That fuel is not listed as a fuel stop."
            )
        elif average_corridor_price is not None:
            assumptions.append(
                "No station was found on the route corridor, so the starting tank is charged at the "
                f"average corridor price of ${average_corridor_price:.3f}/gal."
            )
        else:
            assumptions.append("No fuel price data is available, so the starting tank is not costed.")
    else:
        assumptions.append(
            "The starting tank is not charged to the trip (CHARGE_INITIAL_TANK=False)."
        )
    assumptions.append(
        "trip_cost_estimate = starting tank cost + total_fuel_cost (fuel bought at the stops)."
    )
    assumptions.extend(
        [
            "Station locations are approximated by the centre of their city.",
            f"Only stations within {settings.CORRIDOR_RADIUS_MILES} miles of the route are considered.",
        ]
    )

    return {
        "start": location_payload(start),
        "finish": location_payload(finish),
        "distance_miles": round(total_miles, 1),
        "duration_hours": round(route["duration_seconds"] / 3600, 2),
        "vehicle": {
            "range_miles": settings.VEHICLE_RANGE_MILES,
            "miles_per_gallon": settings.VEHICLE_MPG,
        },
        "assumptions": assumptions,
        "trip_gallons": round(trip_gallons, 2),
        "starting_tank_cost": round(initial_tank_cost, 2),
        "trip_cost_estimate": trip_cost_estimate,
        "fuel_stops": stops,
        "total_gallons_purchased": round(sum(stop["gallons"] for stop in stops), 2),
        "total_fuel_cost": total_fuel_cost,
        "map": build_map(route_coordinates, start, finish, stops),
    }
