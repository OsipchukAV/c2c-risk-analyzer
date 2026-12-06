from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
from django.test import SimpleTestCase, override_settings

from apps.ml_analyzer.services.anomaly import AnomalyDetector


class GroupedAnomalyDetectorTests(SimpleTestCase):
    def _items(self, groups):
        items = []
        pk = 1
        for group, count in groups.items():
            for _ in range(count):
                items.append(SimpleNamespace(
                    pk=pk,
                    title=f"listing {pk}",
                    description="description",
                    price=100,
                    seller_id="seller",
                    seller_name="seller",
                    url="https://example.test/item",
                    raw_metadata={"anomaly_group": group},
                ))
                pk += 1
        return items

    def _manager_for(self, items):
        result = MagicMock()
        result.only.return_value = items
        return result

    @override_settings(ANOMALY_MIN_SAMPLES=25, ANOMALY_CONTAMINATION=0.05)
    @patch("apps.ml_analyzer.services.anomaly.numeric_features", return_value=[1.0] * 10)
    @patch("apps.ml_analyzer.services.anomaly.IsolationForest")
    def test_trains_separate_models_for_large_groups(self, model_cls, _features):
        items = self._items({"vehicles": 50, "physical_goods": 66, "services_and_digital": 34})
        model = MagicMock()
        model.fit.return_value = None
        model.score_samples.side_effect = lambda matrix: np.linspace(-0.8, -0.1, len(matrix))
        model_cls.return_value = model
        manager = self._manager_for(items)

        with patch("apps.ml_analyzer.services.anomaly.Listing.objects.all", return_value=manager):
            scores, meta = AnomalyDetector().score_queryset()

        self.assertEqual(len(scores), 150)
        self.assertEqual(model.fit.call_count, 3)
        self.assertEqual(meta["training_mode"], "category_grouped")
        self.assertEqual(meta["groups"]["vehicles"]["sample_count"], 50)
        self.assertEqual(meta["groups"]["physical_goods"]["sample_count"], 66)
        self.assertEqual(meta["groups"]["services_and_digital"]["sample_count"], 34)

    @override_settings(ANOMALY_MIN_SAMPLES=25, ANOMALY_CONTAMINATION=0.05)
    @patch("apps.ml_analyzer.services.anomaly.numeric_features", return_value=[1.0] * 10)
    @patch("apps.ml_analyzer.services.anomaly.IsolationForest")
    def test_small_group_uses_global_fallback(self, model_cls, _features):
        items = self._items({"vehicles": 20, "physical_goods": 10})
        model = MagicMock()
        model.fit.return_value = None
        model.score_samples.side_effect = lambda matrix: np.linspace(-0.8, -0.1, len(matrix))
        model_cls.return_value = model
        manager = self._manager_for(items)

        with patch("apps.ml_analyzer.services.anomaly.Listing.objects.all", return_value=manager):
            scores, meta = AnomalyDetector().score_queryset()

        self.assertEqual(len(scores), 30)
        self.assertEqual(model.fit.call_count, 1)
        self.assertEqual(meta["training_mode"], "global_fallback")
        self.assertTrue(meta["fallback_used"])
        self.assertEqual(meta["groups"]["vehicles"]["model"], "global_fallback")

    @override_settings(ANOMALY_MIN_SAMPLES=25, ANOMALY_CONTAMINATION=0.05)
    @patch("apps.ml_analyzer.services.anomaly.numeric_features", return_value=[1.0] * 10)
    @patch("apps.ml_analyzer.services.anomaly.IsolationForest")
    def test_large_group_and_small_group_use_group_and_global_models(self, model_cls, _features):
        items = self._items({"vehicles": 25, "physical_goods": 10})
        models = []
        for _ in range(2):
            model = MagicMock()
            model.fit.return_value = None
            model.score_samples.side_effect = lambda matrix: np.linspace(-0.8, -0.1, len(matrix))
            models.append(model)
        model_cls.side_effect = models
        manager = self._manager_for(items)

        with patch("apps.ml_analyzer.services.anomaly.Listing.objects.all", return_value=manager):
            scores, meta = AnomalyDetector().score_queryset()

        self.assertEqual(len(scores), 35)
        self.assertEqual(model_cls.call_count, 2)
        self.assertEqual(meta["groups"]["vehicles"]["model"], "group_specific")
        self.assertEqual(meta["groups"]["physical_goods"]["model"], "global_fallback")
