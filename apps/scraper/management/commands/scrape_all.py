from django.core.management.base import BaseCommand
from apps.scraper.services.kufar import KufarScraper
from apps.scraper.services.av_by import AvByScraper
from apps.scraper.services.onliner import OnlinerScraper


class Command(BaseCommand):
    help = "Последовательно запускает сбор объявлений со всех поддерживаемых площадок"

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=20, help="Количество новых объявлений на площадку")

    def handle(self, *args, **options):
        count = max(1, min(options["count"], 200))
        scrapers = [
            ("Kufar", lambda: KufarScraper().scrape_new(target_count=count)),
            ("av.by", lambda: AvByScraper().scrape_new(target_count=count)),
            ("Onliner", lambda: OnlinerScraper().scrape_new(target_count=count)),
        ]
        total = 0
        for name, run in scrapers:
            try:
                saved = run()
                total += saved
                self.stdout.write(self.style.SUCCESS(f"{name}: добавлено {saved}"))
            except Exception as exc:
                self.stderr.write(self.style.ERROR(f"{name}: ошибка сбора: {exc}"))
        self.stdout.write(self.style.SUCCESS(f"Всего добавлено: {total}"))
