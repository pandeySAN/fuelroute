from django.test import SimpleTestCase

from routing.exceptions import PlanningError
from routing.services.planner import plan_fuel_stops, prune_minor_stops
from routing.services.stations import CorridorStation

RANGE_MILES = 500
MPG = 10


def station(mile, price):
    return CorridorStation(record={"name": f"mile {mile}"}, mile=mile, price=price, miles_off_route=0.5)


class PlanFuelStopsTests(SimpleTestCase):
    def plan(self, stations, total_miles):
        return plan_fuel_stops(stations, total_miles, RANGE_MILES, MPG)

    def test_short_trip_needs_no_purchase(self):
        self.assertEqual(self.plan([station(100, 3.5)], 400), [])

    def test_buys_only_what_is_needed_when_next_station_is_cheaper(self):
        purchases = self.plan([station(200, 4.0), station(400, 3.0)], 900)

        self.assertEqual(len(purchases), 1)
        self.assertEqual(purchases[0].station.mile, 400)
        self.assertAlmostEqual(purchases[0].gallons, 40)
        self.assertAlmostEqual(purchases[0].cost, 120)

    def test_fills_up_at_cheap_station_before_expensive_stretch(self):
        purchases = self.plan([station(100, 3.0), station(450, 4.0)], 580)

        self.assertEqual(len(purchases), 1)
        self.assertEqual(purchases[0].station.mile, 100)
        self.assertAlmostEqual(purchases[0].gallons, 8)
        self.assertAlmostEqual(purchases[0].cost, 24)

    def test_multi_stop_plan_totals_match_trip_fuel(self):
        stations = [station(400, 3.0), station(800, 3.5), station(1100, 3.2)]
        purchases = self.plan(stations, 1200)

        self.assertEqual([purchase.station.mile for purchase in purchases], [400, 800, 1100])
        self.assertAlmostEqual(sum(purchase.cost for purchase in purchases), 222)
        bought = sum(purchase.gallons for purchase in purchases)
        self.assertAlmostEqual(bought + RANGE_MILES / MPG, 1200 / MPG)

    def test_prefers_cheapest_station_in_range_when_none_is_cheaper_ahead(self):
        stations = [station(300, 3.4), station(450, 3.1), station(900, 3.3)]
        purchases = self.plan(stations, 1200)

        self.assertEqual(purchases[0].station.mile, 450)

    def test_price_tolerance_skips_pointless_hops_between_near_equal_prices(self):
        stations = [station(50, 3.00), station(100, 3.01), station(480, 3.03)]
        without_tolerance = plan_fuel_stops(stations, 900, RANGE_MILES, MPG)
        with_tolerance = plan_fuel_stops(stations, 900, RANGE_MILES, MPG, price_tolerance=0.05)

        self.assertGreater(len(without_tolerance), len(with_tolerance))
        self.assertEqual(with_tolerance[0].station.mile, 50)

    def test_pruning_drops_stops_that_save_less_than_the_penalty(self):
        stations = [station(20, 2.80), station(60, 2.85), station(300, 3.00)]
        plan = plan_fuel_stops(stations, 700, RANGE_MILES, MPG)
        self.assertEqual(len(plan), 3)

        pruned = prune_minor_stops(plan, 700, RANGE_MILES, MPG, 0.0, stop_penalty=5.0)
        strict = prune_minor_stops(plan, 700, RANGE_MILES, MPG, 0.0, stop_penalty=0.0)

        self.assertEqual([purchase.station.mile for purchase in pruned], [300])
        self.assertAlmostEqual(pruned[0].gallons, 20)
        self.assertEqual(len(strict), 3)

    def test_raises_when_gap_exceeds_range(self):
        with self.assertRaises(PlanningError):
            self.plan([station(10, 3.0)], 800)

    def test_raises_when_there_are_no_stations(self):
        with self.assertRaises(PlanningError):
            self.plan([], 800)
