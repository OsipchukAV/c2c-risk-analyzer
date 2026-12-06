"""Shared, deterministic helpers used by all marketplace scrapers."""

from __future__ import annotations

import hashlib
from typing import Iterable


def classify_external_id(
    external_id: str,
    seen_in_run: set[str],
    database_ids: set[str],
) -> str:
    """Classify an ID as new, already in DB, or repeated in this same run.

    Order matters: once an ID has appeared in this run, later occurrences are
    counted as in-run repeats even if its first occurrence was a DB duplicate.
    """
    value = str(external_id)
    if value in seen_in_run:
        return "repeated_in_run"
    seen_in_run.add(value)
    if value in database_ids:
        return "database_duplicate"
    return "new"


def ids_fingerprint(values: Iterable[str]) -> str:
    payload = "|".join(str(value) for value in values)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


def compact_text(value: object, limit: int = 180) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]
