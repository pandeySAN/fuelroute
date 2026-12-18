from rest_framework import serializers


class TripRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=120)
    finish = serializers.CharField(max_length=120)
