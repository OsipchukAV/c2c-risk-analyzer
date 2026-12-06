import logging

import redis
from celery import shared_task
from django.conf import settings

from .services.av_by import AvByScraper
from .services.kufar import KufarScraper
from .services.onliner import OnlinerScraper

logger = logging.getLogger(__name__)

PLATFORM_LABELS = {
    "kufar": "Kufar.by",
    "av_by": "av.by",
    "onliner": "Onliner Барахолка",
}

PROGRESS_DETAIL_FIELDS = (
    "pages_scanned",
    "rows_seen",
    "valid_topics",
    "duplicates_skipped",
    "invalid_topic_rows",
    "saved_without_price",
    "consecutive_no_new_pages",
    "database_duplicates",
    "repeated_in_run",
    "unique_topics_seen",
    "ads_received",
    "company_ads_skipped",
    "invalid_ads_skipped",
    "category_id",
    "next_cursor_available",
    "repeated_page_count",
    "last_page_requested_url",
    "last_page_final_url",
    "last_page_fingerprint",
    "last_page_first_ids",
    "last_page_last_ids",
    "page_diagnostics",
    "last_page_diagnostics",
    "end_reason",
)


def _redis_client():
    return redis.Redis.from_url(settings.CELERY_BROKER_URL, decode_responses=True)


def _stop_key(task_id):
    return f"c2c:scraper:stop:{task_id}"


