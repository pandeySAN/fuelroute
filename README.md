# Fuel Route Planner

A Django API that takes a start and finish inside the USA and returns the driving route, the cheapest places to refuel along it, and the total fuel cost. The vehicle has a 500 mile range and gets 10 miles per gallon.

## Setup

Requires Python 3.12+ (Django 6.1).

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_data
python manage.py runserver
```

`load_data` imports about 29,700 US cities and 6,614 fuel stations in about a second. Run the tests with `python manage.py test`.

## API

`GET /api/route/?start=Chicago, IL&finish=Miami, FL`

`POST /api/route/` with `{"start": "Chicago, IL", "finish": "Miami, FL"}`

`start` and `finish` accept either `City, ST` or `latitude,longitude` (for example `41.88,-87.63`).

`GET /api/route/map/?start=...&finish=...` returns an HTML page with the route, the fuel stops and a cost summary on a Leaflet map. The JSON response includes this link as `map_url`.

Example response for `GET /api/route/?start=Chicago, IL&finish=Miami, FL`:

```json
{
  "start": {
    "label": "Chicago, IL",
    "latitude": 41.885847,
    "longitude": -87.618123
  },
  "finish": {
    "label": "Miami, FL",
    "latitude": 25.779,
    "longitude": -80.1982
  },
  "distance_miles": 1345.0,
  "duration_hours": 25.37,
  "vehicle": {
    "range_miles": 500,
    "miles_per_gallon": 10
  },
  "assumptions": [
    "The vehicle gets 10 mpg with a 500-mile range.",
    "The starting tank (50.00 gal) is charged at $3.569/gal at ROAD RANGER #187 (Chicago, IL), the station nearest the start. That fuel is not listed as a fuel stop.",
    "trip_cost_estimate = starting tank cost + total_fuel_cost (fuel bought at the stops).",
    "Station locations are approximated by the centre of their city.",
    "Only stations within 10 miles of the route are considered."
  ],
  "trip_gallons": 134.5,
  "starting_tank_cost": 178.45,
  "trip_cost_estimate": 426.61,
  "fuel_stops": [
    {
      "order": 1,
      "opis_id": 72243,
      "name": "Racetrac #2611",
      "address": "I-65, EXIT 116",
      "city": "Shepherdsville",
      "state": "KY",
      "latitude": 38.004515,
      "longitude": -85.688767,
      "mile_marker": 313.0,
      "miles_off_route": 0.7,
      "price_per_gallon": 2.959,
      "gallons": 6.71,
      "cost": 19.85
    },
    {
      "order": 2,
      "opis_id": 1492,
      "name": "MAPCO #3538",
      "address": "I-24, EXIT 174",
      "city": "Chattanooga",
      "state": "TN",
      "latitude": 35.0455,
      "longitude": -85.3081,
      "mile_marker": 567.1,
      "miles_off_route": 5.8,
      "price_per_gallon": 2.899,
      "gallons": 50.0,
      "cost": 144.95
    },
    {
      "order": 3,
      "opis_id": 66516,
      "name": "ADEL TRUCK PLAZA",
      "address": "I-75, EXIT 39",
      "city": "Adel",
      "state": "GA",
      "latitude": 31.125143,
      "longitude": -83.421346,
      "mile_marker": 888.0,
      "miles_off_route": 0.7,
      "price_per_gallon": 2.999,
      "gallons": 27.8,
      "cost": 83.37
    }
  ],
  "total_gallons_purchased": 84.51,
  "total_fuel_cost": 248.16,
  "map": {
    "type": "FeatureCollection",
    "feature_count": 6
  },
  "map_url": "http://localhost:8000/api/route/map/?start=Chicago%2C+IL&finish=Miami%2C+FL"
}
```

The `map` field is shortened here; the real response contains the full GeoJSON route.


- `total_fuel_cost` is what is purchased at the fuel stops in the plan ($248.16 above).
- `trip_cost_estimate` = `starting_tank_cost` + `total_fuel_cost`. The starting tank (`trip_gallons` minus the gallons bought at stops) is priced at the station nearest the start; a trip under range therefore costs just its starting-tank fuel. With `CHARGE_INITIAL_TANK=false` the estimate equals `total_fuel_cost`.
- `map` is a GeoJSON FeatureCollection holding the route line, start, finish and every fuel stop, so it can be pasted into any GeoJSON viewer.

**curl**

```bash
curl "http://localhost:8000/api/route/?start=Chicago, IL&finish=Miami, FL"
```

```bash
curl -X POST http://localhost:8000/api/route/ -H "Content-Type: application/json" \
  -d '{"start": "Chicago, IL", "finish": "Miami, FL"}'
