# Fuel Route Planner

A Django API that takes a start and finish inside the USA and returns the driving route, the cheapest places to refuel along it, and the total fuel cost. The vehicle has a 500 mile range and gets 10 miles per gallon.

## Setup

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

Example response (trimmed):

```json
{
  "start": {"label": "Chicago, IL", "latitude": 41.8858, "longitude": -87.6181},
  "finish": {"label": "Miami, FL", "latitude": 25.779, "longitude": -80.1982},
  "distance_miles": 1368.9,
  "duration_hours": 21.86,
  "trip_gallons": 136.89,
  "fuel_stops": [
    {
      "order": 1,
      "name": "Racetrac #2611",
      "city": "Shepherdsville",
      "state": "KY",
      "mile_marker": 329.6,
      "price_per_gallon": 2.959,
      "gallons": 32.96,
      "cost": 97.52
    }
  ],
  "total_gallons_purchased": 86.89,
  "total_fuel_cost": 261.8,
  "map": {"type": "FeatureCollection", "features": []},
  "map_url": "http://localhost:8000/api/route/map/?start=Chicago%2C+IL&finish=Miami%2C+FL"
}
```

`map` is a GeoJSON FeatureCollection holding the route line, start, finish and every fuel stop, so it can be pasted into any GeoJSON viewer.

Errors return `{"error": "..."}` with status 400 (unreadable or non-US location), 422 (no station within range) or 502 (routing service failure).

## How it works

1. **Locations** are resolved from the local `City` table, so geocoding needs no external call.
2. **Route** comes from one request to the public OSRM server (`router.project-osrm.org`, free, no key). Responses are cached for a day, so a repeated trip makes no external call.
3. **Corridor search** samples the route every mile and keeps stations within 10 miles of it, using vectorised numpy distances. Each station gets a mile marker along the route.
4. **Planner** walks the route greedily. It goes to the nearest station that is meaningfully cheaper and buys only what it needs to get there. If nothing ahead is cheaper it fills the tank and heads for the best price within range.
5. **Stop pruning** removes any stop whose removal raises total cost by less than `STOP_PENALTY_DOLLARS`, which keeps plans from containing stops for a gallon or two.

Fuel stations are loaded into memory once, so a request spends most of its time in the OSRM call.

## Settings

Defined in `config/settings.py`:

| Setting | Default | Meaning |
| --- | --- | --- |
| `VEHICLE_RANGE_MILES` | 500 | Maximum distance on a full tank |
| `VEHICLE_MPG` | 10 | Fuel economy |
| `CORRIDOR_RADIUS_MILES` | 10 | How far from the route a station may be |
| `FUEL_PRICE_TOLERANCE` | 0.05 | Price gap in dollars below which two stations are treated as equal |
| `STOP_PENALTY_DOLLARS` | 5.0 | Cost assigned to each stop. Set to 0 for the strict minimum cost |
| `OSRM_BASE_URL` | public OSRM | Override with the `OSRM_BASE_URL` environment variable |

## Assumptions and limits

- The vehicle starts with a full tank and that fuel is not charged, so a trip under 500 miles has no stops and costs nothing.
- The price file has no coordinates. Each station is placed at the centre of its city, which can be several miles from the actual exit, hence the 10 mile corridor. Stations whose city is not in the US cities data (mostly Canadian) are skipped.
- Where a station appears more than once in the price file, the cheapest row is used.
- The public OSRM server is meant for light use. Point `OSRM_BASE_URL` at a self-hosted instance for production traffic.
- Locations are limited to the contiguous USA.
- City coordinates come from [kelvins/US-Cities-Database](https://github.com/kelvins/US-Cities-Database).
