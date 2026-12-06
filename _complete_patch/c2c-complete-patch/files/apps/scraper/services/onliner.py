import re
from decimal import Decimal

import httpx
from selectolax.lexbor import LexborHTMLParser

from apps.listings.models import Listing, Platform
from apps.scraper.utils import (
    emit_scraper_progress,
    parse_russian_date,
    scraper_stop_requested,
)


class OnlinerScraper:
    BASE_URL = "https://baraholka.onliner.by/viewforum.php"
    HEADERS = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ru-RU,ru;q=0.9",
    }

    @staticmethod
    def _topic_rows(tree):
        """Return topic rows without requiring a price cell to be present."""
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

    def scrape_new(
        self,
        target_count: int = 40,
        forum_id: int = 1178,
        max_pages: int = 40,
        progress_callback=None,
        should_stop=None,
    ) -> int:
        """Collect up to target_count new topics, including topics without a price.

        A 40-page safety cap allows the scraper to move past already-known topics
        while still bounding a single run to at most 2,000 topic rows.
        """
        target_count = min(max(1, int(target_count)), 200)
        max_pages = min(max(1, int(max_pages)), 100)
        saved_count = 0
        pages_scanned = 0
        rows_seen = 0
        valid_topics = 0
        duplicates_skipped = 0
        invalid_topic_rows = 0
        saved_without_price = 0
        consecutive_no_new_pages = 0
        end_reason = "max_pages_reached"

        with httpx.Client(headers=self.HEADERS, timeout=15.0, follow_redirects=True) as client:
            for page_index in range(max_pages):
                if saved_count >= target_count:
                    end_reason = "target_reached"
                    break
                if scraper_stop_requested(should_stop):
                    end_reason = "stop_requested"
                    break

                page_number = page_index + 1
                emit_scraper_progress(
                    progress_callback,
                    phase="page",
                    page=page_number,
                    pages_scanned=pages_scanned,
                    rows_seen=rows_seen,
                    valid_topics=valid_topics,
                    duplicates_skipped=duplicates_skipped,
                    saved_without_price=saved_without_price,
                    saved_count=saved_count,
                    target_count=target_count,
                    consecutive_no_new_pages=consecutive_no_new_pages,
                    message=f"Onliner: загрузка страницы {page_number} (start={page_index * 50})",
                )

                response = client.get(
                    self.BASE_URL,
                    params={"f": forum_id, "start": page_index * 50},
                )
                response.raise_for_status()
                pages_scanned += 1

                tree = LexborHTMLParser(response.text)
                topic_rows = self._topic_rows(tree)
                if not topic_rows:
                    end_reason = "no_topic_rows_or_feed_end"
                    break

                rows_seen += len(topic_rows)
                parsed_rows = []
                batch_ids = []
                for row, title_node, href in topic_rows:
                    external_id = self._topic_id(href)
                    if not external_id:
                        invalid_topic_rows += 1
                        continue
                    valid_topics += 1
                    batch_ids.append(external_id)
                    parsed_rows.append((external_id, row, title_node, href))

                existing_ids = set(
                    Listing.objects.filter(
                        platform=Platform.ONLINER,
                        external_id__in=batch_ids,
                    ).values_list("external_id", flat=True)
                )

                page_saved = 0
                page_duplicates = 0
                for external_id, row, title_node, href in parsed_rows:
                    if saved_count >= target_count:
                        end_reason = "target_reached"
                        break
                    if scraper_stop_requested(should_stop):
                        end_reason = "stop_requested"
                        break
                    if external_id in existing_ids:
                        duplicates_skipped += 1
                        page_duplicates += 1
                        continue

                    title = title_node.text(strip=True)
                    if not title:
                        invalid_topic_rows += 1
                        continue

                    full_url = (
                        href
                        if href.startswith("http://") or href.startswith("https://")
                        else f"https://baraholka.onliner.by/{href.lstrip('/')}"
                    )

                    desc_node = row.css_first("p.ba-description")
                    description = desc_node.text(strip=True) if desc_node else ""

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
                        user_match = re.search(
                            r"/user/(\d+)",
                            user_node.attributes.get("href", ""),
                        )
                        if user_match:
                            seller_id = user_match.group(1)

                    # Price is optional. Do not discard an otherwise valid listing
                    # merely because Onliner has no price cell/value for it.
                    price = None
                    price_node = (
                        row.css_first("td.cost div.price-primary")
                        or row.css_first("td.cost")
                        or row.css_first(".price-primary")
                    )
                    if price_node:
                        clean_price = re.search(
                            r"([\d\s]+[.,]?\d*)",
                            price_node.text(strip=True),
                        )
                        if clean_price:
                            try:
                                price = Decimal(
                                    clean_price.group(1).replace(" ", "").replace(",", ".")
                                )
                            except Exception:
                                price = None

                    img_node = row.css_first("td.ph img") or row.css_first("img")
                    image_url = img_node.attributes.get("src") if img_node else None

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
                        raw_metadata={"forum_id": forum_id},
                    )
                    existing_ids.add(external_id)
                    saved_count += 1
                    page_saved += 1
                    if price is None:
                        saved_without_price += 1

                    emit_scraper_progress(
                        progress_callback,
                        phase="saving",
                        page=page_number,
                        pages_scanned=pages_scanned,
                        rows_seen=rows_seen,
                        valid_topics=valid_topics,
                        duplicates_skipped=duplicates_skipped,
                        saved_without_price=saved_without_price,
                        saved_count=saved_count,
                        target_count=target_count,
                        message=f"Onliner: сохранено {saved_count} из {target_count}",
                    )

                if saved_count >= target_count:
                    end_reason = "target_reached"
                    break
                if scraper_stop_requested(should_stop):
                    end_reason = "stop_requested"
                    break

                if page_saved == 0:
                    consecutive_no_new_pages += 1
                else:
                    consecutive_no_new_pages = 0

                # Do not stop merely because several pages contain only known IDs.
                # The requested number counts NEW listings, so the scraper must
                # continue deeper into the forum feed until it reaches an empty
                # page, the target, a user stop request, or the max_pages safety cap.
                # This avoids repeatedly scanning only the first pages forever.

            else:
                end_reason = "max_pages_reached"

        if saved_count >= target_count:
            end_reason = "target_reached"
        elif scraper_stop_requested(should_stop):
            end_reason = "stop_requested"

        emit_scraper_progress(
            progress_callback,
            phase="finished",
            page=pages_scanned,
            pages_scanned=pages_scanned,
            rows_seen=rows_seen,
            valid_topics=valid_topics,
            duplicates_skipped=duplicates_skipped,
            invalid_topic_rows=invalid_topic_rows,
            saved_without_price=saved_without_price,
            saved_count=saved_count,
            target_count=target_count,
            consecutive_no_new_pages=consecutive_no_new_pages,
            end_reason=end_reason,
            message=f"Onliner: {saved_count}/{target_count}; причина завершения: {end_reason}",
        )
        return saved_count
