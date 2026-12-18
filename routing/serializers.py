from rest_framework import serializers


class TripRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=120)
    finish = serializers.CharField(max_length=120)

    def validate(self, attrs):
        start = attrs.get("start")
        finish = attrs.get("finish")
        if start and finish and start.strip().lower() == finish.strip().lower():
            raise serializers.ValidationError("start and finish must be different locations.")
        return attrs
