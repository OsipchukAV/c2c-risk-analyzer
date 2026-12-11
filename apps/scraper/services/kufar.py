from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime
from time import monotonic, sleep
from urllib.parse import urljoin

import httpx
from django.db import IntegrityError
from django.utils.dateparse import parse_datetime
from selectolax.lexbor import LexborHTMLParser

from apps.listings.models import Listing, Platform
from apps.scraper.services.common import classify_external_id, ids_fingerprint
from apps.scraper.utils import emit_scraper_progress, scraper_stop_requested


class KufarCardRateLimited(Exception):
    def __init__(self, retry_after):
        self.retry_after = retry_after


class KufarDescriptionLoader:
    REQUEST_INTERVAL = 1.5
    RETRY_DELAY = 45
    MAX_RETRY_WAIT = 60

    def __init__(self, scraper, client, should_stop=None):
        self.scraper = scraper
        self.client = client
        self.should_stop = should_stop
        self.next_request_at = 0.0
        self.attempts = 0
        self.first_rate_limit_at = None
        self.rate_limited = 0
        self.retries = 0
        self.blocked = False

    @classmethod
    def retry_delay(cls, value):
        if value:
            try:
                delay = int(value)
            except ValueError:
                try:
                    date = parsedate_to_datetime(value)
                    if date.tzinfo is None:
                        date = date.replace(tzinfo=timezone.utc)
                    delay = (date - datetime.now(timezone.utc)).total_seconds()
                except (ValueError, TypeError, OverflowError):
                    delay = cls.RETRY_DELAY
            return max(cls.RETRY_DELAY, delay)
        return cls.RETRY_DELAY

    def wait(self):
        while not scraper_stop_requested(self.should_stop):
            delay = self.next_request_at - monotonic()
            if delay <= 0:
                return True
            sleep(min(delay, 1))
        return False

    def fetch(self, url):
        if self.blocked or not url:
            return ""
        for retry in (False, True):
            if not self.wait():
                return ""
            self.attempts += 1
            self.retries += int(retry)
            self.next_request_at = monotonic() + self.REQUEST_INTERVAL
            try:
                return self.scraper.fetch_full_description(self.client, url)
            except KufarCardRateLimited as exc:
                self.rate_limited += 1
                if self.first_rate_limit_at is None:
                    self.first_rate_limit_at = self.attempts
                delay = self.retry_delay(exc.retry_after)
                if retry or delay > self.MAX_RETRY_WAIT:
                    self.blocked = True
                    return ""
                self.next_request_at = max(self.next_request_at, monotonic() + delay)
        return ""


