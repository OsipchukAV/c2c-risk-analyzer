from django.test import SimpleTestCase

from apps.scraper.services.av_by import AvByScraper
from apps.scraper.services.common import classify_external_id, ids_fingerprint
from apps.scraper.services.kufar import KufarScraper
from apps.scraper.services.onliner import OnlinerScraper
from selectolax.lexbor import LexborHTMLParser


class SharedScraperContractTests(SimpleTestCase):
    def test_kufar_uses_cat_for_verified_leaf_category(self):
        params = KufarScraper.build_search_params(16040)
        self.assertEqual(params["cat"], 16040)
        self.assertNotIn("prn", params)
        self.assertEqual(params["size"], 42)

    def test_kufar_zero_means_unfiltered_search(self):
        params = KufarScraper.build_search_params(0)
        self.assertNotIn("cat", params)
        self.assertNotIn("prn", params)

    def test_duplicate_accounting_separates_database_and_in_run(self):
        seen = set()
        database = {"old-1"}
        self.assertEqual(classify_external_id("new-1", seen, database), "new")
        self.assertEqual(classify_external_id("new-1", seen, database), "repeated_in_run")
        self.assertEqual(classify_external_id("old-1", seen, database), "database_duplicate")
        self.assertEqual(classify_external_id("old-1", seen, database), "repeated_in_run")

    def test_page_fingerprint_is_stable(self):
        self.assertEqual(ids_fingerprint(["1", "2", "3"]), ids_fingerprint(["1", "2", "3"]))
        self.assertNotEqual(ids_fingerprint(["1", "2"]), ids_fingerprint(["2", "1"]))


class AvByParserContractTests(SimpleTestCase):
    def test_original_filter_urls_are_preserved(self):
        self.assertEqual(AvByScraper.build_page_url("cars", 1), "https://cars.av.by/filter")
        self.assertEqual(AvByScraper.build_page_url("cars", 2), "https://cars.av.by/filter?page=2")
        self.assertEqual(AvByScraper.build_page_url("moto", 1), "https://moto.av.by/filter")
        self.assertEqual(AvByScraper.build_page_url("truck", 1), "https://truck.av.by/filter")

    def test_unknown_avby_section_is_rejected(self):
        with self.assertRaises(ValueError):
            AvByScraper.build_page_url("boats", 1)

    def test_listing_id_extraction_matches_baseline_url_shape(self):
        self.assertEqual(AvByScraper.parse_listing_id("/volkswagen/passat/132360516"), "132360516")
        self.assertIsNone(AvByScraper.parse_listing_id("/leasing/132360516"))
        self.assertIsNone(AvByScraper.parse_listing_id("/finance/132360516"))
        self.assertIsNone(AvByScraper.parse_listing_id("/filter?page=2"))


class OnlinerV4ContractTests(SimpleTestCase):
    def test_topic_id_extraction(self):
        self.assertEqual(OnlinerScraper._topic_id("viewtopic.php?t=26240125"), "26240125")

    def test_real_pagination_offsets_are_read_from_links(self):
        tree = LexborHTMLParser(
            '<a href="viewforum.php?f=286&amp;start=0">1</a>'
            '<a href="viewforum.php?f=286&amp;start=50">2</a>'
            '<a href="viewforum.php?f=286&amp;start=100">3</a>'
        )
        self.assertEqual(OnlinerScraper._pagination_offsets(tree, 286), [0, 50, 100])
        self.assertEqual(OnlinerScraper._next_page_offset(tree, 286, 50)[0], 100)
