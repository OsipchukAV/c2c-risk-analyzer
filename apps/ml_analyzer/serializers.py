from rest_framework import serializers
from apps.listings.models import Listing, RiskAssessment


class RiskAssessmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = RiskAssessment
        fields = ["status", "model_name", "risk_score", "label", "explanation", "markers", "inference_time_ms", "created_at"]


class ListingSerializer(serializers.ModelSerializer):
    platform_display = serializers.CharField(source="get_platform_display", read_only=True)
    risk_assessment = RiskAssessmentSerializer(read_only=True)

    class Meta:
        model = Listing
        fields = [
            "id", "platform", "platform_display", "external_id", "url", "title", "description",
            "price", "currency", "city", "image_url", "seller_id", "seller_name",
            "published_at", "scraped_at", "risk_assessment",
        ]


class AnalyzeRequestSerializer(serializers.Serializer):
    listing_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False)
    selection = serializers.ChoiceField(choices=("new", "all", "analyzed", "failed"), required=False)
    platform = serializers.ChoiceField(
        choices=("", "kufar", "av_by", "onliner"), required=False, allow_blank=True
    )
    limit = serializers.IntegerField(min_value=1, max_value=500, required=False, default=50)
    only_unanalyzed = serializers.BooleanField(required=False, default=True)
    async_analysis = serializers.BooleanField(required=False, default=False)
