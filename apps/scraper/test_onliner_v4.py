from django.test import SimpleTestCase

from apps.scraper.services.onliner import OnlinerScraper


class FakeLink:
    def __init__(self, href):
        self.attributes = {"href": href}


class FakeTree:
    def __init__(self, hrefs):
        self.links = [FakeLink(href) for href in hrefs]

    def css(self, selector):
        if selector == "a[href]":
            return self.links
        return []


class OnlinerPaginationTests(SimpleTestCase):
    def test_detail_uses_the_first_post_and_its_photos(self):
        text, photos = OnlinerScraper.parse_topic_details("""
            <p class="ba-description">Краткое описание</p>
            <li class="msgpost"><div class="content" id="message_2">Ответ</div></li>
            <li class="msgpost msgfirst"><div class="msgpost-txt-i">
              <div class="content" id="message_1">
                <p>Продам видеокарту</p><p>Самовывоз</p>
                <img class="msgpost-img" src="https://content.onliner.by/fleamarket/a.jpg">
                <img class="msgpost-img" src="https://content.onliner.by/fleamarket/b.jpg">
              </div>
            </div></li>
        """)
        self.assertEqual(text, "Продам видеокарту\nСамовывоз")
        self.assertEqual(photos, [
            "https://content.onliner.by/fleamarket/a.jpg",
            "https://content.onliner.by/fleamarket/b.jpg",
        ])

    def test_reads_only_offsets_for_requested_forum(self):
        tree = FakeTree([
            "/viewforum.php?f=1178&start=0",
            "/viewforum.php?f=1178&start=50",
            "/viewforum.php?f=1178&start=100",
            "/viewforum.php?f=1179&start=150",
            "https://example.com/viewforum.php?f=1178&start=200",
        ])
        self.assertEqual(OnlinerScraper._pagination_offsets(tree, 1178), [0, 50, 100])

    def test_returns_next_real_offset(self):
        tree = FakeTree([
            "/viewforum.php?f=1178&start=0",
            "/viewforum.php?f=1178&start=50",
            "/viewforum.php?f=1178&start=100",
        ])
        self.assertEqual(OnlinerScraper._next_page_offset(tree, 1178, 50), (100, True, [0, 50, 100]))

    def test_detects_last_page_when_no_greater_offset_exists(self):
        tree = FakeTree([
            "/viewforum.php?f=1178&start=0",
            "/viewforum.php?f=1178&start=50",
        ])
        self.assertEqual(OnlinerScraper._next_page_offset(tree, 1178, 100), (None, True, [0, 50]))

    def test_falls_back_to_page_size_when_pagination_markup_is_missing(self):
        tree = FakeTree(["/viewtopic.php?t=123"])
        self.assertEqual(OnlinerScraper._next_page_offset(tree, 1178, 100), (150, False, []))

    def test_page_fingerprint_is_order_sensitive_and_stable(self):
        first = OnlinerScraper._page_fingerprint(["1", "2", "3"])
        self.assertEqual(first, OnlinerScraper._page_fingerprint(["1", "2", "3"]))
        self.assertNotEqual(first, OnlinerScraper._page_fingerprint(["3", "2", "1"]))
