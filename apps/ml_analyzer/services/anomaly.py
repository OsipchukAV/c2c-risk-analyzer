from collections import defaultdict

import numpy as np
from django.conf import settings
from sklearn.ensemble import IsolationForest

from apps.listings.models import Listing
from apps.listings.category_classifier import CATEGORY_GROUPS
from .features import numeric_features


class AnomalyDetector:
    """Group-aware Isolation Forest with a global fallback for small groups.

    The current broad groups (vehicles, physical_goods, services_and_digital)
    reduce obvious cross-domain comparisons. A group receives its own model
    only when it has at least ANOMALY_MIN_SAMPLES rows. Smaller groups use a
    model fitted on the complete dataset if the complete dataset is large
    enough. These scores indicate statistical unusualness, not fraud probability.
    """

    def __init__(self):
        self.min_samples = settings.ANOMALY_MIN_SAMPLES
        self.contamination = settings.ANOMALY_CONTAMINATION

    @staticmethod
    def _group_for(listing):
        metadata = getattr(listing, "raw_metadata", None)
        metadata = metadata if isinstance(metadata, dict) else {}
        group = metadata.get("anomaly_group")
        if group in {"vehicles", "physical_goods", "services_and_digital", "other"}:
            return group

        category = metadata.get("normalized_category", "other")
        return CATEGORY_GROUPS.get(category, "other")

    def _fit_score(self, listings):
        matrix = np.asarray([numeric_features(item) for item in listings], dtype=float)
        model = IsolationForest(
            n_estimators=200,
            contamination=min(max(self.contamination, 0.001), 0.25),
            random_state=42,
            n_jobs=-1,
        )
        model.fit(matrix)
        raw = model.score_samples(matrix)  # lower = more anomalous
        lower_tail = np.asarray([np.mean(raw <= value) for value in raw], dtype=float)
        scores_array = np.clip((self.contamination - lower_tail) / self.contamination, 0.0, 1.0)
        return {item.pk: float(score) for item, score in zip(listings, scores_array)}

    def score_queryset(self, queryset=None):
        listings = list((queryset if queryset is not None else Listing.objects.all()).only(
            "id", "title", "description", "price", "seller_id", "seller_name", "url", "raw_metadata"
        ))
        if len(listings) < self.min_samples:
            return {}, {
                "available": False,
                "reason": "not_enough_data",
                "sample_count": len(listings),
                "minimum": self.min_samples,
                "training_mode": "unavailable",
            }

        grouped = defaultdict(list)
        for listing in listings:
            grouped[self._group_for(listing)].append(listing)

        small_groups = {name: rows for name, rows in grouped.items() if len(rows) < self.min_samples}
        global_scores = self._fit_score(listings) if small_groups else None
        scores = {}
        groups_meta = {}

        for name, rows in sorted(grouped.items()):
            if len(rows) >= self.min_samples:
                group_scores = self._fit_score(rows)
                scores.update(group_scores)
                groups_meta[name] = {
                    "available": True,
                    "sample_count": len(rows),
                    "model": "group_specific",
                }
            else:
                # Small categories are not independently trainable; use a
                # dataset-level model rather than fitting an unstable model.
                scores.update({row.pk: global_scores[row.pk] for row in rows})
                groups_meta[name] = {
                    "available": True,
                    "sample_count": len(rows),
                    "model": "global_fallback",
                    "minimum": self.min_samples,
                }

        group_specific_count = sum(1 for item in groups_meta.values() if item["model"] == "group_specific")
        return scores, {
            "available": True,
            "sample_count": len(listings),
            "algorithm": "IsolationForest",
            "contamination": self.contamination,
            "minimum_group_samples": self.min_samples,
            "training_mode": "category_grouped" if group_specific_count else "global_fallback",
            "fallback_used": bool(small_groups),
            "groups": groups_meta,
        }