@shared_task(bind=True, name="scraper.scrape_batch")
def scrape_batch_task(
    self,
    platforms,
    count_per_platform=50,
    kufar_category=5000,
    avby_category="cars",
    onliner_forum_id=1178,
):
    """Run selected marketplace parsers sequentially and report partial results honestly."""
    client = _redis_client()
    task_id = self.request.id
    stop_key = _stop_key(task_id)
    results = {}
    errors = []
    total_saved = 0
    completed_platforms = 0
    total_target = len(platforms) * count_per_platform
    stop_observed = False

    def should_stop():
        nonlocal stop_observed
        try:
            requested = client.get(stop_key) == "1"
            stop_observed = stop_observed or requested
            return requested
        except redis.RedisError:
            logger.exception("Could not read scraper stop flag")
            return False

    def publish(payload):
        try:
            self.update_state(state="PROGRESS", meta=payload)
        except Exception:
            logger.exception("Could not publish scraper progress for task %s", task_id)

    runners = {
        "kufar": lambda callback: KufarScraper().scrape_new(
            target_count=count_per_platform,
            cat=(kufar_category or None),
            max_pages=25,
            progress_callback=callback,
            should_stop=should_stop,
        ),
        "av_by": lambda callback: AvByScraper().scrape_new(
            target_count=count_per_platform,
            category=avby_category,
            progress_callback=callback,
            should_stop=should_stop,
        ),
        "onliner": lambda callback: OnlinerScraper().scrape_new(
            target_count=count_per_platform,
            forum_id=onliner_forum_id,
            max_pages=100,
            progress_callback=callback,
            should_stop=should_stop,
        ),
    }

    publish({
        "phase": "starting",
        "message": "Подготовка парсеров",
        "platform": None,
        "platform_label": "",
        "platform_index": 0,
        "platforms_total": len(platforms),
        "current_saved": 0,
        "total_saved": 0,
        "total_target": total_target,
        "overall_percent": 0,
        "by_platform": {},
    })

    try:
        for platform_index, platform in enumerate(platforms, start=1):
            if should_stop():
                break

            platform_saved_before = total_saved
            local_result = {
                "saved": 0,
                "target": count_per_platform,
                "status": "running",
            }
            label = PLATFORM_LABELS.get(platform, platform)

            def callback(payload, *, _platform=platform, _index=platform_index, _label=label, _saved_before=platform_saved_before):
                current_saved = int(payload.get("saved_count", local_result["saved"]) or 0)
                local_result["saved"] = current_saved
                for field in PROGRESS_DETAIL_FIELDS:
                    if field in payload:
                        local_result[field] = payload[field]

                current_total = _saved_before + current_saved
                by_platform = dict(results)
                by_platform[_platform] = dict(local_result)
                percent = (current_total / total_target * 100) if total_target else 0
                publish({
                    **payload,
                    "phase": payload.get("phase", "scraping"),
                    "message": payload.get("message", f"Сбор: {_label}"),
                    "platform": _platform,
                    "platform_label": _label,
                    "platform_index": _index,
                    "platforms_total": len(platforms),
                    "current_saved": current_saved,
                    "total_saved": current_total,
                    "total_target": total_target,
                    "overall_percent": round(min(100, percent), 1),
                    "completed_platforms": completed_platforms,
                    "by_platform": by_platform,
                })

            try:
                saved = runners[platform](callback)
                local_result["saved"] = int(saved or 0)
                if should_stop() or local_result.get("end_reason") == "stop_requested":
                    local_result["status"] = "stopped"
                elif local_result["saved"] >= count_per_platform:
                    local_result["status"] = "completed"
                    local_result.setdefault("end_reason", "target_reached")
                else:
                    # A clean task may still collect fewer than requested when the
                    # site has no more eligible records or the feed/parser reaches
                    # its safety boundary. Do not label this as a full completion.
                    local_result["status"] = "partial"
                    local_result.setdefault("end_reason", "ended_before_target")
            except Exception as exc:
                local_result["status"] = "failed"
                local_result["error"] = str(exc)[:1000]
                errors.append({"platform": platform, "error": str(exc)[:1000]})
                logger.exception("Scraper failed for platform %s", platform)

            total_saved += local_result["saved"]
            results[platform] = local_result
            completed_platforms += 1
            publish({
                "phase": "stopped" if local_result["status"] == "stopped" else "platform_completed",
                "message": f"{label}: сохранено {local_result['saved']} из {count_per_platform} · {local_result['status']}",
                "platform": platform,
                "platform_label": label,
                "platform_index": platform_index,
                "platforms_total": len(platforms),
                "current_saved": local_result["saved"],
                "total_saved": total_saved,
                "total_target": total_target,
                "overall_percent": round(min(100, total_saved / total_target * 100), 1) if total_target else 100,
                "completed_platforms": completed_platforms,
                "by_platform": dict(results),
            })

            if should_stop():
                break

        stopped = should_stop() or any(item.get("status") == "stopped" for item in results.values())
        partial_platforms = [
            key for key, value in results.items()
            if value.get("status") == "partial"
        ]
        failed_platforms = [
            key for key, value in results.items()
            if value.get("status") == "failed"
        ]
        publish({
            "phase": "stopped" if stopped else ("finished_partial" if partial_platforms or failed_platforms else "finished"),
            "message": (
                f"Сбор остановлен. Сохранено {total_saved} новых объявлений"
                if stopped else
                f"Сбор завершён частично. Сохранено {total_saved} новых объявлений"
                if partial_platforms or failed_platforms else
                f"Сбор завершён. Сохранено {total_saved} новых объявлений"
            ),
            "platform": None,
            "platform_label": "",
            "platform_index": completed_platforms,
            "platforms_total": len(platforms),
            "current_saved": 0,
            "total_saved": total_saved,
            "total_target": total_target,
            "overall_percent": round(min(100, total_saved / total_target * 100), 1) if total_target else 100,
            "completed_platforms": completed_platforms,
            "partial_platforms": partial_platforms,
            "failed_platforms": failed_platforms,
            "by_platform": dict(results),
        })
    finally:
        try:
            client.delete(stop_key)
            client.close()
        except redis.RedisError:
            logger.exception("Could not clean scraper stop flag")

    stopped = stop_observed or any(item.get("status") == "stopped" for item in results.values())
    partial_platforms = [key for key, value in results.items() if value.get("status") == "partial"]
    failed_platforms = [key for key, value in results.items() if value.get("status") == "failed"]

    return {
        "total_saved": total_saved,
        "total_target": total_target,
        "by_platform": results,
        "errors": errors,
        "stopped": stopped,
        "partial": bool(partial_platforms or failed_platforms),
        "partial_platforms": partial_platforms,
        "failed_platforms": failed_platforms,
        "completed_platforms": completed_platforms,
        "requested_platforms": platforms,
    }
