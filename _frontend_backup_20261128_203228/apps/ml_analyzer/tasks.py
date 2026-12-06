from celery import shared_task
from apps.listings.models import Listing
from .services.analyzer import analyze_listing_batch


@shared_task(bind=True, autoretry_for=(), name="ml_analyzer.analyze_batch")
def analyze_batch_task(self, listing_ids, limit=50):
    queryset = Listing.objects.filter(pk__in=listing_ids).order_by("-scraped_at")
    return analyze_listing_batch(queryset=queryset, limit=limit)
