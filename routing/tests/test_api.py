from unittest.mock import patch

import numpy as np
from django.core.management import call_command
from django.test import TestCase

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
ATLANTA = (33.749, -84.388)
LOS_ANGELES = (34.0522, -118.2437)
NEW_YORK = (40.7128, -74.006)


class TripApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_data", verbosity=0)

    def setUp(self):
        get_station_index.cache_clear()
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


class LocationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_data", verbosity=0)

    def test_city_lookup_is_case_and_punctuation_insensitive(self):
        self.assertEqual(resolve_location("dallas,tx").label, "Dallas, TX")
        self.assertEqual(resolve_location("St. Louis, MO").label, resolve_location("saint louis, mo").label)
