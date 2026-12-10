from rest_framework import serializers


class TopCountrySerializer(serializers.Serializer):
    code = serializers.CharField(max_length=2)
    name = serializers.CharField()
    visits = serializers.IntegerField(min_value=0)
    percentage = serializers.FloatField(min_value=0, max_value=100)


class VisitorStatsSerializer(serializers.Serializer):
    total_visits = serializers.IntegerField(min_value=0)
    today_visits = serializers.IntegerField(min_value=0)
    online_visitors = serializers.IntegerField(min_value=0)
    countries_count = serializers.IntegerField(min_value=0)
    top_countries = TopCountrySerializer(many=True)
