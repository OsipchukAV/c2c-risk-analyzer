from django.db import transaction

from apps.listings.models import Listing, RiskAssessment
from .anomaly import AnomalyDetector
from .features import extract_markers
from .ollama import OllamaClient


def combine_risk_scores(llm_score, anomaly_score):
    """Combine scores; use the LLM score unchanged if anomaly detection is unavailable."""
    llm_value = min(1.0, max(0.0, float(llm_score)))
    if anomaly_score is None:
        return llm_value
    anomaly_value = min(1.0, max(0.0, float(anomaly_score)))
    return min(1.0, max(0.0, 0.8 * llm_value + 0.2 * anomaly_value))


class ListingAnalyzer:
    """Combines rule-based markers, grouped Isolation Forest and local Ollama."""

    def __init__(self):
        self.llm = OllamaClient()

    def analyze(self, listing: Listing, anomaly_score=None, anomaly_meta=None):
        with transaction.atomic():
            assessment, _ = RiskAssessment.objects.select_for_update().get_or_create(listing=listing)
            assessment.status = RiskAssessment.Status.PROCESSING
            assessment.save(update_fields=["status"])

        try:
            technical_markers = extract_markers(listing)
            if anomaly_score is None and anomaly_meta is None:
                scores, detected_meta = AnomalyDetector().score_queryset(Listing.objects.all())
                anomaly_score = scores.get(listing.pk)
                anomaly_meta = detected_meta

            llm = self.llm.analyze(listing, technical_markers)
            anomaly_component = float(anomaly_score) if anomaly_score is not None else None
            combined = combine_risk_scores(llm["risk_score"], anomaly_component)
            label = "high" if combined >= 0.7 else "medium" if combined >= 0.4 else "low"

            listing_metadata = listing.raw_metadata if isinstance(listing.raw_metadata, dict) else {}
            detector_metadata = dict(anomaly_meta or {"available": False})
            detector_metadata["listing_group"] = listing_metadata.get("anomaly_group", "other")
            merged_markers = {
                **technical_markers,
                "normalized_category": listing_metadata.get("normalized_category", "other"),
                "listing_intent": listing_metadata.get("listing_intent", "unknown"),
                "anomaly_group": listing_metadata.get("anomaly_group", "other"),
                "llm_markers": llm["markers"],
                "anomaly_score": round(anomaly_component, 4) if anomaly_component is not None else None,
                "anomaly_detector": detector_metadata,
            }

            assessment.status = RiskAssessment.Status.COMPLETED
            assessment.model_name = llm["model_name"]
            assessment.risk_score = combined
            assessment.label = label
            assessment.explanation = llm["explanation"]
            assessment.markers = merged_markers
            assessment.inference_time_ms = llm["inference_time_ms"]
            assessment.raw_response = llm["raw_response"]
            assessment.save()
            return assessment
        except Exception as exc:
            assessment.status = RiskAssessment.Status.FAILED
            assessment.explanation = str(exc)[:4000]
            assessment.save(update_fields=["status", "explanation"])
            raise


def analyze_listing_batch(queryset=None, limit=None, progress_callback=None):
    queryset = queryset if queryset is not None else Listing.objects.all()
    if limit is not None:
        queryset = queryset.order_by("-scraped_at")[:limit]
    listings = list(queryset)
    anomaly_scores, anomaly_meta = AnomalyDetector().score_queryset(Listing.objects.all())
    results = {"processed": 0, "failed": 0, "errors": []}
    analyzer = ListingAnalyzer()

    def emit_progress(payload):
        if progress_callback is None:
            return
        try:
            progress_callback(payload)
        except Exception:
            # Progress reporting must never interrupt the actual analysis.
            pass

    total = len(listings)
    emit_progress({
        "current": 0,
        "total": total,
        "processed": 0,
        "failed": 0,
        "current_listing_id": None,
        "current_title": "",
        "phase": "starting" if total else "finished",
    })

    for index, listing in enumerate(listings, start=1):
        try:
            analyzer.analyze(listing, anomaly_scores.get(listing.pk), anomaly_meta)
            results["processed"] += 1
        except Exception as exc:
            results["failed"] += 1
            results["errors"].append({"listing_id": listing.pk, "error": str(exc)[:1000]})

        emit_progress({
            "current": index,
            "total": total,
            "processed": results["processed"],
            "failed": results["failed"],
            "current_listing_id": listing.pk,
            "current_title": listing.title[:180],
            "phase": "finished" if index == total else "processing",
        })

    return results
