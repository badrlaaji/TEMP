from rest_framework import serializers

from .models import Dht11


class DHT11serialize(serializers.ModelSerializer):
    class Meta:
        model = Dht11
        fields = ["id", "temperature", "humidity", "date"]
        read_only_fields = ["id", "date"]

    def validate_temperature(self, value):
        # plage physique large : rejette les valeurs aberrantes (NaN, -999, etc.)
        if value != value or not -50 <= value <= 100:
            raise serializers.ValidationError("Température hors de la plage du capteur (-50 à 100 °C).")
        return value

    def validate_humidity(self, value):
        if value != value or not 0 <= value <= 100:
            raise serializers.ValidationError("Humidité hors de la plage 0 à 100 %.")
        return value
