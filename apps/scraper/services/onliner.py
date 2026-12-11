import hashlib
import re
from decimal import Decimal
from time import monotonic, sleep
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from selectolax.lexbor import LexborHTMLParser

from apps.listings.models import Listing, Platform
from apps.scraper.utils import (
    emit_scraper_progress,
    parse_russian_date,
    scraper_stop_requested,
)


class OnlinerDetailsLoader:
    REQUEST_INTERVAL = 0.8

    def __init__(self, client):
        self.client = client
        self.next_request_at = 0.0
        self.attempts = 0
        self.rate_limited = 0
        self.consecutive_errors = 0

    def fetch(self, external_id):
        if self.rate_limited or self.consecutive_errors >= 3:
            return "", []
        delay = self.next_request_at - monotonic()
        if delay > 0:
            sleep(delay)
        self.next_request_at = monotonic() + self.REQUEST_INTERVAL
        self.attempts += 1
        try:
            response = self.client.get(
                f"{OnlinerScraper.BASE_ORIGIN}viewtopic.php",
                params={"t": external_id},
                follow_redirects=False,
                timeout=6,
            )
        except httpx.RequestError:
            self.consecutive_errors += 1
            return "", []
        if response.status_code == 429:
            self.rate_limited += 1
        self.consecutive_errors = self.consecutive_errors + 1 if response.status_code >= 500 else 0
        return OnlinerScraper.parse_topic_details(response.text) if response.status_code == 200 else ("", [])


