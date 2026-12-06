from collections import Counter

from django.core.management.base import BaseCommand

from apps.listings.models import Listing
from apps.listings.category_classifier import classify_listing_category


class Command(BaseCommand):
    help = "Add normalized category metadata to collected listings."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Show assignments without saving them")
        parser.add_argument("--overwrite", action="store_true", help="Recalculate existing normalized categories")

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        overwrite = options["overwrite"]
        counts = Counter()
        updated = 0
        skipped = 0

        queryset = Listing.objects.all().only("id", "platform", "title", "description", "raw_metadata")
        total = queryset.count()
        self.stdout.write(f"Classifying {total} listings...")

        for listing in queryset.iterator(chunk_size=200):
            metadata = dict(listing.raw_metadata or {})
            if metadata.get("normalized_category") and not overwrite:
                skipped += 1
                counts[metadata["normalized_category"]] += 1
                continue

            classification = classify_listing_category(
                platform=listing.platform,
                title=listing.title,
                description=listing.description or "",
                raw_metadata=metadata,
            )
            metadata.update(classification)
            counts[classification["normalized_category"]] += 1
            updated += 1

            if not dry_run:
                listing.raw_metadata = metadata
                listing.save(update_fields=["raw_metadata"])

        mode = "DRY RUN — nothing saved" if dry_run else "Saved"
        self.stdout.write(self.style.SUCCESS(f"{mode}. Updated: {updated}; skipped: {skipped}"))
        self.stdout.write("Category distribution:")
        for category, count in sorted(counts.items()):
            self.stdout.write(f"  {category}: {count}")
