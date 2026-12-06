import logging

from celery import shared_task
from apps.listings.models import Listing
from .services.analyzer import analyze_listing_batch

logger = logging.getLogger(__name__)


@shared_task(bind=True, autoretry_for=(), name="ml_analyzer.analyze_batch")
def analyze_batch_task(self, listing_ids, limit=50):
    queryset = Listing.objects.filter(pk__in=listing_ids).order_by("-scraped_at")

    def publish_progress(progress):
        try:
            self.update_state(state="PROGRESS", meta=progress)
        except Exception:
            logger.exception("Could not publish analysis progress for task %s", self.request.id)

    return analyze_listing_batch(
        queryset=queryset,
        limit=limit,
        progress_callback=publish_progress,
    )