class OnlinerScraper:
    BASE_URL = "https://baraholka.onliner.by/viewforum.php"
    BASE_ORIGIN = "https://baraholka.onliner.by/"
    HEADERS = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ru-RU,ru;q=0.9",
    }
    PAGE_SIZE = 50

    @classmethod
    def parse_topic_details(cls, html):
        tree = LexborHTMLParser(html)
        post = tree.css_first('.msgpost.msgfirst .msgpost-txt-i .content[id^="message_"]')
        if post is None:
            return "", []
        text = "\n".join(line for line in post.text(separator="\n", strip=True).splitlines() if line.strip())
        photos = []
        for node in post.css("img.msgpost-img"):
            src = node.attributes.get("src")
            if not src:
                continue
            url = urljoin(cls.BASE_ORIGIN, src)
            parsed = urlparse(url)
            if parsed.scheme == "https" and parsed.hostname == "content.onliner.by" and url not in photos:
                photos.append(url)
        return text, photos

    @staticmethod
    def _topic_rows(tree):
        """Return unique topic rows without requiring a price cell."""
        result = []
        seen_hrefs = set()

        for row in tree.css("tr"):
            title_node = (
                row.css_first("h2.wraptxt a")
                or row.css_first('h2 a[href*="viewtopic.php?t="]')
                or row.css_first('a[href*="viewtopic.php?t="]')
            )
            if not title_node:
                continue

            href = title_node.attributes.get("href", "")
            if "viewtopic.php" not in href or "t=" not in href:
                continue
            if href in seen_hrefs:
                continue
            seen_hrefs.add(href)
            result.append((row, title_node, href))

        # Fallback for markup where topic headings are no longer wrapped in <tr>.
        if not result:
            anchors = list(tree.css("h2.wraptxt a"))
            if not anchors:
                anchors = list(tree.css('a[href*="viewtopic.php?t="]'))

            for title_node in anchors:
                href = title_node.attributes.get("href", "")
                if "viewtopic.php" not in href or "t=" not in href or href in seen_hrefs:
                    continue
                seen_hrefs.add(href)

                row = title_node
                while row is not None and getattr(row, "tag", "") != "tr":
                    row = getattr(row, "parent", None)
                if row is None:
                    row = getattr(title_node, "parent", None) or title_node
                result.append((row, title_node, href))

        return result

    @staticmethod
    def _topic_id(href: str) -> str | None:
        match = re.search(r"(?:[?&])t=(\d+)", href or "")
        return match.group(1) if match else None

    @classmethod
    def _pagination_offsets(cls, tree, forum_id: int) -> list[int]:
        """Read real page offsets from Onliner's pagination links for this forum."""
        offsets = set()
        for link in tree.css("a[href]"):
            href = link.attributes.get("href", "")
            if "viewforum.php" not in href:
                continue
            absolute = urljoin(cls.BASE_ORIGIN, href)
            parsed = urlparse(absolute)
            if parsed.hostname not in {"baraholka.onliner.by", "www.baraholka.onliner.by"}:
                continue
            if not parsed.path.rstrip("/").endswith("viewforum.php"):
                continue
            query = parse_qs(parsed.query)
            linked_forum = query.get("f", [None])[0]
            if linked_forum is None or str(linked_forum) != str(forum_id):
                continue
            try:
                offset = int(query.get("start", ["0"])[0] or 0)
            except (TypeError, ValueError):
                continue
            if offset >= 0:
                offsets.add(offset)
        return sorted(offsets)

    @classmethod
    def _next_page_offset(cls, tree, forum_id: int, current_offset: int):
        """Return (next_offset, pagination_found, all_offsets)."""
        offsets = cls._pagination_offsets(tree, forum_id)
        if not offsets:
            return current_offset + cls.PAGE_SIZE, False, []
        future = [offset for offset in offsets if offset > current_offset]
        return (min(future) if future else None), True, offsets

    @staticmethod
    def _page_fingerprint(topic_ids) -> str:
        payload = "|".join(str(item) for item in topic_ids)
        return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]

    @staticmethod
    def _challenge_detected(html: str) -> bool:
        lowered = (html or "").lower()
        markers = (
            "captcha", "cloudflare", "access denied", "доступ ограничен",
            "подтвердите, что вы не робот", "проверка браузера",
        )
        return any(marker in lowered for marker in markers)

    @staticmethod
    def _page_title(tree) -> str:
        node = tree.css_first("title")
        return " ".join(node.text(strip=True).split())[:160] if node else ""

    def scrape_new(
        self,
        target_count: int = 40,
        forum_id: int = 286,
        max_pages: int = 100,
        progress_callback=None,
        should_stop=None,
    ) -> int:
        """Collect new topics following the forum's real pagination links.

        Database duplicates and repeats within this run are counted separately.
        Exact repeated page content is treated as a pagination loop and stops the scan.
        """
        target_count = min(max(1, int(target_count)), 200)
        max_pages = min(max(1, int(max_pages)), 100)

        saved_count = 0
        pages_scanned = 0
        rows_seen = 0
        valid_topics = 0
        database_duplicates = 0
        repeated_in_run = 0
        invalid_topic_rows = 0
        saved_without_price = 0
        description_stats = dict(full=0, short=0, missing=0)
        consecutive_no_new_pages = 0
        repeated_page_count = 0
        unique_topics_seen = set()
        seen_page_fingerprints = set()
        seen_offsets = set()
        page_diagnostics = []
        end_reason = "max_pages_reached"
        current_offset = 0

        def progress_payload(**extra):
            return {
                "platform": "onliner",
                "forum_id": forum_id,
                "pages_scanned": pages_scanned,
                "rows_seen": rows_seen,
                "valid_topics": valid_topics,
                "valid_ids": valid_topics,
                "duplicates_skipped": database_duplicates + repeated_in_run,
                "database_duplicates": database_duplicates,
                "repeated_in_run": repeated_in_run,
                "unique_topics_seen": len(unique_topics_seen),
                "unique_ids_seen": len(unique_topics_seen),
                "repeated_page_count": repeated_page_count,
                "invalid_topic_rows": invalid_topic_rows,
                "invalid_rows": invalid_topic_rows,
                "saved_without_price": saved_without_price,
                "description_stats": {
                    **description_stats,
                    "requests": details.attempts,
                    "rate_limited": details.rate_limited,
                },
                "saved_count": saved_count,
                "target_count": target_count,
                "consecutive_no_new_pages": consecutive_no_new_pages,
                "page_diagnostics": list(page_diagnostics),
                **extra,
            }

        with httpx.Client(headers=self.HEADERS, timeout=20.0, follow_redirects=True) as client:
            details = OnlinerDetailsLoader(client)
            for page_index in range(max_pages):
                if saved_count >= target_count:
                    end_reason = "target_reached"
                    break
                if scraper_stop_requested(should_stop):
                    end_reason = "stop_requested"
                    break
                if current_offset in seen_offsets:
                    end_reason = "pagination_loop"
                    break
                seen_offsets.add(current_offset)

                page_number = page_index + 1
                requested_url = f"{self.BASE_URL}?f={forum_id}&start={current_offset}"
                emit_scraper_progress(
                    progress_callback,
                    phase="page",
                    page=page_number,
                    start_offset=current_offset,
                    requested_url=requested_url,
                    message=f"Onliner: загрузка страницы {page_number} (start={current_offset})",
                    **progress_payload(),
                )

                response = client.get(
                    self.BASE_URL,
                    params={"f": forum_id, "start": current_offset},
                )
                response.raise_for_status()
                pages_scanned += 1
                final_url = str(response.url)

                tree = LexborHTMLParser(response.text)
                topic_rows = self._topic_rows(tree)
                pagination_offsets = self._pagination_offsets(tree, forum_id)
                if not topic_rows:
                    challenge = self._challenge_detected(response.text)
                    end_reason = "blocked_or_markup_changed" if challenge else "feed_end"
                    diagnostic = {
                        "page": page_number,
                        "offset": current_offset,
                        "requested_url": requested_url,
                        "final_url": final_url,
                        "status_code": response.status_code,
                        "rows_found": 0,
                        "valid_ids": 0,
                        "unique_ids_in_page": 0,
                        "saved_new": 0,
                        "database_duplicates": 0,
                        "repeated_in_run": 0,
                        "first_ids": [],
                        "last_ids": [],
                        "fingerprint": self._page_fingerprint([]),
                        "same_content_as_previous_page": False,
                        "pagination_offsets": pagination_offsets,
                        "next_offset": None,
                        "challenge_detected": challenge,
                        "page_title": self._page_title(tree),
                        "html_length": len(response.text),
                    }
                    page_diagnostics.append(diagnostic)
                    emit_scraper_progress(
                        progress_callback,
                        phase="page_completed",
                        page=page_number,
                        start_offset=current_offset,
                        last_page_requested_url=requested_url,
                        last_page_final_url=final_url,
                        **progress_payload(),
                    )
                    break

                rows_seen += len(topic_rows)
                parsed_rows = []
                page_ids = []
                for row, title_node, href in topic_rows:
                    external_id = self._topic_id(href)
                    if not external_id:
                        invalid_topic_rows += 1
                        continue
                    valid_topics += 1
                    page_ids.append(external_id)
                    parsed_rows.append((external_id, row, title_node, href))

                # This query is limited to IDs on the current page. IDs discovered
                # earlier in this run are classified separately via unique_topics_seen.
                candidate_ids = {external_id for external_id, *_ in parsed_rows if external_id not in unique_topics_seen}
                existing_ids = set(
                    Listing.objects.filter(
                        platform=Platform.ONLINER,
                        external_id__in=candidate_ids,
                    ).values_list("external_id", flat=True)
                ) if candidate_ids else set()

                page_saved = 0
                page_db_duplicates = 0
                page_run_repeats = 0

                for external_id, row, title_node, href in parsed_rows:
                    if saved_count >= target_count:
                        end_reason = "target_reached"
                        break
                    if scraper_stop_requested(should_stop):
                        end_reason = "stop_requested"
                        break

                    if external_id in unique_topics_seen:
                        repeated_in_run += 1
                        page_run_repeats += 1
                        continue

                    title = title_node.text(strip=True)
                    if not title:
                        invalid_topic_rows += 1
                        continue

                    unique_topics_seen.add(external_id)
                    if external_id in existing_ids:
                        database_duplicates += 1
                        page_db_duplicates += 1
                        continue

                    full_url = (
                        href
                        if href.startswith("http://") or href.startswith("https://")
                        else urljoin(self.BASE_ORIGIN, href.lstrip("/"))
                    )

                    desc_node = row.css_first("p.ba-description")
                    short_description = desc_node.text(strip=True) if desc_node else ""
                    full_description, photos = details.fetch(external_id)
                    if scraper_stop_requested(should_stop):
                        end_reason = "stop_requested"
                        break
                    description = full_description or short_description
                    description_source = "full" if full_description else "short" if short_description else "missing"

                    city_node = row.css_first("p.ba-signature strong")
                    city = city_node.text(strip=True) if city_node else ""

                    user_node = (
                        row.css_first("p.ba-signature a[href*='/user/']")
                        or row.css_first("p.ba-signature a")
                    )
                    seller_name = "Не указан"
                    seller_id = None
                    if user_node:
                        seller_name = user_node.text(strip=True) or "Не указан"
                        user_match = re.search(r"/user/(\d+)", user_node.attributes.get("href", ""))
                        if user_match:
                            seller_id = user_match.group(1)

                    price = None
                    price_node = (
                        row.css_first("td.cost div.price-primary")
                        or row.css_first("td.cost")
                        or row.css_first(".price-primary")
                    )
                    if price_node:
                        clean_price = re.search(r"([\d\s]+[.,]?\d*)", price_node.text(strip=True))
                        if clean_price:
                            try:
                                price = Decimal(clean_price.group(1).replace(" ", "").replace(",", "."))
                            except Exception:
                                price = None

                    img_node = row.css_first("td.ph img") or row.css_first("img")
                    image_url = img_node.attributes.get("src") if img_node else None
                    if photos:
                        image_url = photos[0]
                    date_node = row.css_first("p.ba-post-up")
                    pub_date = parse_russian_date(date_node.text(strip=True)) if date_node else None

                    Listing.objects.create(
                        platform=Platform.ONLINER,
                        external_id=external_id,
                        url=full_url,
                        title=title,
                        description=description,
                        price=price,
                        currency="BYN",
                        city=city or None,
                        seller_id=seller_id,
                        seller_name=seller_name,
                        published_at=pub_date,
                        image_url=image_url,
                        raw_metadata={
                            "forum_id": forum_id,
                            "scraper_page_start": current_offset,
                            "scraper_page_number": page_number,
                            "description_source": description_source,
                            "photo_urls": photos,
                        },
                    )
                    saved_count += 1
                    page_saved += 1
                    description_stats[description_source] += 1
                    if price is None:
                        saved_without_price += 1

                if page_saved == 0:
                    consecutive_no_new_pages += 1
                else:
                    consecutive_no_new_pages = 0

                fingerprint = self._page_fingerprint(page_ids)
                same_content = fingerprint in seen_page_fingerprints
                if same_content:
                    repeated_page_count += 1
                else:
                    seen_page_fingerprints.add(fingerprint)

                next_offset, pagination_found, offsets = self._next_page_offset(
                    tree, forum_id, current_offset
                )
                diagnostic = {
                    "page": page_number,
                    "offset": current_offset,
                    "requested_url": requested_url,
                    "final_url": final_url,
                    "status_code": response.status_code,
                    "rows_found": len(topic_rows),
                    "valid_ids": len(page_ids),
                    "unique_ids_in_page": len(set(page_ids)),
                    "saved_new": page_saved,
                    "database_duplicates": page_db_duplicates,
                    "repeated_in_run": page_run_repeats,
                    "first_ids": page_ids[:5],
                    "last_ids": page_ids[-5:],
                    "fingerprint": fingerprint,
                    "same_content_as_previous_page": same_content,
                    "pagination_offsets": offsets,
                    "pagination_found": pagination_found,
                    "next_offset": next_offset,
                }
                page_diagnostics.append(diagnostic)

                emit_scraper_progress(
                    progress_callback,
                    phase="page_completed",
                    page=page_number,
                    start_offset=current_offset,
                    last_page_requested_url=requested_url,
                    last_page_final_url=final_url,
                    last_page_fingerprint=fingerprint,
                    last_page_first_ids=page_ids[:5],
                    last_page_last_ids=page_ids[-5:],
                    message=(
                        f"Onliner: страница {page_number}; start={current_offset}; "
                        f"найдено {len(topic_rows)}, новых {page_saved}, "
                        f"повторов в запуске {page_run_repeats}, уже в БД {page_db_duplicates}"
                    ),
                    **progress_payload(),
                )

                if saved_count >= target_count:
                    end_reason = "target_reached"
                    break
                if scraper_stop_requested(should_stop):
                    end_reason = "stop_requested"
                    break
                if same_content:
                    end_reason = "repeated_page_content"
                    break
                if pagination_found and next_offset is None:
                    end_reason = "pagination_end"
                    break
                if next_offset is None:
                    end_reason = "pagination_end"
                    break
                current_offset = next_offset
            else:
                end_reason = "max_pages_reached"

        if saved_count >= target_count:
            end_reason = "target_reached"
        elif scraper_stop_requested(should_stop):
            end_reason = "stop_requested"

        duplicates_skipped = database_duplicates + repeated_in_run
        emit_scraper_progress(
            progress_callback,
            phase="finished",
            page=pages_scanned,
            end_reason=end_reason,
            message=f"Onliner: {saved_count}/{target_count}; причина завершения: {end_reason}",
            last_page_diagnostics=page_diagnostics[-1] if page_diagnostics else {},
            **progress_payload(),
        )
        return saved_count
