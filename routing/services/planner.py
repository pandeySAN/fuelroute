import math
from bisect import bisect_right
from dataclasses import dataclass

from routing.exceptions import PlanningError

TOLERANCE_MILES = 1e-6


@dataclass(frozen=True)
class FuelPurchase:
    station: object
    gallons: float

    @property
    def cost(self):
        return self.gallons * self.station.price


def plan_fuel_stops(stations, total_miles, range_miles, miles_per_gallon, price_tolerance=0.0):
    mile_markers = [station.mile for station in stations]
    purchases = []
    current = None
    position = 0.0
    fuel = float(range_miles)
    price = math.inf

    while True:
        remaining = total_miles - position
        if remaining <= fuel + TOLERANCE_MILES:
            break

        first = bisect_right(mile_markers, position)
        last = bisect_right(mile_markers, position + range_miles)
        reachable = stations[first:last]

        cheaper = next(
            (station for station in reachable if station.price < price - price_tolerance), None
        )
        if cheaper is not None:
            target = cheaper
            purchase_miles = max(0.0, cheaper.mile - position - fuel)
        elif remaining <= range_miles:
            target = None
            purchase_miles = remaining - fuel
        elif reachable:
            best_price = min(station.price for station in reachable)
            near_best = [station for station in reachable if station.price <= best_price + price_tolerance]
            target = max(near_best, key=lambda station: station.mile)
            purchase_miles = range_miles - fuel
        else:
            raise PlanningError(
                f"No fuel station within {range_miles} miles after mile {position:.0f} of the route."
            )

        if purchase_miles > TOLERANCE_MILES:
            purchases.append(FuelPurchase(current, purchase_miles / miles_per_gallon))
        fuel += purchase_miles

        if target is None:
            break
        fuel -= target.mile - position
        position = target.mile
        price = target.price
        current = target

    return purchases


def total_cost(purchases):
    return sum(purchase.cost for purchase in purchases)


def prune_minor_stops(purchases, total_miles, range_miles, miles_per_gallon, price_tolerance, stop_penalty):
    plan = purchases
    while True:
        simplified = None
        for candidate in sorted(plan, key=lambda purchase: purchase.gallons):
            remaining_stations = [purchase.station for purchase in plan if purchase is not candidate]
            try:
                alternative = plan_fuel_stops(
                    remaining_stations, total_miles, range_miles, miles_per_gallon, price_tolerance
                )
            except PlanningError:
                continue
            if total_cost(alternative) - total_cost(plan) < stop_penalty:
                simplified = alternative
                break
        if simplified is None:
            return plan
        plan = simplified
