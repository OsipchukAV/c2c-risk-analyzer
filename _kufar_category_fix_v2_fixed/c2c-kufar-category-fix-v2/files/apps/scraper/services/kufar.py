from decimal import Decimal
from hashlib import sha1

import httpx
from selectolax.lexbor import LexborHTMLParser
from django.utils.dateparse import parse_datetime

from apps.listings.models import Listing, Platform
from apps.scraper.utils import emit_scraper_progress, scraper_stop_requested


class KufarScraper:
    # Parent groups return no results with the Kufar API `cat` filter.
    # Use a leaf category, or 0 for an unfiltered search.
    PARENT_CATEGORY_IDS = {
        1000, 2000, 3000, 4000, 5000, 6000, 7000,
        8000, 9000, 10000, 11000, 12000, 13000, 14000,
    }
    BASE_URL = "https://api.kufar.by/search-api/v2/search/rendered-paginated"
    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "ru-RU,ru;q=0.9",
        "Referer": "https://www.kufar.by/",
        "Origin": "https://www.kufar.by",
    }

    @staticmethod
    def build_search_params(category_id: int | str | None) -> dict:
        """Build the Kufar API query. Category filter is named `cat` by the API."""
        params = {"lang": "ru", "size": 42, "sort": "lst.d", "cur": "BYR"}
        try:
            normalized_category = int(category_id) if category_id not in (None, "") else 0
        except (TypeError, ValueError):
            normalized_category = 0
        if normalized_category in KufarScraper.PARENT_CATEGORY_IDS:
            raise ValueError(
                f"Kufar category ID {normalized_category} is a parent group, not a leaf category. "
                "Choose a subcategory or select 'All categories' (ID 0)."
            )
        if normalized_category > 0:
            params["cat"] = normalized_category
        return params

    @staticmethod
    def next_page_cursor(data: dict) -> str | None:
        pagination = data.get("pagination") or {}
        pages = pagination.get("pages") or []
        if isinstance(pages, list):
            for page in pages:
                if not isinstance(page, dict):
                    continue
                if str(page.get("label", "")).lower() in {"next", "следующая", "далее"}:
                    token = page.get("token") or page.get("cursor")
                    if token is not None and str(token).strip():
                        return str(token).strip()
        for key in ("next_cursor", "nextCursor", "next_token", "nextToken"):
            token = pagination.get(key) or data.get(key)
            if token is not None and str(token).strip():
                return str(token).strip()
        return None

    @staticmethod
    def classify_seen_id(external_id: str, seen_in_run: set[str], database_ids: set[str]) -> str:
        """Return new, database_duplicate or repeated_in_run for an ad ID."""
        if external_id in seen_in_run:
            return "repeated_in_run"
        seen_in_run.add(external_id)
        if external_id in database_ids:
            return "database_duplicate"
        return "new"

    def fetch_full_description(self, client: httpx.Client, url: str) -> str:
        if not url:
            return ""
        try:
            resp = client.get(url, timeout=10.0)
            if resp.status_code == 200:
                tree = LexborHTMLParser(resp.text)
                desc_node = tree.css_first('[itemprop="description"]') or tree.css_first('[class*="description"]')
                if desc_node:
                    return desc_node.text(strip=True)
        except Exception:
            pass
        return ""

    def scrape_new(
        self,
        target_count: int = 40,
        cat: int | None = 0,
        max_pages: int = 25,
        progress_callback=None,
        should_stop=None,
    ) -> int:
        """Collect up to target_count new ads; keep paging through duplicate-only pages."""
        target_count = min(max(1, int(target_count)), 200)
        max_pages = min(max(1, int(max_pages)), 50)
        params_base = self.build_search_params(cat)

        saved_count = 0
        pages_scanned = 0
        rows_seen = 0
        database_duplicates = 0
        repeated_in_run = 0
        company_ads_skipped = 0
        invalid_ads_skipped = 0
        saved_without_price = 0
        consecutive_no_new_pages = 0
        seen_in_run: set[str] = set()
        used_cursors: set[str] = set()
        page_diagnostics: list[dict] = []
        cursor: str | None = None
        end_reason = "max_pages_reached"

        def publish(phase: str, message: str, **extra):
            payload = {
                "phase": phase,
                "page": pages_scanned,
                "pages_scanned": pages_scanned,
                "rows_seen": rows_seen,
                "ads_received": rows_seen,
                "saved_count": saved_count,
                "target_count": target_count,
                "database_duplicates": database_duplicates,
                "repeated_in_run": repeated_in_run,
                "duplicates_skipped": database_duplicates + repeated_in_run,
                "unique_topics_seen": len(seen_in_run),
                "company_ads_skipped": company_ads_skipped,
                "invalid_ads_skipped": invalid_ads_skipped,
                "saved_without_price": saved_without_price,
                "consecutive_no_new_pages": consecutive_no_new_pages,
                "category_id": int(cat or 0),
                "page_diagnostics": list(page_diagnostics),
                "end_reason": end_reason if phase == "finished" else None,
                "message": message,
            }
            payload.update(extra)
            emit_scraper_progress(progress_callback, **payload)

        publish("starting", f"Kufar: категория ID {int(cat or 0)}, цель {target_count}")

        with httpx.Client(headers=self.HEADERS, timeout=20.0, follow_redirects=True) as client:
            for page_number in range(1, max_pages + 1):
                if scraper_stop_requested(should_stop):
                    end_reason = "stop_requested"
                    break
                if saved_count >= target_count:
                    end_reason = "target_reached"
                    break

                request_params = dict(params_base)
                if cursor:
                    request_params["cursor"] = cursor

                publish(
                    "page",
                    f"Kufar: загрузка страницы {page_number}",
                    page=page_number,
                    has_cursor=bool(cursor),
                    next_cursor_available=None,
                )

                response = client.get(self.BASE_URL, params=request_params)
                response.raise_for_status()
                data = response.json()
                ads = data.get("ads") or []
                if not isinstance(ads, list):
                    ads = []

                pages_scanned += 1
                rows_seen += len(ads)

                page_ids: list[str] = []
                page_saved = 0
                page_database_duplicates = 0
                page_repeated = 0
                page_company_skipped = 0
                page_invalid_skipped = 0
                page_saved_without_price = 0

                batch_ids = [str(ad.get("ad_id")) for ad in ads if isinstance(ad, dict) and ad.get("ad_id")]
                database_ids = set(
                    str(value)
                    for value in Listing.objects.filter(
                        platform=Platform.KUFAR,
                        external_id__in=batch_ids,
                    ).values_list("external_id", flat=True)
                ) if batch_ids else set()

                for ad in ads:
                    if scraper_stop_requested(should_stop):
                        end_reason = "stop_requested"
                        break
                    if saved_count >= target_count:
                        end_reason = "target_reached"
                        break
                    if not isinstance(ad, dict):
                        invalid_ads_skipped += 1
                        page_invalid_skipped += 1
                        continue
                    if ad.get("company_ad", False):
                        company_ads_skipped += 1
                        page_company_skipped += 1
                        continue

                    raw_external_id = ad.get("ad_id")
                    if raw_external_id in (None, ""):
                        invalid_ads_skipped += 1
                        page_invalid_skipped += 1
                        continue
                    external_id = str(raw_external_id)
                    page_ids.append(external_id)
                    classification = self.classify_seen_id(external_id, seen_in_run, database_ids)
                    if classification == "repeated_in_run":
                        repeated_in_run += 1
                        page_repeated += 1
                        continue
                    if classification == "database_duplicate":
                        database_duplicates += 1
                        page_database_duplicates += 1
                        continue

                    ad_url = ad.get("ad_link", "")
                    seller_name = "Частное лицо"
                    for param in ad.get("account_parameters", []) or []:
                        if isinstance(param, dict) and param.get("p") == "name" and param.get("v"):
                            seller_name = param.get("v")
                            break

                    price = None
                    price_raw = ad.get("price_byn")
                    try:
                        price_minor_units = int(str(price_raw))
                        if price_minor_units >= 0:
                            price = Decimal(price_minor_units) / Decimal(100)
                    except (TypeError, ValueError):
                        pass

                    pub_date = parse_datetime(ad.get("list_time")) if ad.get("list_time") else None
                    image_url = None
                    images = ad.get("images", [])
                    if isinstance(images, list) and images and isinstance(images[0], dict) and images[0].get("path"):
                        image_url = f"https://rms.kufar.by/v1/gallery/{images[0]['path']}"

                    city = ""
                    for item in ad.get("ad_parameters", []) or []:
                        if not isinstance(item, dict):
                            continue
                        label = item.get("pl", "")
                        if label in ["Город / Район", "Город", "Населенный пункт"]:
                            city = item.get("vl", "")
                            break
                        if label in ["Район", "Область", "Регион"] and not city:
                            city = item.get("vl", "")

                    full_desc = self.fetch_full_description(client, ad_url)
                    Listing.objects.create(
                        platform=Platform.KUFAR,
                        external_id=external_id,
                        url=ad_url,
                        title=ad.get("subject", ""),
                        description=full_desc or ad.get("body_short", "") or "",
                        price=price,
                        currency="BYN",
                        city=city or None,
                        seller_id=ad.get("account_id"),
                        seller_name=seller_name,
                        published_at=pub_date,
                        image_url=image_url,
                        raw_metadata={"category_id": ad.get("category"), "requested_category_id": int(cat or 0)},
                    )
                    saved_count += 1
                    page_saved += 1
                    if price is None:
                        saved_without_price += 1
                        page_saved_without_price += 1

                next_cursor = self.next_page_cursor(data)
                if next_cursor and next_cursor in used_cursors:
                    end_reason = "pagination_loop"
                    next_cursor = None
                elif next_cursor:
                    used_cursors.add(next_cursor)

                if page_saved == 0:
                    consecutive_no_new_pages += 1
                else:
                    consecutive_no_new_pages = 0

                page_diagnostics.append({
                    "page": page_number,
                    "offset": page_number - 1,
                    "status_code": response.status_code,
                    "rows_found": len(ads),
                    "unique_ids_in_page": len(set(page_ids)),
                    "saved_new": page_saved,
                    "database_duplicates": page_database_duplicates,
                    "repeated_in_run": page_repeated,
                    "company_ads_skipped": page_company_skipped,
                    "invalid_ads_skipped": page_invalid_skipped,
                    "saved_without_price": page_saved_without_price,
                    "requested_url": str(response.request.url),
                    "final_url": str(response.url),
                    "first_ids": page_ids[:5],
                    "last_ids": page_ids[-5:],
                    "fingerprint": sha1("|".join(page_ids).encode("utf-8")).hexdigest()[:12],
                    "next_cursor_available": bool(next_cursor),
                    "next_cursor_preview": (next_cursor[:18] + "…") if next_cursor else "",
                })

                publish(
                    "page_completed",
                    f"Kufar: страница {page_number}, новых {page_saved}, уже в БД {page_database_duplicates}, повторов в запуске {page_repeated}",
                    page=page_number,
                    next_cursor_available=bool(next_cursor),
                    last_page_diagnostics=page_diagnostics[-1],
                )

                if end_reason == "stop_requested":
                    break
                if saved_count >= target_count:
                    end_reason = "target_reached"
                    break
                if not ads:
                    end_reason = "no_ads_returned"
                    break
                if not next_cursor:
                    if end_reason != "pagination_loop":
                        end_reason = "no_next_cursor"
                    break
                cursor = next_cursor

            else:
                if saved_count < target_count:
                    end_reason = "max_pages_reached"

        final_message = (
            f"Kufar: сохранено {saved_count} из {target_count}"
            if saved_count >= target_count
            else f"Kufar: сохранено {saved_count} из {target_count}; {end_reason}"
        )
        publish("finished", final_message)
        return saved_count
