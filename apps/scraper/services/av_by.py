from __future__ import annotations

import re
from decimal import Decimal
from urllib.parse import urljoin

import httpx
from django.db import IntegrityError
from selectolax.lexbor import LexborHTMLParser

from apps.listings.models import Listing, Platform
from apps.scraper.services.common import classify_external_id, ids_fingerprint, compact_text
from apps.scraper.utils import emit_scraper_progress, parse_russian_date, scraper_stop_requested


class AvByScraper:
    """av.by scraper using the original site's /filter?page=N pagination.

    The established BASE_URLS and listing-item extraction selectors are kept
    from the baseline implementation. The rebuild adds the same diagnostics
    and duplicate accounting used by Kufar and Onliner.
    """

    BASE_URLS = {
        "cars": "https://cars.av.by/filter",
        "moto": "https://moto.av.by/filter",
        "truck": "https://truck.av.by/filter",
    }
    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ru-RU,ru;q=0.9",
    }

    @staticmethod
    def parse_listing_id(href: str) -> str | None:
        normalized = (href or "").lower()
        # Preserve the baseline exclusion: finance/leasing links are not ads.
        if "finance" in normalized or "leasing" in normalized:
            return None
        match = re.search(r"/(\d+)(?:[/?#]|$)", href or "")
        return match.group(1) if match else None

    @staticmethod
    def classify_seen_id(external_id: str, seen_in_run: set[str], database_ids: set[str]) -> str:
        return classify_external_id(external_id, seen_in_run, database_ids)

    @staticmethod
    def build_page_url(category: str, page: int) -> str:
        base_url = AvByScraper.BASE_URLS.get(category)
        if not base_url:
            raise ValueError(f"Неизвестный раздел av.by: {category}")
        if page <= 1:
            return base_url
        return f"{base_url}?page={page}"

    def fetch_car_details(self, client: httpx.Client, url: str) -> tuple[str, str | None]:
        try:
            response = client.get(url, timeout=10.0)
            if response.status_code != 200:
                return "", None
            tree = LexborHTMLParser(response.text)
            description = ""
            comment_node = tree.css_first(".card__comment") or tree.css_first('[class*="card__comment"]')
            if comment_node:
                raw_text = comment_node.text(separator="\n", strip=True)
                description = re.sub(r"^Описание\s*", "", raw_text, flags=re.IGNORECASE).strip()
            og_image = tree.css_first('meta[property="og:image"]')
            image_url = og_image.attributes.get("content") if og_image else None
            return description, image_url
        except Exception:
            return "", None

    @staticmethod
    def _parse_price(item) -> Decimal | None:
        price_node = (
            item.css_first("[class*='price-primary']")
            or item.css_first("[class*='listing-item__price']")
        )
        if not price_node:
            return None
        raw = price_node.text(strip=True)
        before_currency = raw.split("руб")[0] if "руб" in raw.lower() else raw
        digits = re.sub(r"[^\d]", "", before_currency)
        if not digits:
            return None
        try:
            return Decimal(digits)
        except Exception:
            return None

    @staticmethod
    def _title_node(item):
        return (
            item.css_first("h3 a")
            or item.css_first("a.listing-item__link")
            or item.css_first('[class*="listing-item__title"] a')
        )

    @staticmethod
    def _page_title(tree) -> str:
        node = tree.css_first("title")
        return compact_text(node.text(strip=True) if node else "", 140)

    @staticmethod
    def _challenge_detected(html: str) -> bool:
        lowered = (html or "").lower()
        markers = (
            "captcha", "cloudflare", "access denied", "доступ ограничен",
            "подтвердите, что вы не робот", "проверка браузера",
        )
        return any(marker in lowered for marker in markers)

    def scrape_new(
        self,
        target_count: int = 50,
        category: str = "cars",
        max_pages: int = 30,
        progress_callback=None,
        should_stop=None,
    ) -> int:
        target_count = min(max(1, int(target_count)), 200)
        max_pages = min(max(1, int(max_pages)), 60)
        if category not in self.BASE_URLS:
            raise ValueError(
                f"Неизвестный раздел av.by '{category}'. Допустимые значения: {', '.join(self.BASE_URLS)}"
            )

        saved_count = 0
        pages_scanned = 0
        rows_seen = 0
        valid_ids = 0
        database_duplicates = 0
        repeated_in_run = 0
        invalid_rows = 0
        saved_without_price = 0
        consecutive_no_new_pages = 0
        seen_in_run: set[str] = set()
        seen_page_fingerprints: set[str] = set()
        page_diagnostics: list[dict] = []
        end_reason = "max_pages_reached"

        def payload(**extra):
            return {
                "platform": "av_by",
                "category": category,
                "pages_scanned": pages_scanned,
                "rows_seen": rows_seen,
                "valid_ids": valid_ids,
                "unique_ids_seen": len(seen_in_run),
                "database_duplicates": database_duplicates,
                "repeated_in_run": repeated_in_run,
                "duplicates_skipped": database_duplicates + repeated_in_run,
                "invalid_rows": invalid_rows,
                "saved_without_price": saved_without_price,
                "consecutive_no_new_pages": consecutive_no_new_pages,
                "saved_count": saved_count,
                "target_count": target_count,
                "page_diagnostics": list(page_diagnostics),
                "end_reason": end_reason,
                **extra,
            }

        emit_scraper_progress(
            progress_callback,
            phase="starting",
            message=f"av.by: старт · раздел {category} · цель {target_count}",
            **payload(),
        )

        with httpx.Client(headers=self.HEADERS, timeout=20.0, follow_redirects=True) as client:
            for page_number in range(1, max_pages + 1):
                if scraper_stop_requested(should_stop):
                    end_reason = "stop_requested"
                    break
                if saved_count >= target_count:
                    end_reason = "target_reached"
                    break

                requested_url = self.build_page_url(category, page_number)
                emit_scraper_progress(
                    progress_callback,
                    phase="page_started",
                    page=page_number,
                    current_url=requested_url,
                    message=f"av.by: запрос страницы {page_number}",
                    **payload(),
                )
                response = client.get(requested_url)
                response.raise_for_status()
                pages_scanned += 1
                tree = LexborHTMLParser(response.text)
                items = tree.css("div.listing-item")
                if not items:
                    # Broader fallback for markup variants, without changing
                    # the original selector when it already works.
                    items = tree.css('[class*="listing-item"]')

                if not items:
                    title = self._page_title(tree)
                    challenge = self._challenge_detected(response.text)
                    end_reason = "blocked_or_markup_changed" if challenge else ("no_cards_first_page" if page_number == 1 else "feed_end")
                    page_diagnostics.append({
                        "page": page_number,
                        "status_code": response.status_code,
                        "requested_url": requested_url,
                        "final_url": str(response.url),
                        "rows_found": 0,
                        "valid_ids": 0,
                        "unique_ids_in_page": 0,
                        "saved_new": 0,
                        "database_duplicates": 0,
                        "repeated_in_run": 0,
                        "invalid_rows": 0,
                        "saved_without_price": 0,
                        "first_ids": [],
                        "last_ids": [],
                        "fingerprint": ids_fingerprint([]),
                        "page_title": title,
                        "html_length": len(response.text),
                        "challenge_detected": challenge,
                    })
                    emit_scraper_progress(
                        progress_callback,
                        phase="page_completed",
                        page=page_number,
                        message=(
                            f"av.by: на странице {page_number} не найдено карточек; "
                            f"title={title or '—'}; HTML={len(response.text)} символов"
                        ),
                        **payload(),
                        last_page_diagnostics=page_diagnostics[-1],
                    )
                    break

                rows_seen += len(items)
                parsed_items = []
                page_ids: list[str] = []
                page_invalid = 0
                for item in items:
                    title_node = self._title_node(item)
                    if not title_node:
                        invalid_rows += 1
                        page_invalid += 1
                        continue
                    href = str(title_node.attributes.get("href", "") or "").strip()
                    external_id = self.parse_listing_id(href)
                    if not external_id:
                        invalid_rows += 1
                        page_invalid += 1
                        continue
                    valid_ids += 1
                    page_ids.append(external_id)
                    parsed_items.append((external_id, item, title_node, href))

                candidate_ids = list(dict.fromkeys(
                    external_id for external_id, *_ in parsed_items if external_id not in seen_in_run
                ))
                database_ids = set(
                    str(value) for value in Listing.objects.filter(
                        platform=Platform.AV_BY,
                        external_id__in=candidate_ids,
                    ).values_list("external_id", flat=True)
                ) if candidate_ids else set()

                page_saved = page_db_duplicates = page_repeats = page_without_price = 0
                for external_id, item, title_node, href in parsed_items:
                    if scraper_stop_requested(should_stop):
                        end_reason = "stop_requested"
                        break
                    if saved_count >= target_count:
                        end_reason = "target_reached"
                        break

                    classification = self.classify_seen_id(external_id, seen_in_run, database_ids)
                    if classification == "repeated_in_run":
                        repeated_in_run += 1
                        page_repeats += 1
                        continue
                    if classification == "database_duplicate":
                        database_duplicates += 1
                        page_db_duplicates += 1
                        continue

                    domain = self.BASE_URLS[category].split("/filter")[0] + "/"
                    full_url = urljoin(domain, href)
                    title = re.sub(r"\s+", " ", title_node.text(separator=" ", strip=True)).strip()
                    if not title:
                        invalid_rows += 1
                        page_invalid += 1
                        continue

                    loc_node = item.css_first('[class*="listing-item__location"]')
                    city = loc_node.text(strip=True) if loc_node else ""
                    date_node = item.css_first('[class*="listing-item__date"]')
                    published_at = parse_russian_date(date_node.text(strip=True)) if date_node else None
                    price = self._parse_price(item)
                    description, image_url = self.fetch_car_details(client, full_url)

                    defaults = {
                        "url": full_url,
                        "title": title,
                        "description": description,
                        "price": price,
                        "currency": "BYN",
                        "city": city or None,
                        "seller_name": "Частное лицо",
                        "published_at": published_at,
                        "image_url": image_url,
                        "raw_metadata": {
                            "vehicle_type": category,
                            "scraper_page": page_number,
                        },
                    }
                    try:
                        _, created = Listing.objects.get_or_create(
                            platform=Platform.AV_BY,
                            external_id=external_id,
                            defaults=defaults,
                        )
                    except IntegrityError:
                        created = False
                    if created:
                        saved_count += 1
                        page_saved += 1
                        if price is None:
                            saved_without_price += 1
                            page_without_price += 1
                    else:
                        database_duplicates += 1
                        page_db_duplicates += 1

                fingerprint = ids_fingerprint(page_ids)
                repeated_page = fingerprint in seen_page_fingerprints and bool(page_ids)
                seen_page_fingerprints.add(fingerprint)
                if page_saved == 0:
                    consecutive_no_new_pages += 1
                else:
                    consecutive_no_new_pages = 0

                page_diagnostics.append({
                    "page": page_number,
                    "status_code": response.status_code,
                    "requested_url": requested_url,
                    "final_url": str(response.url),
                    "rows_found": len(items),
                    "valid_ids": len(page_ids),
                    "unique_ids_in_page": len(set(page_ids)),
                    "saved_new": page_saved,
                    "database_duplicates": page_db_duplicates,
                    "repeated_in_run": page_repeats,
                    "invalid_rows": page_invalid,
                    "saved_without_price": page_without_price,
                    "first_ids": page_ids[:5],
                    "last_ids": page_ids[-5:],
                    "fingerprint": fingerprint,
                    "same_content_as_previous_page": repeated_page,
                    "page_title": self._page_title(tree),
                    "html_length": len(response.text),
                })
                emit_scraper_progress(
                    progress_callback,
                    phase="page_completed",
                    page=page_number,
                    message=(
                        f"av.by: страница {page_number} · строк {len(items)} · новых {page_saved} · "
                        f"уже в БД {page_db_duplicates} · повторов в запуске {page_repeats}"
                    ),
                    **payload(),
                    last_page_diagnostics=page_diagnostics[-1],
                )

                if end_reason == "stop_requested":
                    break
                if saved_count >= target_count:
                    end_reason = "target_reached"
                    break
                if repeated_page:
                    end_reason = "repeated_page_content"
                    break
            else:
                end_reason = "max_pages_reached"

        if saved_count >= target_count:
            end_reason = "target_reached"
        elif scraper_stop_requested(should_stop):
            end_reason = "stop_requested"

        emit_scraper_progress(
            progress_callback,
            phase="finished",
            message=f"av.by: сохранено {saved_count} из {target_count}",
            **payload(),
        )
        return saved_count
