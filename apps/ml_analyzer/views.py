import logging
from collections import defaultdict

from celery.result import AsyncResult
from django.db import connection
from django.db.models import Avg, Case, Count, F, FloatField, Max, Q, When
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response

from apps.listings.models import Listing, RiskAssessment
from .serializers import ListingSerializer, AnalyzeRequestSerializer
from .services.analyzer import ListingAnalyzer, analyze_listing_batch
from .services.ollama import OllamaClient, OllamaError
from .tasks import analyze_batch_task

logger = logging.getLogger(__name__)


class ListingViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated]
    queryset = Listing.objects.select_related("risk_assessment").all().order_by("-scraped_at")
    serializer_class = ListingSerializer
    filterset_fields = ["platform", "city"]
    search_fields = ["title", "description", "seller_name", "external_id"]
    ordering_fields = ["scraped_at", "published_at", "price", "risk_assessment__risk_score"]

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        order = self.request.query_params.get("ordering", "")
        field = order.removeprefix("-")
        if self.action != "list" or field not in {"risk", "anomaly"}:
            return queryset

        completed = Q(risk_assessment__status=RiskAssessment.Status.COMPLETED)
        if field == "anomaly":
            queryset = queryset.alias(
                listing_anomaly_text=KeyTextTransform("anomaly_score", "risk_assessment__markers")
            )
            completed &= Q(listing_anomaly_text__regex=r"^[0-9]+([.][0-9]+)?$")
            value = Cast("listing_anomaly_text", FloatField())
        else:
            value = F("risk_assessment__risk_score")
        queryset = queryset.alias(listing_order_score=Case(When(completed, then=value), output_field=FloatField()))
        score = F("listing_order_score")
        ordered_score = score.desc(nulls_last=True) if order.startswith("-") else score.asc(nulls_last=True)
        return queryset.order_by(ordered_score, "-pk")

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
        checks["ollama"] = OllamaClient().list_models()
    except OllamaError as exc:
        checks["ollama"] = {"status": "unavailable", "detail": str(exc)}

    db_ok = checks["postgres"] == "ok"
    checks["listings_count"] = Listing.objects.count() if db_ok else None
    ollama_ok = isinstance(checks.get("ollama"), dict) and checks["ollama"].get("status") == "ok"
    checks["status"] = "ok" if db_ok and ollama_ok else "degraded"
    return Response(checks, status=200 if db_ok else 503)


@api_view(["GET"])
def statistics(request):
    total = Listing.objects.count()
    completed = RiskAssessment.objects.filter(status=RiskAssessment.Status.COMPLETED)
    average_risk = completed.aggregate(value=Avg("risk_score"))["value"]

    by_platform = list(
        Listing.objects.values("platform")
        .annotate(
            count=Count("id"),
            analyzed=Count("risk_assessment", filter=Q(risk_assessment__status=RiskAssessment.Status.COMPLETED)),
            average_risk=Avg("risk_assessment__risk_score", filter=Q(risk_assessment__status=RiskAssessment.Status.COMPLETED)),
        )
        .order_by("platform")
    )
    by_label = list(completed.values("label").annotate(count=Count("id")).order_by("label"))

    # JSONField is read in one query and grouped in Python to keep this portable
    # across supported PostgreSQL versions and avoid assumptions about old rows.
    grouped = defaultdict(lambda: {"count": 0, "risk_sum": 0.0, "anomaly_count": 0, "max_anomaly_score": 0.0})
    for row in completed.values("risk_score", "markers", "listing__raw_metadata"):
        listing_metadata = row.get("listing__raw_metadata") or {}
        markers = row.get("markers") or {}
        if not isinstance(listing_metadata, dict):
            listing_metadata = {}
        if not isinstance(markers, dict):
            markers = {}
        group_name = listing_metadata.get("anomaly_group") or markers.get("anomaly_group") or "other"
        anomaly_score = markers.get("anomaly_score")
        try:
            anomaly_score = max(0.0, float(anomaly_score)) if anomaly_score is not None else 0.0
        except (TypeError, ValueError):
            anomaly_score = 0.0
        item = grouped[str(group_name)]
        item["count"] += 1
        item["risk_sum"] += float(row.get("risk_score") or 0.0)
        item["anomaly_count"] += int(anomaly_score > 0)
        item["max_anomaly_score"] = max(item["max_anomaly_score"], anomaly_score)

    by_anomaly_group = [
        {
            "group": group_name,
            "count": values["count"],
            "average_risk_score": round(values["risk_sum"] / values["count"], 4) if values["count"] else None,
            "anomaly_count": values["anomaly_count"],
            "max_anomaly_score": round(values["max_anomaly_score"], 4),
        }
        for group_name, values in sorted(grouped.items())
    ]

    status_counts = {row["status"]: row["count"] for row in RiskAssessment.objects.values("status").annotate(count=Count("id"))}
    assessment_count = sum(status_counts.values())
    last_analyzed_at = completed.aggregate(value=Max("created_at"))["value"]
    average_inference = completed.aggregate(value=Avg("inference_time_ms"))["value"]

    top_risk = []
    for assessment in completed.select_related("listing").order_by("-risk_score", "-created_at")[:8]:
        listing = assessment.listing
        metadata = listing.raw_metadata if isinstance(listing.raw_metadata, dict) else {}
        markers = assessment.markers if isinstance(assessment.markers, dict) else {}
        top_risk.append({
            "listing_id": listing.pk,
            "title": listing.title,
            "platform": listing.get_platform_display(),
            "url": listing.url,
            "risk_score": assessment.risk_score,
            "label": assessment.label,
            "anomaly_group": metadata.get("anomaly_group") or markers.get("anomaly_group") or "other",
            "anomaly_score": markers.get("anomaly_score"),
            "explanation": assessment.explanation,
        })

    top_anomalies = []
    anomaly_rows = []
    for assessment in completed.select_related("listing"):
        markers = assessment.markers if isinstance(assessment.markers, dict) else {}
        try:
            score = float(markers.get("anomaly_score") or 0)
        except (TypeError, ValueError):
            score = 0.0
        if score > 0:
            metadata = assessment.listing.raw_metadata if isinstance(assessment.listing.raw_metadata, dict) else {}
            anomaly_rows.append((score, assessment, metadata))
    for score, assessment, metadata in sorted(anomaly_rows, key=lambda item: item[0], reverse=True)[:8]:
        top_anomalies.append({
            "listing_id": assessment.listing_id,
            "title": assessment.listing.title,
            "platform": assessment.listing.get_platform_display(),
            "url": assessment.listing.url,
            "risk_score": assessment.risk_score,
            "anomaly_score": round(score, 4),
            "anomaly_group": metadata.get("anomaly_group", "other"),
        })

    return Response({
        "total_listings": total,
        "analyzed_listings": completed.count(),
        "pending_listings": max(total - completed.count(), 0),
        "average_risk_score": round(average_risk, 4) if average_risk is not None else None,
        "by_platform": by_platform,
        "by_risk_label": by_label,
        "by_anomaly_group": by_anomaly_group,
        "assessment_status": {
            "completed": status_counts.get(RiskAssessment.Status.COMPLETED, 0),
            "processing": status_counts.get(RiskAssessment.Status.PROCESSING, 0),
            "pending": status_counts.get(RiskAssessment.Status.PENDING, 0),
            "failed": status_counts.get(RiskAssessment.Status.FAILED, 0),
            "without_assessment": max(total - assessment_count, 0),
        },
        "average_inference_time_ms": round(average_inference) if average_inference is not None else None,
        "last_analyzed_at": last_analyzed_at,
        "top_risk": top_risk,
        "top_anomalies": top_anomalies,
    })


