class TripError(Exception):
    status_code = 400


class LocationError(TripError):
    status_code = 400


class RoutingServiceError(TripError):
    status_code = 502


class PlanningError(TripError):
    status_code = 422
