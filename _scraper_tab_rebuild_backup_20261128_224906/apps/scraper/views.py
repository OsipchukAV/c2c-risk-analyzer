from celery.result import AsyncResult
from django.conf import settings
from redis import Redis
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from .tasks import scrape_batch_task, _stop_key


class ScrapeRequestSerializer(serializers.Serializer):
    platforms = serializers.ListField(
        child=serializers.ChoiceField(choices=("kufar", "av_by", "onliner")),
        min_length=1,
        max_length=3,
    )
    count_per_platform = serializers.IntegerField(min_value=1, max_value=200, default=50)
    kufar_category = serializers.IntegerField(min_value=0, max_value=20000, default=0, required=False)
    avby_category = serializers.ChoiceField(choices=("cars", "moto", "truck"), default="cars", required=False)
    onliner_forum_id = serializers.IntegerField(min_value=1, max_value=100000, default=1178, required=False)
    def validate_kufar_category(self, value):
        from .services.kufar import KufarScraper
        try:
            KufarScraper.build_search_params(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc))
        return value


@api_view(["POST"])
@permission_classes([IsAdminUser])
def start_scraping(request):
    serializer = ScrapeRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    platforms = list(dict.fromkeys(data["platforms"]))

    task = scrape_batch_task.delay(
        platforms=platforms,
        count_per_platform=data["count_per_platform"],
        kufar_category=data.get("kufar_category", 0),
        avby_category=data.get("avby_category", "cars"),
        onliner_forum_id=data.get("onliner_forum_id", 1178),
    )
    return Response({
        "task_id": task.id,
        "status": "queued",
        "platforms": platforms,
        "count_per_platform": data["count_per_platform"],
        "total_target": len(platforms) * data["count_per_platform"],
    }, status=status.HTTP_202_ACCEPTED)


@api_view(["GET"])
@permission_classes([IsAdminUser])
def scrape_task_status(request, task_id):
    task = AsyncResult(task_id)
    state = task.state.lower()
    payload = {"task_id": task_id, "status": state}
    if state in {"started", "progress"} and isinstance(task.info, dict):
        payload["progress"] = task.info
    if task.successful():
        payload["result"] = task.result
    elif task.failed():
        payload["error"] = str(task.result)[:1000]
    return Response(payload)


@api_view(["POST"])
@permission_classes([IsAdminUser])
def stop_scrape_task(request, task_id):
    task = AsyncResult(task_id)
    if task.ready():
        return Response({"status": "finished", "detail": "Задача уже завершена."})

    try:
        client = Redis.from_url(settings.CELERY_BROKER_URL, decode_responses=True)
        client.set(_stop_key(task_id), "1", ex=60 * 60)
        client.close()
    except Exception as exc:
        return Response(
            {"detail": f"Не удалось передать запрос остановки в Redis: {exc}"},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return Response({"status": "stop_requested", "detail": "Запрос остановки отправлен. Парсер завершит текущий сетевой шаг и остановится."})
