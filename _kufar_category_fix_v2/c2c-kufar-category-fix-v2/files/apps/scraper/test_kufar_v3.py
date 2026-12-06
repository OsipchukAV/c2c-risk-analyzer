from django.test import SimpleTestCase
from apps.scraper.services.kufar import KufarScraper


class KufarCategorySelectionTests(SimpleTestCase):
    def test_all_categories_does_not_send_category_filter(self):
        params = KufarScraper.build_search_params(0)
        self.assertNotIn("cat", params)
        self.assertNotIn("prn", params)

    def test_leaf_category_uses_cat_query_parameter(self):
        params = KufarScraper.build_search_params(5030)
        self.assertEqual(params["cat"], 5030)
        self.assertNotIn("prn", params)

    def test_parent_category_is_rejected(self):
        for category_id in (1000, 2000, 3000, 4000, 5000, 6000, 7000,
                            8000, 9000, 10000, 11000, 12000, 13000, 14000):
            with self.subTest(category_id=category_id):
                with self.assertRaises(ValueError):
                    KufarScraper.build_search_params(category_id)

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
