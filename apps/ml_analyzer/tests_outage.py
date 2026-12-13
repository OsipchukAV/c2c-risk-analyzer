from unittest.mock import patch

import httpx
from django.test import TestCase

from apps.listings.models import Listing, RiskAssessment
from apps.ml_analyzer.services.analyzer import analyze_listing_batch


class BatchOutageTests(TestCase):
    def setUp(self):
        self.items = [
            Listing.objects.create(platform="kufar", external_id=str(index),
                                   title="Ноутбук", url=f"https://example.org/{index}")
            for index in range(3)
        ]
        self.events = []
        self.reply = httpx.Response(
            200, request=httpx.Request("POST", "http://localhost/api/chat"),
            json={"message": {"content": '{"risk_score": 0.1}'}},
        )

    @patch("apps.ml_analyzer.services.analyzer.time.sleep")
    @patch("httpx.Client.post")
    def test_disconnect_retries_same_record(self, post, sleep):
        post.side_effect = [self.reply, httpx.RemoteProtocolError("disconnect"),
                            self.reply, self.reply]
        result = analyze_listing_batch(self.items, progress_callback=self.events.append)
        sleep.assert_called_once()
        self.assertEqual(self.events[2]["phase"], "waiting_ollama")
        self.assertEqual(self.events[2]["current"], 1)
        self.assertEqual(self.events[2]["current_listing_id"], self.items[1].pk)
        self.assertEqual(result, {"processed": 3, "failed": 0, "errors": []})
        self.assertEqual(RiskAssessment.objects.filter(status="completed").count(), 3)

    @patch("apps.ml_analyzer.services.analyzer.MAX_OUTAGE_SECONDS", 0)
    @patch("httpx.Client.post", side_effect=httpx.ConnectError("refused"))
    def test_outage_stops_before_next_item_and_preserves_score(self, post):
        old = RiskAssessment.objects.create(
            listing=self.items[0], status="completed", risk_score=0.6, explanation="Сохранено"
        )
        result = analyze_listing_batch(self.items, progress_callback=self.events.append)
        old.refresh_from_db()
        self.assertEqual((old.status, old.risk_score, old.explanation), ("completed", 0.6, "Сохранено"))
        self.assertEqual(RiskAssessment.objects.count(), 1)
        self.assertTrue(result["stopped"])
        self.assertEqual((result["remaining"], result["failed"]), (3, 0))
        post.assert_called_once()

    @patch("httpx.Client.post")
    def test_invalid_response_is_a_single_item_failure(self, post):
        post.side_effect = [
            httpx.Response(200, request=self.reply.request, json={"message": {"content": "{}"}}),
            self.reply, self.reply,
        ]
        result = analyze_listing_batch(self.items, progress_callback=self.events.append)
        self.assertEqual((result["processed"], result["failed"]), (2, 1))
        self.assertEqual(self.events[-1]["phase"], "finished")
