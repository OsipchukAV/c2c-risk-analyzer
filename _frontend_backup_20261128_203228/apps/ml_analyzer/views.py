import logging

from django.db import connection
from django.db.models import Count, Avg
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response

from apps.listings.models import Listing, RiskAssessment
from .serializers import ListingSerializer, AnalyzeRequestSerializer
from .services.analyzer import ListingAnalyzer, analyze_listing_batch
from .services.ollama import OllamaClient, OllamaError
from .tasks import analyze_batch_task
from celery.result import AsyncResult

logger = logging.getLogger(__name__)


class ListingViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated]
    queryset = Listing.objects.select_related("risk_assessment").all().order_by("-scraped_at")
    serializer_class = ListingSerializer
    filterset_fields = ["platform", "city"]
    search_fields = ["title", "description", "seller_name", "external_id"]
    ordering_fields = ["scraped_at", "published_at", "price"]

    @action(detail=True, methods=["post"], permission_classes=[IsAdminUser])
    def analyze(self, request, pk=None):
        listing = self.get_object()
        try:
            assessment = ListingAnalyzer().analyze(listing)
        except OllamaError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except Exception:
            logger.exception("Unexpected error analyzing listing_id=%s", listing.pk)
            return Response(
                {"detail": "Внутренняя ошибка при анализе объявления."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        return Response({
            "listing_id": listing.pk,
            "status": assessment.status,
            "risk_score": assessment.risk_score,
            "label": assessment.label,
            "explanation": assessment.explanation,
            "markers": assessment.markers,
            "inference_time_ms": assessment.inference_time_ms,
            "model_name": assessment.model_name,
        })


@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    checks = {}
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        checks["postgres"] = "ok"
    except Exception:
        logger.exception("PostgreSQL health check failed")
        checks["postgres"] = "error"

    try:
        response = OllamaClient().list_models()
        checks["ollama"] = response
    except OllamaError as exc:
        checks["ollama"] = {"status": "unavailable", "detail": str(exc)}

    db_ok = checks["postgres"] == "ok"
    if db_ok:
        checks["listings_count"] = Listing.objects.count()
    else:
        checks["listings_count"] = None
    checks["status"] = "ok" if db_ok and checks["ollama"].get("status") == "ok" else "degraded"
    # The web application remains usable without the optional inference service.
    return Response(checks, status=200 if db_ok else 503)


@api_view(["GET"])
def statistics(request):
    total = Listing.objects.count()
    assessed = RiskAssessment.objects.filter(status=RiskAssessment.Status.COMPLETED)
    by_platform = list(Listing.objects.values("platform").annotate(count=Count("id")).order_by("platform"))
    by_label = list(assessed.values("label").annotate(count=Count("id")).order_by("label"))
    average_risk = assessed.aggregate(value=Avg("risk_score"))["value"]
    return Response({
        "total_listings": total,
        "analyzed_listings": assessed.count(),
        "pending_listings": max(total - assessed.count(), 0),
        "average_risk_score": round(average_risk, 4) if average_risk is not None else None,
        "by_platform": by_platform,
        "by_risk_label": by_label,
    })


@api_view(["POST"])
@permission_classes([IsAdminUser])
def analyze_batch(request):
    serializer = AnalyzeRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    queryset = Listing.objects.all()
    if data.get("listing_ids"):
        queryset = queryset.filter(pk__in=data["listing_ids"])
    elif data.get("only_unanalyzed", True):
        queryset = queryset.exclude(risk_assessment__status=RiskAssessment.Status.COMPLETED)
    if data.get("async_analysis", False):
        listing_ids = list(queryset.order_by("-scraped_at").values_list("pk", flat=True)[:data.get("limit", 50)])
        task = analyze_batch_task.delay(listing_ids, limit=len(listing_ids))
        return Response({"task_id": task.id, "status": "queued", "listing_count": len(listing_ids)}, status=202)
    result = analyze_listing_batch(queryset=queryset, limit=data.get("limit", 50))
    return Response(result, status=200)


@api_view(["GET"])
@permission_classes([IsAdminUser])
def analyze_task_status(request, task_id):
    task = AsyncResult(task_id)
    payload = {"task_id": task_id, "status": task.status.lower()}
    if task.successful():
        payload["result"] = task.result
    elif task.failed():
        payload["error"] = str(task.result)[:1000]
    return Response(payload)

from django.contrib.auth.decorators import login_required
from django.shortcuts import render


@login_required(login_url="/admin/login/")
def dashboard(request):
    return render(request, "dashboard.html")
