import numpy as np
from django.conf import settings

from routing.services.geo import METERS_PER_MILE, cumulative_miles, sample_indices
from routing.services.locations import resolve_location
from routing.services.osrm import fetch_route
from routing.services.planner import plan_fuel_stops, prune_minor_stops
from routing.services.stations import find_corridor_stations, get_station_index

OUTPUT_SPACING_MILES = 0.5


def starting_station(corridor, range_miles):
    """Cheapest station within range of the start, else the first station on
    the corridor; None when there is no station at all."""
    near_start = [station for station in corridor if station.mile <= range_miles]
    if near_start:
        return min(near_start, key=lambda station: (station.price, station.mile))
    if corridor:
        return min(corridor, key=lambda station: station.mile)
    return None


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

    if gallons_bought > 0:
        # Price paid per gallon, weighted by the gallons actually bought.
        price_per_gallon = cost_bought / gallons_bought
        price_basis = f"weighted average of {len(purchases)} planned stop(s)"
    elif charge_initial:
        station = starting_station(corridor, settings.VEHICLE_RANGE_MILES)
        if station is not None:
            price_per_gallon = station.price
            record = station.record
            price_basis = (
                f"starting tank charged at {record['name']} ({record['city']}, {record['state']})"
            )
        elif average_corridor_price is not None:
            price_per_gallon = average_corridor_price
            price_basis = "average corridor price (no station near the start)"
        else:
            price_per_gallon = 0.0
            price_basis = None
    elif average_corridor_price is not None:
        price_per_gallon = average_corridor_price
        price_basis = "average corridor price (nothing was purchased)"
    else:
        price_per_gallon = 0.0
        price_basis = None

    trip_gallons = total_miles / settings.VEHICLE_MPG
    trip_cost_estimate = round(trip_gallons * price_per_gallon, 2) if price_basis else 0.0

    assumptions = [
        f"The vehicle gets {settings.VEHICLE_MPG} mpg with a {settings.VEHICLE_RANGE_MILES}-mile range.",
    ]
    if charge_initial:
        station = starting_station(corridor, settings.VEHICLE_RANGE_MILES)
        if station is not None:
            record = station.record
            assumptions.append(
                f"The starting tank is charged at ${station.price:.3f}/gal at "
                f"{record['name']} ({record['city']}, {record['state']}), the cheapest station "
                "within range of the start. That fuel is not listed as a fuel stop."
            )
        elif average_corridor_price is not None:
            assumptions.append(
                "No station was found near the start or on the route corridor, so the trip-cost "
                f"estimate uses the average corridor price of ${average_corridor_price:.3f}/gal."
            )
        else:
            assumptions.append("No fuel price data is available, so the trip-cost estimate is $0.00.")
    else:
        assumptions.append(
            "The starting tank is not charged to the trip (CHARGE_INITIAL_TANK=False)."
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
        "trip_cost_estimate": trip_cost_estimate,
        "fuel_stops": stops,
        "total_gallons_purchased": round(sum(stop["gallons"] for stop in stops), 2),
        "total_fuel_cost": total_fuel_cost,
        "map": build_map(route_coordinates, start, finish, stops),
    }
