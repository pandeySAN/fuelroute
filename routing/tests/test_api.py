from unittest.mock import Mock, patch

import numpy as np
import requests
from django.core.management import call_command
from django.test import TestCase, override_settings

from django.core.cache import cache
from routing.exceptions import RoutingServiceError
from routing.services.geo import METERS_PER_MILE, haversine_miles
from routing.services.locations import resolve_location
from routing.services.stations import get_station_index

ROAD_FACTOR = 1.15


def straight_route(start, finish, points=1500):
    longitudes = np.linspace(start[1], finish[1], points)
    latitudes = np.linspace(start[0], finish[0], points)
    straight_miles = float(haversine_miles(start[0], start[1], finish[0], finish[1]))
    return {
        "coordinates": [[float(lon), float(lat)] for lon, lat in zip(longitudes, latitudes)],
        "distance_meters": straight_miles * ROAD_FACTOR * METERS_PER_MILE,
        "duration_seconds": straight_miles * ROAD_FACTOR / 60 * 3600,
    }


DALLAS = (32.7767, -96.797)
AUSTIN = (30.2672, -97.7431)
ATLANTA = (33.749, -84.388)
LOS_ANGELES = (34.0522, -118.2437)
NEW_YORK = (40.7128, -74.006)


class TripApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_data", verbosity=0)

    def setUp(self):
        get_station_index.cache_clear()
        cache.clear()
        self.addCleanup(get_station_index.cache_clear)

    def request_trip(self, route, **params):
        with patch("routing.services.trip.fetch_route", return_value=route) as fetch:
            response = self.client.get("/api/route/", params)
        return response, fetch

    def test_medium_trip_returns_stops_and_consistent_totals(self):
        response, fetch = self.request_trip(
            straight_route(DALLAS, ATLANTA), start="Dallas, TX", finish="Atlanta, GA"
        )

        self.assertEqual(response.status_code, 200)
        fetch.assert_called_once()
        body = response.json()
        self.assertGreaterEqual(len(body["fuel_stops"]), 1)
        self.assertAlmostEqual(
            body["total_fuel_cost"], sum(stop["cost"] for stop in body["fuel_stops"]), places=1
        )
        self.assertGreaterEqual(
            body["total_gallons_purchased"] + 50, body["trip_gallons"] - 0.05
        )
        self.assertEqual(body["map"]["features"][0]["geometry"]["type"], "LineString")
        self.assertIn("map_url", body)

    def test_cross_country_trip_uses_multiple_stops_within_range(self):
        response, _ = self.request_trip(
            straight_route(LOS_ANGELES, NEW_YORK), start="Los Angeles, CA", finish="New York, NY"
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertGreaterEqual(len(body["fuel_stops"]), 4)
        markers = [0.0] + [stop["mile_marker"] for stop in body["fuel_stops"]]
        self.assertTrue(all(later - earlier <= 500 for earlier, later in zip(markers, markers[1:])))
        self.assertLessEqual(body["distance_miles"] - markers[-1], 500)

    def test_coordinates_are_accepted_as_locations(self):
        response, _ = self.request_trip(
            straight_route(DALLAS, ATLANTA), start="32.7767,-96.797", finish="33.749,-84.388"
        )

        self.assertEqual(response.status_code, 200)

    def test_post_is_supported(self):
        with patch("routing.services.trip.fetch_route", return_value=straight_route(DALLAS, ATLANTA)):
            response = self.client.post(
                "/api/route/",
                {"start": "Dallas, TX", "finish": "Atlanta, GA"},
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)

    def test_unknown_city_is_a_bad_request(self):
        response = self.client.get("/api/route/", {"start": "Nowhereville, TX", "finish": "Atlanta, GA"})

        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())

    def test_missing_parameter_is_a_bad_request(self):
        response = self.client.get("/api/route/", {"start": "Dallas, TX"})

        self.assertEqual(response.status_code, 400)

    def test_location_outside_usa_is_rejected(self):
        response = self.client.get("/api/route/", {"start": "51.5,-0.12", "finish": "Atlanta, GA"})

        self.assertEqual(response.status_code, 400)

    def test_routing_service_failure_is_a_bad_gateway(self):
        with patch("routing.services.trip.fetch_route", side_effect=RoutingServiceError("down")):
            response = self.client.get("/api/route/", {"start": "Dallas, TX", "finish": "Atlanta, GA"})

        self.assertEqual(response.status_code, 502)

    def test_map_page_renders_trip_summary(self):
        with patch("routing.services.trip.fetch_route", return_value=straight_route(DALLAS, ATLANTA)):
            response = self.client.get("/api/route/map/", {"start": "Dallas, TX", "finish": "Atlanta, GA"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "leaflet")
        self.assertContains(response, "Dallas, TX")

    def test_short_trip_charges_the_starting_tank_by_default(self):
        response, fetch = self.request_trip(
            straight_route(DALLAS, AUSTIN), start="Dallas, TX", finish="Austin, TX"
        )

        self.assertEqual(response.status_code, 200)
        fetch.assert_called_once()
        body = response.json()
        self.assertEqual(len(body["fuel_stops"]), 0)
        self.assertEqual(body["total_fuel_cost"], 0)
        self.assertGreater(body["trip_cost_estimate"], 0)
        self.assertTrue(
            any("charged" in assumption.lower() for assumption in body["assumptions"]),
            body["assumptions"],
        )

    def test_trip_cost_estimate_is_starting_tank_plus_stop_purchases(self):
        response, _ = self.request_trip(
            straight_route(DALLAS, ATLANTA), start="Dallas, TX", finish="Atlanta, GA"
        )

        body = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertGreater(body["starting_tank_cost"], 0)
        self.assertAlmostEqual(
            body["trip_cost_estimate"], body["starting_tank_cost"] + body["total_fuel_cost"], places=1
        )

    def test_short_trip_has_zero_stops_and_zero_cost_without_charging(self):
        with override_settings(CHARGE_INITIAL_TANK=False):
            response, _ = self.request_trip(
                straight_route(DALLAS, AUSTIN), start="Dallas, TX", finish="Austin, TX"
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(len(body["fuel_stops"]), 0)
        self.assertEqual(body["total_fuel_cost"], 0)

    def test_identical_start_and_finish_is_rejected(self):
        response = self.client.get("/api/route/", {"start": "Dallas, TX", "finish": "Dallas, TX"})

        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertEqual(body["error"], "start and finish must be different locations.")

    def test_missing_fields_return_json_error(self):
        response = self.client.get("/api/route/", {"start": "Dallas, TX"})

        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertIn("error", body)
        self.assertIn("finish", body["error"])

    def test_non_us_location_returns_json_error(self):
        response = self.client.get("/api/route/", {"start": "London, UK", "finish": "Atlanta, GA"})

        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertIn("error", body)

    def osrm_response(self, route, status_code=200):
        response = Mock()
        response.status_code = status_code
        response.json.return_value = {
            "code": "Ok",
            "routes": [
                {
                    "geometry": {"coordinates": route["coordinates"]},
                    "distance": route["distance_meters"],
                    "duration": route["duration_seconds"],
                }
            ],
        }
        return response

    def test_osrm_is_called_once_per_uncached_trip(self):
        route = straight_route(DALLAS, ATLANTA)
        get_mock = Mock(return_value=self.osrm_response(route))
        with patch("routing.services.osrm.requests.get", get_mock):
            self.client.get("/api/route/", {"start": "Dallas, TX", "finish": "Atlanta, GA"})
            self.client.get("/api/route/", {"start": "Dallas, TX", "finish": "Atlanta, GA"})

        # First request hits OSRM once; the second is served from the cache.
        self.assertEqual(get_mock.call_count, 1)

    def test_osrm_retries_once_before_failing(self):
        failing = self.osrm_response(straight_route(DALLAS, ATLANTA), status_code=503)
        ok = self.osrm_response(straight_route(DALLAS, ATLANTA))
        get_mock = Mock(side_effect=[failing, ok])
        with patch("routing.services.osrm.requests.get", get_mock):
            response = self.client.get("/api/route/", {"start": "Dallas, TX", "finish": "Atlanta, GA"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(get_mock.call_count, 2)

    def test_osrm_failing_twice_is_a_bad_gateway(self):
        get_mock = Mock(side_effect=requests.Timeout())
        with patch("routing.services.osrm.requests.get", get_mock):
            response = self.client.get("/api/route/", {"start": "Dallas, TX", "finish": "Atlanta, GA"})

        self.assertEqual(response.status_code, 502)
        self.assertEqual(get_mock.call_count, 2)


class LocationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_data", verbosity=0)

    def test_city_lookup_is_case_and_punctuation_insensitive(self):
        self.assertEqual(resolve_location("dallas,tx").label, "Dallas, TX")
        self.assertEqual(resolve_location("St. Louis, MO").label, resolve_location("saint louis, mo").label)
