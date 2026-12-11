from __future__ import annotations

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

DETAIL_FIELDS = (
    "category",
    "category_id",
    "forum_id",
    "pages_scanned",
    "rows_seen",
    "valid_ids",
    "valid_topics",
    "unique_ids_seen",
    "unique_topics_seen",
    "database_duplicates",
    "repeated_in_run",
    "duplicates_skipped",
    "invalid_rows",
    "invalid_topic_rows",
    "company_ads_skipped",
    "saved_without_price",
    "description_stats",
    "consecutive_no_new_pages",
    "repeated_page_count",
    "page_diagnostics",
    "end_reason",
    "last_page_diagnostics",
)


def _redis_client():
    return redis.Redis.from_url(settings.CELERY_BROKER_URL, decode_responses=True)


def _stop_key(task_id: str) -> str:
    return f"c2c:scraper:stop:{task_id}"


def _platform_status(saved: int, target: int, end_reason: str, stopped: bool) -> str:
    if stopped or end_reason == "stop_requested":
        return "stopped"
    if saved >= target or end_reason == "target_reached":
        return "completed"
    if end_reason in {"no_cards_first_page", "blocked_or_markup_changed", "invalid_api_response"}:
        return "failed"
    return "partial"


@shared_task(bind=True, name="scraper.scrape_batch")
def scrape_batch_task(
    self,
    platforms,
    count_per_platform=50,
    kufar_category=0,
    avby_category="cars",
    onliner_forum_id=286,
):
    """Run selected scrapers sequentially with one shared telemetry contract."""
    platforms = list(dict.fromkeys(platforms or []))
    count_per_platform = min(max(1, int(count_per_platform)), 200)
    task_id = self.request.id
    stop_key = _stop_key(task_id)
    try:
        redis_client = _redis_client()
    except Exception:
        logger.exception("Cannot create Redis client for scrape task %s", task_id)
        redis_client = None

    results = {}
    errors = []
    total_saved = 0
    completed_platforms = 0
    total_target = len(platforms) * count_per_platform
    stop_observed = False

    def should_stop():
        nonlocal stop_observed
        if redis_client is None:
            return False
        try:
            requested = redis_client.get(stop_key) == "1"
            stop_observed = stop_observed or requested
            return requested
        except redis.RedisError:
            logger.exception("Could not read scrape stop flag for task %s", task_id)
            return False

    def publish(payload):
        try:
            self.update_state(state="PROGRESS", meta=payload)
        except Exception:
            logger.exception("Could not publish scrape progress for task %s", task_id)

    runner_map = {
        "kufar": lambda callback: KufarScraper().scrape_new(
            target_count=count_per_platform,
            cat=kufar_category,
            max_pages=30,
            progress_callback=callback,
            should_stop=should_stop,
        ),
        "av_by": lambda callback: AvByScraper().scrape_new(
            target_count=count_per_platform,
            category=avby_category,
            max_pages=30,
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
        "message": "Подготовка выбранных парсеров",
        "platform": None,
        "platform_label": "",
        "platform_index": 0,
        "platforms_total": len(platforms),
        "current_saved": 0,
        "total_saved": 0,
        "total_target": total_target,
        "overall_percent": 0,
        "completed_platforms": 0,
        "by_platform": {},
    })

    try:
        for platform_index, platform in enumerate(platforms, start=1):
            if platform not in runner_map:
                errors.append({"platform": platform, "error": f"Неизвестная площадка: {platform}"})
                continue
            if should_stop():
                break

            label = PLATFORM_LABELS[platform]
            saved_before = total_saved
            local_result = {
                "platform": platform,
                "platform_label": label,
                "saved": 0,
                "target": count_per_platform,
                "status": "running",
                "pages_scanned": 0,
                "rows_seen": 0,
                "valid_ids": 0,
                "unique_ids_seen": 0,
                "database_duplicates": 0,
                "repeated_in_run": 0,
                "duplicates_skipped": 0,
                "invalid_rows": 0,
                "saved_without_price": 0,
                "page_diagnostics": [],
                "end_reason": "starting",
            }

            def callback(parser_payload, *, _platform=platform, _index=platform_index, _label=label, _saved_before=saved_before):
                local_result["saved"] = int(parser_payload.get("saved_count", local_result["saved"]) or 0)
                for field in DETAIL_FIELDS:
                    if field in parser_payload:
                        local_result[field] = parser_payload[field]

                current_total = _saved_before + local_result["saved"]
                by_platform = dict(results)
                by_platform[_platform] = dict(local_result)
                percent = (current_total / total_target * 100) if total_target else 0
                publish({
                    **parser_payload,
                    "phase": parser_payload.get("phase", "scraping"),
                    "message": parser_payload.get("message", f"Сбор: {_label}"),
                    "platform": _platform,
                    "platform_label": _label,
                    "platform_index": _index,
                    "platforms_total": len(platforms),
                    "current_saved": local_result["saved"],
                    "total_saved": current_total,
                    "total_target": total_target,
                    "overall_percent": round(min(100, percent), 1),
                    "completed_platforms": completed_platforms,
                    "by_platform": by_platform,
                })

            try:
                saved = runner_map[platform](callback)
                local_result["saved"] = int(saved or 0)
                local_result["status"] = _platform_status(
                    local_result["saved"],
                    count_per_platform,
                    str(local_result.get("end_reason") or ""),
                    should_stop(),
                )
                if local_result["status"] == "completed":
                    local_result["end_reason"] = "target_reached"
                elif not local_result.get("end_reason"):
                    local_result["end_reason"] = "ended_before_target"
            except Exception as exc:
                local_result["status"] = "failed"
                local_result["error"] = str(exc)[:1200]
                local_result["end_reason"] = "exception"
                errors.append({"platform": platform, "error": str(exc)[:1200]})
                logger.exception("Scraper failed for platform %s in task %s", platform, task_id)

            total_saved += local_result["saved"]
            results[platform] = local_result
            completed_platforms += 1
            publish({
                "phase": "platform_completed",
                "message": f"{label}: {local_result['saved']} / {count_per_platform} · {local_result['status']}",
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
        partial_platforms = [key for key, value in results.items() if value.get("status") == "partial"]
        failed_platforms = [key for key, value in results.items() if value.get("status") == "failed"]
        final_phase = "stopped" if stopped else "finished_partial" if partial_platforms or failed_platforms else "finished"
        final_message = (
            f"Сбор остановлен · сохранено {total_saved} из {total_target}"
            if stopped else
            f"Сбор завершён частично · сохранено {total_saved} из {total_target}"
            if partial_platforms or failed_platforms else
            f"Сбор завершён · сохранено {total_saved} из {total_target}"
        )
        publish({
            "phase": final_phase,
            "message": final_message,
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
        if redis_client is not None:
            try:
                redis_client.delete(stop_key)
                redis_client.close()
            except redis.RedisError:
                logger.exception("Could not clean scrape stop flag for task %s", task_id)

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
