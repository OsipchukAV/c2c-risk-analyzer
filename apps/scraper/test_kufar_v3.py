from unittest.mock import Mock, patch

import httpx
from django.test import SimpleTestCase
from apps.scraper.services.kufar import KufarCardRateLimited, KufarDescriptionLoader, KufarScraper


class KufarCategorySelectionTests(SimpleTestCase):
    def test_description_keeps_line_breaks(self):
        url = "https://www.kufar.by/item/1"
        html = '<div id="adview-description-block"><div itemprop="description">Первая строка<br>Вторая строка</div></div>'
        with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, text=html))) as client:
            self.assertEqual(KufarScraper().fetch_full_description(client, url), "Первая строка\nВторая строка")

    def test_all_categories_does_not_send_category_filter(self):
        params = KufarScraper.build_search_params(0)
        self.assertNotIn("cat", params)
        self.assertNotIn("prn", params)

    def test_leaf_category_uses_cat_query_parameter(self):
        params = KufarScraper.build_search_params(5030)
        self.assertEqual(params["cat"], 5030)
        self.assertNotIn("prn", params)

    def test_explicit_category_id_is_forwarded_to_kufar(self):
        params = KufarScraper.build_search_params("5000")
        self.assertEqual(params["cat"], 5000)
        self.assertNotIn("prn", params)

    def test_next_cursor_is_extracted_from_next_page(self):
        data = {"pagination": {"pages": [
            {"label": "first", "token": "a"},
            {"label": "next", "token": "cursor-2"},
        ]}}
        self.assertEqual(KufarScraper.next_page_cursor(data), "cursor-2")

    def test_repeated_id_is_counted_inside_the_current_run(self):
        seen = set()
        database = {"old-1"}
        self.assertEqual(KufarScraper.classify_seen_id("old-1", seen, database), "database_duplicate")
        self.assertEqual(KufarScraper.classify_seen_id("old-1", seen, database), "repeated_in_run")
        self.assertEqual(KufarScraper.classify_seen_id("new-1", seen, database), "new")

    def test_rate_limit_stops_card_requests_but_not_collection(self):
        requests = []
        time = 0

        def wait(seconds):
            nonlocal time
            time += seconds

        def respond(request):
            requests.append(request.url.path)
            if request.url.path == "/item/1":
                return httpx.Response(200, text='<div itemprop="description">Полный текст</div>')
            if request.url.path.startswith("/item/"):
                return httpx.Response(429)
            if request.url.params.get("cursor"):
                return httpx.Response(200, json={"ads": [{"ad_id": 4, "subject": "Четвёртое"}]})
            return httpx.Response(200, json={
                "ads": [
                    {"ad_id": 1, "subject": "Первое"},
                    {"ad_id": 2, "subject": "Второе", "body_short": "Краткий текст"},
                    {"ad_id": 3, "subject": "Третье"},
                ],
                "pagination": {"next_cursor": "second"},
            })

        client = httpx.Client(transport=httpx.MockTransport(respond))
        progress = Mock()
        with patch("apps.scraper.services.kufar.httpx.Client", return_value=client), \
                patch("apps.scraper.services.kufar.monotonic", side_effect=lambda: time), \
                patch("apps.scraper.services.kufar.sleep", side_effect=wait), \
                patch("apps.scraper.services.kufar.Listing.objects") as listings:
            listings.filter.return_value.values_list.return_value = []
            listings.get_or_create.return_value = (None, True)
            saved = KufarScraper().scrape_new(target_count=4, max_pages=2, progress_callback=progress)
        self.assertEqual(saved, 4)
        self.assertEqual([path for path in requests if path.startswith("/item/")], ["/item/1", "/item/2", "/item/2"])
        self.assertEqual(time, 46.5)
        self.assertEqual(
            [call.kwargs["defaults"]["description"] for call in listings.get_or_create.call_args_list],
            ["Полный текст", "Краткий текст", "", ""],
        )
        final = progress.call_args.args[0]
        self.assertEqual(final["description_stats"], {
            "full": 1, "short": 1, "missing": 2, "rate_limited": 2, "skipped_after_rate_limit": 2,
            "requests": 3, "retries": 1, "first_rate_limit_at": 2,
        })

    def test_details_resume_after_retry_wait(self):
        time = 0
        requested_at = []

        def wait(seconds):
            nonlocal time
            time += seconds

        def fetch(client, url):
            requested_at.append(time)
            if len(requested_at) == 9:
                raise KufarCardRateLimited("55")
            return "Описание"

        loader = KufarDescriptionLoader(Mock(fetch_full_description=fetch), client=None)
        with patch("apps.scraper.services.kufar.monotonic", side_effect=lambda: time), \
                patch("apps.scraper.services.kufar.sleep", side_effect=wait):
            self.assertEqual([loader.fetch("https://www.kufar.by/item/1") for _ in range(10)], ["Описание"] * 10)
        self.assertEqual(requested_at[:9], [i * 1.5 for i in range(9)])
        self.assertEqual(requested_at[9] - requested_at[8], 55)
        self.assertEqual(loader.first_rate_limit_at, 9)

    def test_long_retry_after_defers_remaining_requests(self):
        scraper = Mock()
        scraper.fetch_full_description.side_effect = KufarCardRateLimited("120")
        loader = KufarDescriptionLoader(scraper, client=None)
        self.assertEqual(loader.fetch("https://www.kufar.by/item/1"), "")
        self.assertEqual(loader.fetch("https://www.kufar.by/item/2"), "")
        self.assertEqual(loader.attempts, 1)
