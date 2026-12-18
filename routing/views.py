from urllib.parse import urlencode

from django.http import HttpResponse
from django.shortcuts import render
from django.views import View
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.exceptions import TripError
from routing.serializers import TripRequestSerializer
from routing.services.trip import plan_trip


class TripPlanView(APIView):
    def get(self, request):
        return self.respond(request, request.query_params)

    def post(self, request):
        return self.respond(request, request.data)

    def respond(self, request, data):
        serializer = TripRequestSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        start, finish = serializer.validated_data["start"], serializer.validated_data["finish"]

        try:
            trip = plan_trip(start, finish)
        except TripError as error:
            return Response({"error": str(error)}, status=error.status_code)

        map_url = request.build_absolute_uri("/api/route/map/") + "?" + urlencode(
            {"start": start, "finish": finish}
        )
        return Response({**trip, "map_url": map_url})


class TripMapView(View):
    def get(self, request):
        serializer = TripRequestSerializer(data=request.GET)
        if not serializer.is_valid():
            return HttpResponse("Provide both 'start' and 'finish' query parameters.", status=400)

        try:
            trip = plan_trip(serializer.validated_data["start"], serializer.validated_data["finish"])
        except TripError as error:
            return HttpResponse(str(error), status=error.status_code)

        api_url = request.build_absolute_uri("/api/route/") + "?" + urlencode(
            {"start": serializer.validated_data["start"], "finish": serializer.validated_data["finish"]}
        )
        return render(request, "routing/map.html", {"trip": trip, "api_url": api_url})
