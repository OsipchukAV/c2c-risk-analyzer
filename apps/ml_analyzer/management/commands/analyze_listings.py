from django.core.management.base import BaseCommand, CommandError
from apps.listings.models import Listing, RiskAssessment
from apps.ml_analyzer.services.analyzer import analyze_listing_batch


class Command(BaseCommand):
    help = "Анализирует объявления локальной LLM и Isolation Forest"

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50)
        parser.add_argument("--all", action="store_true", dest="all_listings")

    def handle(self, *args, **options):
        queryset = Listing.objects.all().order_by("-scraped_at")
        if not options["all_listings"]:
            queryset = queryset.exclude(risk_assessment__status=RiskAssessment.Status.COMPLETED)
        result = analyze_listing_batch(queryset, limit=options["limit"])
        if result.get("stopped"):
            raise CommandError(f"{result['message']} Осталось: {result['remaining']}")
        self.stdout.write(self.style.SUCCESS(
            f"Готово. Успешно: {result['processed']}; ошибок: {result['failed']}"
        ))
        for error in result["errors"][:10]:
            self.stderr.write(f"Объявление #{error['listing_id']}: {error['error']}")