@api_view(["POST"])
@permission_classes([IsAdminUser])
def analyze_batch(request):
    serializer = AnalyzeRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    queryset = Listing.objects.all()

    listing_ids = data.get("listing_ids")
    if listing_ids is not None:
        queryset = queryset.filter(pk__in=listing_ids)
    else:
        selection = data.get("selection")
        if selection == "new":
            queryset = queryset.filter(
                Q(risk_assessment__isnull=True)
                | Q(risk_assessment__status=RiskAssessment.Status.PENDING)
            )
        elif selection == "analyzed":
            queryset = queryset.filter(risk_assessment__status=RiskAssessment.Status.COMPLETED)
        elif selection == "failed":
            queryset = queryset.filter(risk_assessment__status=RiskAssessment.Status.FAILED)
        elif selection == "all":
            pass
        elif data.get("only_unanalyzed", True):
            queryset = queryset.exclude(risk_assessment__status=RiskAssessment.Status.COMPLETED)

    if data.get("platform"):
        queryset = queryset.filter(platform=data["platform"])

    listing_ids_to_process = list(
        queryset.order_by("-scraped_at").values_list("pk", flat=True)[:data.get("limit", 150)]
    )
    if not listing_ids_to_process:
        return Response({"status": "empty", "listing_count": 0, "detail": "Нет объявлений, подходящих под выбранные условия."})

    if data.get("async_analysis", True):
        task = analyze_batch_task.delay(listing_ids_to_process, limit=len(listing_ids_to_process))
        return Response({
            "task_id": task.id,
            "status": "queued",
            "listing_count": len(listing_ids_to_process),
            "selection": data.get("selection", "legacy"),
        }, status=202)

    result = analyze_listing_batch(queryset=Listing.objects.filter(pk__in=listing_ids_to_process), limit=len(listing_ids_to_process))
    return Response(result, status=503 if result.get("stopped") else 200)


@api_view(["GET"])
@permission_classes([IsAdminUser])
def analyze_task_status(request, task_id):
    task = AsyncResult(task_id)
    task_state = task.state.lower()
    payload = {"task_id": task_id, "status": task_state}
    if task_state in {"started", "progress"} and isinstance(task.info, dict):
        payload["progress"] = task.info
    if task.successful():
        payload["result"] = task.result
    elif task.failed():
        payload["error"] = str(task.result)[:1000]
    return Response(payload)


@login_required(login_url="/admin/login/")
def dashboard(request):
    return render(request, "dashboard.html")
