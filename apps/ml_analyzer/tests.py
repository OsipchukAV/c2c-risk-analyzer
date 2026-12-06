import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, override_settings

from apps.ml_analyzer.services.features import extract_markers, numeric_features
from apps.ml_analyzer.services.analyzer import combine_risk_scores
from apps.ml_analyzer.services.ollama import OllamaClient, OllamaError


class FeatureExtractionTests(SimpleTestCase):
    def setUp(self):
        self.listing = SimpleNamespace(
            title="Срочно продам телефон, пишите в Telegram",
            description="Предоплата на карту, t.me/seller",
            seller_name="Не указан", seller_id=None,
            price=Decimal("100.00"), url="https://www.kufar.by/item/123",
            currency="BYN", city="Минск", get_platform_display=lambda: "Kufar.by",
        )

    def test_suspicious_markers_are_detected(self):
        markers = extract_markers(self.listing)
        self.assertTrue(markers["external_messenger_mentioned"])
        self.assertTrue(markers["urgency_or_advance_payment"])
        self.assertTrue(markers["seller_id_missing"])

    def test_phone_number_is_not_messenger_signal(self):
        listing = SimpleNamespace(
            title="Продам смартфон", description="Звоните +375 29 123-45-67",
            seller_name="Продавец", seller_id="42", price=Decimal("100"),
            url="https://www.kufar.by/item/124",
        )
        markers = extract_markers(listing)
        self.assertFalse(markers["external_messenger_mentioned"])
        self.assertTrue(markers["phone_number_present"])

    def test_numeric_features_are_finite(self):
        features = numeric_features(self.listing)
        self.assertEqual(len(features), 10)
        self.assertTrue(all(isinstance(value, (int, float)) for value in features))


class CombinedRiskScoreTests(SimpleTestCase):
    def test_uses_llm_score_when_anomaly_detector_is_unavailable(self):
        self.assertEqual(combine_risk_scores(0.85, None), 0.85)

    def test_blends_llm_and_anomaly_scores_when_available(self):
        self.assertAlmostEqual(combine_risk_scores(0.8, 0.5), 0.74)


@override_settings(
    OLLAMA_BASE_URL="http://localhost:11434",
    OLLAMA_MODEL="test-model",
    OLLAMA_TIMEOUT=5,
    OLLAMA_NUM_CTX=2048,
    OLLAMA_NUM_PREDICT=256,
)
class OllamaClientTests(SimpleTestCase):
    def setUp(self):
        self.listing = SimpleNamespace(
            get_platform_display=lambda: "Kufar.by", title="Продам телефон",
            description="Состояние хорошее", price=Decimal("100"), currency="BYN",
            city="Минск", seller_name="Продавец", seller_id="42",
            url="https://example.test/item/1",
        )

    @patch("apps.ml_analyzer.services.ollama.httpx.Client")
    def test_parses_valid_json_response(self, client_cls):
        response = MagicMock()
        response.json.return_value = {"message": {"content": json.dumps({
            "risk_score": 0.25, "label": "low", "explanation": "Недостаточно признаков риска",
            "markers": {"advance_payment": False},
        })}}
        client = MagicMock()
        client.post.return_value = response
        client_cls.return_value.__enter__.return_value = client

        result = OllamaClient().analyze(self.listing, {})

        self.assertEqual(result["risk_score"], 0.25)
        self.assertEqual(result["label"], "low")
        self.assertEqual(result["model_name"], "test-model")
        client.post.assert_called_once()

    @patch("apps.ml_analyzer.services.ollama.httpx.Client")
    def test_rejects_score_outside_range(self, client_cls):
        response = MagicMock()
        response.json.return_value = {"message": {"content": '{"risk_score": 1.5}'}}
        client = MagicMock()
        client.post.return_value = response
        client_cls.return_value.__enter__.return_value = client

        with self.assertRaises(OllamaError):
            OllamaClient().analyze(self.listing, {})


class AnomalyScoreDirectionTests(SimpleTestCase):
    def test_lower_isolation_forest_scores_mean_higher_anomaly_score(self):
        import numpy as np
        from unittest.mock import patch
        from apps.ml_analyzer.services.anomaly import AnomalyDetector

        items = [
            SimpleNamespace(pk=i, title="t", description="d", price=Decimal("10"), seller_id="1", seller_name="s", url="https://example.test")
            for i in range(1, 41)
        ]
        raw_scores = np.linspace(-0.8, -0.1, len(items))
        detector = AnomalyDetector()
        from unittest.mock import MagicMock
        manager_result = MagicMock()
        manager_result.only.return_value = items
        with patch.object(detector, "min_samples", 25), patch.object(detector, "contamination", 0.05), \
             patch("apps.ml_analyzer.services.anomaly.Listing.objects.all", return_value=manager_result), \
             patch("apps.ml_analyzer.services.anomaly.IsolationForest") as model_cls:
            model_cls.return_value.fit.return_value = None
            model_cls.return_value.score_samples.return_value = raw_scores
            with patch("apps.ml_analyzer.services.anomaly.numeric_features", return_value=[0.0] * 10):
                scores, meta = detector.score_queryset()
        self.assertGreater(scores[1], scores[40])
        self.assertEqual(scores[40], 0.0)
        self.assertTrue(meta["available"])
