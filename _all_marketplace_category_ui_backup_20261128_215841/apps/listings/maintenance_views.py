import logging

import redis
from config.celery import app as celery_app
from django.conf import settings
from django.db import transaction
from django.db.models import Count
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from .models import Listing, RiskAssessment

logger = logging.getLogger(__name__)

CONFIRM_PHRASE = "УДАЛИТЬ ВСЕ ОБЪЯВЛЕНИЯ"


def _superuser_required(request):
    if not request.user.is_superuser:
        return Response(
            {"detail": "Очистка базы доступна только суперпользователю Django."},
            status=status.HTTP_403_FORBIDDEN,
        )
    return None


def _background_work_state():
    """Fail closed unless Celery is reachable and no jobs are running or queued."""
    try:
        inspector = celery_app.control.inspect(timeout=1.5)
        active = inspector.active()
        reserved = inspector.reserved()
        scheduled = inspector.scheduled()

        # None means that no worker answered. Do not allow destructive work when
        # we cannot prove that the worker is idle.
        if active is None or reserved is None or scheduled is None:
            return None, "Не удалось проверить Celery Worker. Убедись, что Worker запущен, и повтори проверку."

        task_rows = []
        for bucket_name, workers in (("active", active), ("reserved", reserved), ("scheduled", scheduled)):
            for worker_tasks in (workers or {}).values():
                for item in worker_tasks or []:
                    task_rows.append({
                        "state": bucket_name,
                        "name": str(item.get("name") or item.get("type") or "background task"),
                    })

        # Also check the broker queue in case a task has not yet been reserved
        # by a worker. The project uses Celery's default Redis queue.
        client = redis.Redis.from_url(settings.CELERY_BROKER_URL, decode_responses=True)
        try:
            queue_name = str(celery_app.conf.task_default_queue or "celery")
            queued_count = int(client.llen(queue_name))
            unacked_count = int(client.zcard("unacked_index"))
        finally:
            client.close()

        processing_count = RiskAssessment.objects.filter(status=RiskAssessment.Status.PROCESSING).count()
        if task_rows or queued_count or unacked_count or processing_count:
            return {
                "tasks": task_rows[:10],
                "queued_count": queued_count,
                "unacked_count": unacked_count,
                "processing_assessments": processing_count,
            }, None
        return {"idle": True}, None
    except Exception as exc:
        logger.exception("Could not verify background jobs before database cleanup")
        return None, f"Не удалось проверить состояние фоновых задач: {exc}"


@api_view(["GET"])
@permission_classes([IsAdminUser])
def database_status(request):
    denied = _superuser_required(request)
    if denied:
        return denied

    by_platform = list(
        Listing.objects.values("platform")
        .annotate(count=Count("id"))
        .order_by("platform")
    )
    assessments_by_status = {
        row["status"]: row["count"]
        for row in RiskAssessment.objects.values("status").annotate(count=Count("id"))
    }
    return Response({
        "total_listings": Listing.objects.count(),
        "total_assessments": RiskAssessment.objects.count(),
        "by_platform": by_platform,
        "assessments_by_status": assessments_by_status,
        "confirmation_phrase": CONFIRM_PHRASE,
        "deletion_scope": "Объявления и связанные с ними оценки риска. Пользователи, настройки и конфигурация проекта сохраняются.",
    })


@api_view(["POST"])
@permission_classes([IsAdminUser])
def clear_database(request):
    denied = _superuser_required(request)
    if denied:
        return denied

    confirm_text = str(request.data.get("confirm_text", "")).strip()
    if confirm_text != CONFIRM_PHRASE:
        return Response(
            {"detail": f"Для подтверждения введи точную фразу: {CONFIRM_PHRASE}"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    expected_listings = request.data.get("expected_listings")
    try:
        expected_listings = int(expected_listings)
    except (TypeError, ValueError):
        return Response({"detail": "Не передано контрольное количество объявлений. Обнови состояние базы."}, status=400)

    current_count = Listing.objects.count()
    if expected_listings != current_count:
        return Response(
            {"detail": "Количество объявлений изменилось после проверки. Обнови состояние базы и подтверди удаление заново.", "current_listings": current_count},
            status=status.HTTP_409_CONFLICT,
        )

    background_state, background_error = _background_work_state()
    if background_error:
        return Response({"detail": background_error}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    if background_state and not background_state.get("idle"):
        return Response(
            {
                "detail": "Нельзя очищать базу, пока выполняются или ожидают запуска фоновые задачи. Дождись завершения анализа и сбора.",
                "background": background_state,
            },
            status=status.HTTP_409_CONFLICT,
        )

    try:
        with transaction.atomic():
            # Explicitly delete assessments first; Listing also has CASCADE as a
            # safety net for any related rows created by future app versions.
            assessments_before = RiskAssessment.objects.count()
            listings_before = Listing.objects.count()
            RiskAssessment.objects.all().delete()
            Listing.objects.all().delete()
    except Exception:
        logger.exception("Database cleanup failed for user_id=%s", request.user.pk)
        return Response(
            {"detail": "Не удалось очистить базу. Транзакция отменена, данные сохранены."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    logger.warning(
        "Database cleanup completed by superuser_id=%s: listings=%s assessments=%s",
        request.user.pk,
        listings_before,
        assessments_before,
    )
    return Response({
        "status": "cleared",
        "deleted_listings": listings_before,
        "deleted_assessments": assessments_before,
        "message": "Объявления и оценки риска удалены. Пользователи и настройки проекта сохранены.",
    })