class KufarScraper:
    """Kufar API scraper based on the project's original working request format.

    Kufar's search API expects category filters in the `cat` parameter.
    Category IDs must be leaf categories; parent/group IDs can return an
    empty result set. Category 0 means an unfiltered search.
    """

    BASE_URL = "https://api.kufar.by/search-api/v2/search/rendered-paginated"
    ORIGIN = "https://www.kufar.by/"
    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/html, */*",
        "Accept-Language": "ru-RU,ru;q=0.9",
        "Referer": ORIGIN,
        "Origin": "https://www.kufar.by",
    }

    @staticmethod
    def build_search_params(category_id: int | str | None = 0) -> dict:
        """Build Kufar search params. Use cat only for a verified leaf ID."""
        params = {"lang": "ru", "size": 42, "sort": "lst.d"}
        try:
            normalized = int(category_id) if category_id not in (None, "") else 0
        except (TypeError, ValueError):
            normalized = 0
        if normalized > 0:
            params["cat"] = normalized
        return params

    @staticmethod
    def next_page_cursor(data: dict) -> str | None:
        pagination = data.get("pagination") or {}
        pages = pagination.get("pages") or []
        if isinstance(pages, list):
            for item in pages:
                if not isinstance(item, dict):
                    continue
                label = str(item.get("label", "")).strip().lower()
                if label in {"next", "следующая", "далее"}:
                    token = item.get("token") or item.get("cursor")
                    if token is not None and str(token).strip():
                        return str(token).strip()
        for key in ("next_cursor", "nextCursor", "next_token", "nextToken"):
            token = pagination.get(key) or data.get(key)
            if token is not None and str(token).strip():
                return str(token).strip()
        return None

    @staticmethod
    def classify_seen_id(external_id: str, seen_in_run: set[str], database_ids: set[str]) -> str:
        return classify_external_id(external_id, seen_in_run, database_ids)

    def fetch_full_description(self, client: httpx.Client, url: str) -> str:
        if not url:
            return ""
        try:
            response = client.get(url, timeout=10.0)
        except httpx.RequestError:
            return ""
        if response.status_code == 429:
            raise KufarCardRateLimited(response.headers.get("Retry-After"))
        if response.status_code != 200:
            return ""
        try:
            tree = LexborHTMLParser(response.text)
            script = tree.css_first("script#__NEXT_DATA__")
            if script:
                try:
                    payload = json.loads(script.text() or "{}")
                    props = payload["props"]
                    candidates = (
                        props.get("initialState", {}).get("adView", {}).get("data", {}),
                        props.get("pageProps", {}).get("ad", {}),
                    )
                    for ad in candidates:
                        if not isinstance(ad, dict):
                            continue
                        body = ad.get("body") or ad.get("description")
                        if isinstance(body, str) and body.strip():
                            return body.strip()
                except (ValueError, KeyError, TypeError, AttributeError):
                    pass
            desc_node = (
                tree.css_first('#adview-description-block [itemprop="description"]')
                or tree.css_first('[itemprop="description"]')
                or tree.css_first('[class*="description__content"]')
            )
            return "\n".join(filter(None, desc_node.text(separator="\n", strip=True).splitlines())) if desc_node else ""
        except Exception:
            return ""

    @staticmethod
    def _price(price_raw) -> Decimal | None:
        try:
            minor = int(str(price_raw))
            return Decimal(minor) / Decimal(100) if minor >= 0 else None
        except (TypeError, ValueError, ArithmeticError):
            return None

    @staticmethod
    def _next_cursor(data: dict) -> str | None:
        return KufarScraper.next_page_cursor(data)

    def scrape_new(
        self,
        target_count: int = 50,
        cat: int | str | None = 0,
        max_pages: int = 30,
        progress_callback=None,
        should_stop=None,
    ) -> int:
        target_count = min(max(1, int(target_count)), 200)
        max_pages = min(max(1, int(max_pages)), 60)
        category_id = int(cat if cat not in (None, "") else 0)
        base_params = self.build_search_params(category_id)

        saved_count = 0
        pages_scanned = 0
        rows_seen = 0
        valid_ids = 0
        database_duplicates = 0
        repeated_in_run = 0
        invalid_rows = 0
        company_ads_skipped = 0
        saved_without_price = 0
        description_stats = dict(full=0, short=0, missing=0, skipped_after_rate_limit=0)
        consecutive_no_new_pages = 0
        seen_in_run: set[str] = set()
        seen_cursors: set[str] = set()
        page_diagnostics: list[dict] = []
        cursor = None
        end_reason = "max_pages_reached"

        def payload(**extra):
            return {
                "platform": "kufar",
                "category_id": category_id,
                "pages_scanned": pages_scanned,
                "rows_seen": rows_seen,
                "valid_ids": valid_ids,
                "unique_ids_seen": len(seen_in_run),
                "database_duplicates": database_duplicates,
                "repeated_in_run": repeated_in_run,
                "duplicates_skipped": database_duplicates + repeated_in_run,
                "invalid_rows": invalid_rows,
                "company_ads_skipped": company_ads_skipped,
                "saved_without_price": saved_without_price,
                "description_stats": {
                    **description_stats,
                    "requests": descriptions.attempts,
                    "first_rate_limit_at": descriptions.first_rate_limit_at,
                    "rate_limited": descriptions.rate_limited,
                    "retries": descriptions.retries,
                },
                "consecutive_no_new_pages": consecutive_no_new_pages,
                "saved_count": saved_count,
                "target_count": target_count,
                "page_diagnostics": list(page_diagnostics),
                "end_reason": end_reason,
                **extra,
            }

        with httpx.Client(headers=self.HEADERS, timeout=20.0, follow_redirects=True) as client:
            descriptions = KufarDescriptionLoader(self, client, should_stop)
            emit_scraper_progress(
                progress_callback,
                phase="starting",
                message=f"Kufar: старт · категория ID {category_id or 'все'} · цель {target_count}",
                **payload(),
            )
            for page_number in range(1, max_pages + 1):
                if scraper_stop_requested(should_stop):
                    end_reason = "stop_requested"
                    break
                if saved_count >= target_count:
                    end_reason = "target_reached"
                    break

                params = dict(base_params)
                if cursor:
                    params["cursor"] = cursor
                emit_scraper_progress(
                    progress_callback,
                    phase="page_started",
                    page=page_number,
                    current_url=self.BASE_URL,
                    message=f"Kufar: запрос страницы {page_number}",
                    **payload(),
                )

                response = client.get(self.BASE_URL, params=params)
                response.raise_for_status()
                try:
                    data = response.json()
                except ValueError as exc:
                    raise RuntimeError(
                        f"Kufar вернул не JSON (HTTP {response.status_code}); "
                        f"URL: {response.url}; размер ответа: {len(response.text)} символов"
                    ) from exc
                if not isinstance(data, dict):
                    raise RuntimeError(f"Kufar вернул неожиданный тип ответа: {type(data).__name__}")
                if "ads" not in data:
                    raise RuntimeError(
                        "Kufar вернул JSON без поля 'ads'; "
                        f"доступные поля: {', '.join(sorted(map(str, data.keys()))[:20])}"
                    )
                ads = data.get("ads")
                if not isinstance(ads, list):
                    raise RuntimeError("Kufar: поле 'ads' не является списком")

                pages_scanned += 1
                rows_seen += len(ads)
                batch_ids = [
                    str(ad.get("ad_id")) for ad in ads
                    if isinstance(ad, dict) and ad.get("ad_id") not in (None, "")
                ]
                database_ids = set(
                    str(value) for value in Listing.objects.filter(
                        platform=Platform.KUFAR,
                        external_id__in=batch_ids,
                    ).values_list("external_id", flat=True)
                ) if batch_ids else set()

                page_ids: list[str] = []
                page_saved = page_db_duplicates = page_repeats = 0
                page_invalid = page_company = page_without_price = 0

                for ad in ads:
                    if scraper_stop_requested(should_stop):
                        end_reason = "stop_requested"
                        break
                    if saved_count >= target_count:
                        end_reason = "target_reached"
                        break
                    if not isinstance(ad, dict):
                        invalid_rows += 1
                        page_invalid += 1
                        continue
                    raw_id = ad.get("ad_id")
                    if raw_id in (None, ""):
                        invalid_rows += 1
                        page_invalid += 1
                        continue
                    external_id = str(raw_id)
                    valid_ids += 1
                    page_ids.append(external_id)

                    if ad.get("company_ad", False):
                        company_ads_skipped += 1
                        page_company += 1
                        continue

                    title = str(ad.get("subject") or "").strip()
                    if not title:
                        invalid_rows += 1
                        page_invalid += 1
                        continue

                    classification = self.classify_seen_id(external_id, seen_in_run, database_ids)
                    if classification == "repeated_in_run":
                        repeated_in_run += 1
                        page_repeats += 1
                        continue
                    if classification == "database_duplicate":
                        database_duplicates += 1
                        page_db_duplicates += 1
                        continue

                    raw_url = str(ad.get("ad_link") or f"/item/{external_id}")
                    ad_url = urljoin(self.ORIGIN, raw_url)
                    seller_name = "Частное лицо"
                    for item in ad.get("account_parameters", []) or []:
                        if isinstance(item, dict) and item.get("p") == "name" and item.get("v"):
                            seller_name = str(item["v"]).strip()
                            break

                    price = self._price(ad.get("price_byn"))
                    pub_date = parse_datetime(ad.get("list_time")) if ad.get("list_time") else None
                    images = ad.get("images") or []
                    image_url = None
                    if isinstance(images, list) and images and isinstance(images[0], dict) and images[0].get("path"):
                        image_url = f"https://rms.kufar.by/v1/gallery/{images[0]['path']}"

                    city = ""
                    for item in ad.get("ad_parameters", []) or []:
                        if not isinstance(item, dict):
                            continue
                        label = item.get("pl", "")
                        if label in {"Город / Район", "Город", "Населенный пункт"}:
                            city = str(item.get("vl") or "")
                            break
                        if label in {"Район", "Область", "Регион"} and not city:
                            city = str(item.get("vl") or "")

                    short_description = str(ad.get("body_short") or "").strip()
                    if descriptions.blocked:
                        description_stats["skipped_after_rate_limit"] += 1
                    full_description = descriptions.fetch(ad_url)
                    if scraper_stop_requested(should_stop):
                        end_reason = "stop_requested"
                        break
                    description = full_description or short_description
                    defaults = {
                        "url": ad_url,
                        "title": title,
                        "description": description,
                        "price": price,
                        "currency": "BYN",
                        "city": city or None,
                        "seller_id": str(ad.get("account_id")) if ad.get("account_id") is not None else None,
                        "seller_name": seller_name,
                        "published_at": pub_date,
                        "image_url": image_url,
                        "raw_metadata": {
                            "category_id": ad.get("category"),
                            "requested_category_id": category_id,
                            "scraper_page": page_number,
                        },
                    }
                    try:
                        _, created = Listing.objects.get_or_create(
                            platform=Platform.KUFAR,
                            external_id=external_id,
                            defaults=defaults,
                        )
                    except IntegrityError:
                        created = False
                    if created:
                        saved_count += 1
                        page_saved += 1
                        if full_description:
                            description_stats["full"] += 1
                        elif short_description:
                            description_stats["short"] += 1
                        else:
                            description_stats["missing"] += 1
                        if price is None:
                            saved_without_price += 1
                            page_without_price += 1
                    else:
                        database_duplicates += 1
                        page_db_duplicates += 1

                next_cursor = self._next_cursor(data)
                if next_cursor and next_cursor in seen_cursors:
                    next_cursor = None
                    end_reason = "pagination_loop"
                elif next_cursor:
                    seen_cursors.add(next_cursor)

                if page_saved == 0:
                    consecutive_no_new_pages += 1
                else:
                    consecutive_no_new_pages = 0

                page_diagnostics.append({
                    "page": page_number,
                    "status_code": response.status_code,
                    "requested_url": str(response.request.url),
                    "final_url": str(response.url),
                    "rows_found": len(ads),
                    "valid_ids": len(page_ids),
                    "unique_ids_in_page": len(set(page_ids)),
                    "saved_new": page_saved,
                    "database_duplicates": page_db_duplicates,
                    "repeated_in_run": page_repeats,
                    "invalid_rows": page_invalid,
                    "company_ads_skipped": page_company,
                    "saved_without_price": page_without_price,
                    "first_ids": page_ids[:5],
                    "last_ids": page_ids[-5:],
                    "fingerprint": ids_fingerprint(page_ids),
                    "next_cursor_available": bool(next_cursor),
                    "next_cursor_preview": (next_cursor[:20] + "…") if next_cursor and len(next_cursor) > 20 else (next_cursor or ""),
                })

                emit_scraper_progress(
                    progress_callback,
                    phase="page_completed",
                    page=page_number,
                    message=(
                        f"Kufar: страница {page_number} · новых {page_saved} · "
                        f"уже в БД {page_db_duplicates} · повторов в запуске {page_repeats}"
                    ),
                    **payload(),
                    last_page_diagnostics=page_diagnostics[-1],
                )

                if end_reason in {"stop_requested", "pagination_loop"}:
                    break
                if saved_count >= target_count:
                    end_reason = "target_reached"
                    break
                if not ads:
                    end_reason = "no_ads_for_selected_category" if category_id else "feed_end"
                    break
                if not next_cursor:
                    if end_reason != "pagination_loop":
                        end_reason = "feed_end"
                    break
                cursor = next_cursor
            else:
                end_reason = "max_pages_reached"

        if saved_count >= target_count:
            end_reason = "target_reached"
        elif scraper_stop_requested(should_stop):
            end_reason = "stop_requested"

        emit_scraper_progress(
            progress_callback,
            phase="finished",
            message=f"Kufar: сохранено {saved_count} из {target_count}",
            **payload(),
        )
        return saved_count
