from django.test import SimpleTestCase

from apps.scraper.services.kufar import KufarScraper


class KufarScraperV3Tests(SimpleTestCase):
    def test_category_uses_cat_query_parameter(self):
        params = KufarScraper.build_search_params(5000)
        self.assertEqual(params["cat"], 5000)
        self.assertNotIn("prn", params)

    def test_zero_category_means_all_categories(self):
        params = KufarScraper.build_search_params(0)
        self.assertNotIn("cat", params)
        self.assertNotIn("prn", params)

    def test_next_cursor_is_extracted_from_next_page(self):
        data = {"pagination": {"pages": [
            {"label": "first", "token": "a"},
            {"label": "next", "token": "cursor-2"},
        ]}}
        self.assertEqual(KufarScraper.next_page_cursor(data), "cursor-2")

    def test_missing_next_cursor_is_reported_as_none(self):
        self.assertIsNone(KufarScraper.next_page_cursor({"pagination": {"pages": []}}))

    def test_repeated_id_is_counted_inside_the_current_run(self):
        seen = set()
        database = {"old-1"}
        self.assertEqual(KufarScraper.classify_seen_id("old-1", seen, database), "database_duplicate")
        self.assertEqual(KufarScraper.classify_seen_id("old-1", seen, database), "repeated_in_run")
        self.assertEqual(KufarScraper.classify_seen_id("new-1", seen, database), "new")

    def test_duplicate_only_page_does_not_change_pagination_cursor_logic(self):
        data = {"ads": [{"ad_id": "old-1"}], "pagination": {"pages": [{"label": "next", "token": "cursor-2"}]}}
        self.assertEqual(KufarScraper.next_page_cursor(data), "cursor-2")
