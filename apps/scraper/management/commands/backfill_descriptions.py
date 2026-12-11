import httpx
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from apps.listings.models import Listing, Platform
from apps.scraper.services.kufar import KufarDescriptionLoader, KufarScraper
from apps.scraper.services.onliner import OnlinerDetailsLoader, OnlinerScraper


class Command(BaseCommand):
    help = "Дополняет описания сохранённых объявлений Kufar или Onliner."

    def add_arguments(self, parser):
        parser.add_argument("platform", choices=[Platform.KUFAR, Platform.ONLINER])
        parser.add_argument("--limit", type=int, default=20)
        parser.add_argument("--external-id")

    def handle(self, *args, platform, limit, external_id=None, **options):
        if not 1 <= limit <= 50:
            raise CommandError("Лимит должен быть от 1 до 50.")

        kufar = platform == Platform.KUFAR
        queryset = Listing.objects.filter(platform=platform).order_by("-scraped_at", "-id")
        if external_id:
            queryset = queryset.filter(external_id=external_id)
        elif kufar:
            queryset = queryset.filter(Q(description__isnull=True) | Q(description=""))
        else:
            queryset = queryset.filter(
                Q(raw_metadata__description_source__isnull=True) | ~Q(raw_metadata__description_source="full")
            )
        listings = list(queryset[:limit])

        scraper = KufarScraper() if kufar else OnlinerScraper()
        updated = 0
        with httpx.Client(headers=scraper.HEADERS, timeout=10, follow_redirects=kufar) as client:
            loader = KufarDescriptionLoader(scraper, client) if kufar else OnlinerDetailsLoader(client)
            for listing in listings:
                if kufar:
                    description = loader.fetch(listing.url)
                    updates = {"description": description}
                else:
                    description, photos = loader.fetch(listing.external_id)
                    metadata = {**(listing.raw_metadata or {}), "description_source": "full"}
                    updates = {"description": description, "raw_metadata": metadata}
                    if photos:
                        metadata["photo_urls"] = photos
                        updates["image_url"] = photos[0]
                if description:
                    updated += Listing.objects.filter(
                        pk=listing.pk, description=listing.description, raw_metadata=listing.raw_metadata
                    ).update(**updates)
                if (kufar and loader.blocked) or (
                    not kufar and (loader.rate_limited or loader.consecutive_errors >= 3)
                ):
                    break

        self.stdout.write(
            f"Обновлено: {updated} из {len(listings)}. "
            f"Запросов: {loader.attempts}. HTTP 429: {loader.rate_limited}."
        )
