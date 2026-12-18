from django.urls import path

from routing import views

urlpatterns = [
    path("route/", views.TripPlanView.as_view(), name="route"),
    path("route/map/", views.TripMapView.as_view(), name="route-map"),
]
