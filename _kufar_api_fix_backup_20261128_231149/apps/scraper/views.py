from celery.result import AsyncResult
from django.conf import settings
from redis import Redis
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from .tasks import _stop_key, scrape_batch_task


class ScrapeRequestSerializer(serializers.Serializer):
    platforms = serializers.ListField(
        child=serializers.ChoiceField(choices=("kufar", "av_by", "onliner")),
        min_length=1,
        max_length=3,
    )
    count_per_platform = serializers.IntegerField(min_value=1, max_value=200, default=50)
    # 0 means no category filter. The default 5000 is the baseline project's
    # previously working broad Kufar category and is passed as `prn`.
    kufar_category = serializers.IntegerField(min_value=0, max_value=20000, default=5000, required=False)
    avby_category = serializers.ChoiceField(choices=("cars", "moto", "truck"), default="cars", required=False)
    onliner_forum_id = serializers.IntegerField(min_value=1, max_value=100000, default=286, required=False)

    def validate_platforms(self, value):
        return list(dict.fromkeys(value))


@api_view(["POST"])
@permission_classes([IsAdminUser])
def start_scraping(request):
    serializer = ScrapeRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    platforms = data["platforms"]
    count = data["count_per_platform"]

    task = scrape_batch_task.delay(
        platforms=platforms,
        count_per_platform=count,
        kufar_category=data.get("kufar_category", 5000),
        avby_category=data.get("avby_category", "cars"),
        onliner_forum_id=data.get("onliner_forum_id", 286),
    )
    return Response({
        "task_id": task.id,
        "status": "queued",
        "platforms": platforms,
        "count_per_platform": count,
        "total_target": len(platforms) * count,
    }, status=status.HTTP_202_ACCEPTED)


@api_view(["GET"])
@permission_classes([IsAdminUser])
def scrape_task_status(request, task_id):
    task = AsyncResult(task_id)
    state = task.state.lower()
    payload = {"task_id": task_id, "status": state}
    if isinstance(task.info, dict) and state in {"started", "progress", "retry"}:
        payload["progress"] = task.info
    if task.successful():
        payload["result"] = task.result
    elif task.failed():
        payload["error"] = str(task.result)[:1200]
    return Response(payload)


@api_view(["POST"])
@permission_classes([IsAdminUser])
def stop_scrape_task(request, task_id):
    task = AsyncResult(task_id)
    if task.ready():
        return Response({"status": "finished", "detail": "Задача уже завершена."})
    client = None
    try:
        client = Redis.from_url(settings.CELERY_BROKER_URL, decode_responses=True)
        client.set(_stop_key(task_id), "1", ex=60 * 60)
    except Exception as exc:
        return Response(
            {"detail": f"Не удалось передать запрос остановки в Redis: {exc}"},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
    return Response({
        "status": "stop_requested",
        "detail": "Запрос остановки отправлен. Парсер завершит текущий сетевой шаг и остановится.",
    })