```

**Postman** — both GET and POST are supported:
- GET: `http://localhost:8000/api/route/?start=Chicago, IL&finish=Miami, FL`
- POST: `http://localhost:8000/api/route/`, body `raw`/`application/json`, `{"start": "Chicago, IL", "finish": "Miami, FL"}`

Errors return `{"error": "..."}` with status 400 (unreadable, missing, identical, or non-US location), 422 (no station within range) or 502 (routing service failure).

## How it works

1. **Locations** are resolved from the local `City` table, so geocoding needs no external call.
2. **Route** comes from one request to the public OSRM server (`router.project-osrm.org`, free, no key). Responses are cached for a day, so a repeated trip makes no external call. The OSRM call is retried once on timeout or a 5xx response.
3. **Corridor search** samples the route every mile and keeps stations within 10 miles of it, using vectorised numpy distances. Each station gets a mile marker along the route.
4. **Planner** walks the route greedily. It goes to the nearest station that is meaningfully cheaper and buys only what it needs to get there. If nothing ahead is cheaper it fills the tank and heads for the best price within range.
5. **Stop pruning** removes any stop whose removal raises total cost by less than `STOP_PENALTY_DOLLARS`, which keeps plans from containing stops for a gallon or two.

Fuel stations are loaded into memory once, so a request spends most of its time in the OSRM call.

## Settings

Defined in `config/settings.py`; most can be overridden with environment variables:

| Setting | Env var | Default | Meaning |
| --- | --- | --- | --- |
| `DEBUG` | `DJANGO_DEBUG` | False | `1` enables debug mode (dev only). |
| `SECRET_KEY` | `DJANGO_SECRET_KEY` | dev fallback when `DEBUG` | Required from the environment when `DEBUG` is False. |
| `ALLOWED_HOSTS` | `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated list of allowed hosts. |
| `CHARGE_INITIAL_TANK` | `CHARGE_INITIAL_TANK` | true | Charge for the fuel in the starting tank at the station nearest the start. |
| `VEHICLE_RANGE_MILES` | | 500 | Maximum distance on a full tank |
| `VEHICLE_MPG` | | 10 | Fuel economy |
| `CORRIDOR_RADIUS_MILES` | | 10 | How far from the route a station may be |
| `FUEL_PRICE_TOLERANCE` | | 0.05 | Price gap in dollars below which two stations are treated as equal |
| `STOP_PENALTY_DOLLARS` | | 5.0 | Cost assigned to each stop. Set to 0 for the strict minimum cost |
| `OSRM_BASE_URL` | `OSRM_BASE_URL` | public OSRM | Override with the `OSRM_BASE_URL` environment variable |

See `.env.example` for an annotated template.

## Assumptions and limits

- With `CHARGE_INITIAL_TANK=true` (the default), the fuel in the starting tank is charged at the price of the station nearest the start (the first station on the route corridor). Set `CHARGE_INITIAL_TANK=false` to restore the original behaviour: the starting tank is free and trips under range cost nothing.
- The price file has no coordinates. Each station is placed at the centre of its city, which can be several miles from the actual exit, hence the 10 mile corridor. Use the optional `python manage.py geocode_stations` command (Nominatim, opt-in, never called during API requests) to replace city-centre coordinates with geocoded ones. `load_data` keeps using city centres when coordinates are absent.
- Where a station appears more than once in the price file, the cheapest row is used.
- The public OSRM server is meant for light use. Point `OSRM_BASE_URL` at a self-hosted instance for production traffic.
- Locations are limited to the contiguous USA.
- City coordinates come from [kelvins/US-Cities-Database](https://github.com/kelvins/US-Cities-Database).
