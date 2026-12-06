"""Deterministic category, intent and anomaly-group normalization for C2C listings.

Text-derived labels are heuristics, not ground truth. Platform IDs are mapped
only using the observed examples collected during this project.
"""

from __future__ import annotations

import re
from typing import Any


CATEGORY_LABELS = {
    "vehicles": "Транспорт",
    "photography": "Фото- и видеотехника",
    "gaming": "Игры и игровые устройства",
    "tv_video": "Телевизоры и видеотехника",
    "audio": "Аудиотехника",
    "headphones": "Наушники и гарнитуры",
    "computer_services": "Компьютерные услуги и ремонт",
    "software_services": "Разработка и IT-услуги",
    "software_digital": "Программное обеспечение и цифровые товары",
    "printing_services": "Услуги печати и ремонта оргтехники",
    "printing_supplies": "Расходники для печати",
    "printing_components": "Комплектующие для печатной техники",
    "computer_components": "Комплектующие и периферия компьютеров",
    "computers": "Компьютеры и ноутбуки",
    "office_electronics": "Офисная электроника",
    "other": "Прочее / не определено",
}

# Three sufficiently broad groups for the current 150-row sample. Do not train
# an independent detector for every fine-grained category: many are too small.
CATEGORY_GROUPS = {
    "vehicles": "vehicles",
    "photography": "physical_goods",
    "gaming": "physical_goods",
    "tv_video": "physical_goods",
    "audio": "physical_goods",
    "headphones": "physical_goods",
    "computer_components": "physical_goods",
    "computers": "physical_goods",
    "office_electronics": "physical_goods",
    "printing_supplies": "physical_goods",
    "printing_components": "physical_goods",
    "computer_services": "services_and_digital",
    "software_services": "services_and_digital",
    "software_digital": "services_and_digital",
    "printing_services": "services_and_digital",
    "other": "other",
}

SERVICE_CATEGORIES = {
    "computer_services",
    "software_services",
    "printing_services",
}

PHYSICAL_GOODS_CATEGORIES = {
    "vehicles",
    "photography",
    "gaming",
    "tv_video",
    "audio",
    "headphones",
    "computer_components",
    "computers",
    "office_electronics",
    "printing_supplies",
    "printing_components",
    "software_digital",
}

# Mapping inferred from collected Kufar examples; these are not claimed to be
# official platform taxonomy labels.
KUFAR_CATEGORY_MAP = {
    "5070": ("photography", 0.85, "observed_kufar_category_5070"),
    "5040": ("gaming", 0.95, "observed_kufar_category_5040"),
    "5060": ("tv_video", 0.85, "observed_kufar_category_5060"),
    "5020": ("audio", 0.85, "observed_kufar_category_5020"),
    "5100": ("headphones", 0.90, "observed_kufar_category_5100"),
}

ONLINER_RULES = [
    (
        "software_services", 0.90, "software_development_or_business_system",
        re.compile(
            r"разработк|интеграц|систем[аы]\s+управлен|договор[ыов]|\bdms\b|\betl\b|\bnlp\b|"
            r"ai[- ]?ассистент|helpdesk|hr[- ]?портал|компьютерное зрение|электронн(ого|ое) подпис|"
            r"установк.{0,80}(бухгалтерск|вводдпу|эцп|авест|сертификат)", re.I,
        ),
    ),
    (
        "printing_services", 0.90, "printer_or_cartridge_service",
        re.compile(
            r"(ремонт|заправк|восстановлен|замен[аы]).{0,100}(картридж|принтер|мфу|ксерокс|сканер|фьюзер|печк)|"
            r"(картридж|принтер|мфу|ксерокс|сканер|фьюзер|печк).{0,100}(ремонт|заправк|восстановлен|замен[аы])",
            re.I,
        ),
    ),
    (
        "computer_services", 0.88, "computer_installation_repair_or_maintenance",
        re.compile(
            r"установк|переустановк|диагностик|чистк.{0,40}(ноутбук|компьютер|пк|mac)|"
            r"ремонт.{0,80}(компьютер|ноутбук|пк|блок[а-я ]*питан|жестк|hdd|ssd|битмайн|bitmain|bitmainer)|"
            r"(компьютер|ноутбук|пк).{0,80}(ремонт|обслуживан|настройк|помощь)|"
            r"обслуживан.{0,80}(компьютер|офисн)|настройк.{0,80}(wi[- ]?fi|роутер|компьютер|пк)|"
            r"замен[аы].{0,50}(матриц|термопаст|экрана)|компьютерная помощь|"
            r"копировани.{0,50}(дискеты|файлов)|лечение.{0,50}(диск|hdd|ssd)|выезд по|"
            r"(bitmain|bitmainer|битмайн|майнер).{0,100}(ремонт|замен|обслужив)|"
            r"(ремонт|замен|обслужив).{0,100}(bitmain|bitmainer|битмайн|майнер)",
            re.I,
        ),
    ),
    (
        "printing_components", 0.88, "printer_component_or_replacement_part",
        re.compile(
            r"стекло.{0,30}(мфу|ксерокс|сканер)|плат[аы].{0,40}(форматирован|принтер|wi[- ]?fi)|"
            r"термопленк|фьюзер|блок.{0,20}печк|запчаст[ьи].{0,30}(принтер|мфу)", re.I,
        ),
    ),
    (
        "printing_supplies", 0.86, "printer_consumables",
        re.compile(
            r"картридж|тонер|расходник|драм[- ]?картридж|пакет[ыа] для картридж|"
            r"чернил[ао]|красящ[аяего]+ лент", re.I,
        ),
    ),
    (
        "software_digital", 0.88, "software_license_subscription_or_account",
        re.compile(
            r"disney\s*\+|disney\s*plus|semrush|360\s*total\s*security|"
            r"ключ\s+(активац|продукт)|premium\s+аккаунт|подписк[аи]|аккаунт", re.I,
        ),
    ),
    (
        "computers", 0.84, "computer_device_or_buyback_title",
        re.compile(
            r"^(?:б/у\s+)?(?:ноутбук|ноут\b|laptop|macbook|mac mini|игровой пк|"
            r"системн(ый|ого) блок|персональн(ый|ого) компьютер)|"
            r"^(?:срочный\s+)?выкуп.{0,40}(ноутбук|нетбук|системн)|"
            r"^(?:продам|куплю).{0,40}(компьютер|ноутбук|пк)", re.I,
        ),
    ),
    (
        "gaming", 0.84, "gaming_device_or_game",
        re.compile(r"playstation|\bps[245]\b|xbox|steam\s*deck|nintendo|геймпад|игр[аы]|fmc[b]?", re.I),
    ),
    (
        "headphones", 0.86, "headphones_or_headset",
        re.compile(r"наушник|гарнитур", re.I),
    ),
    (
        "photography", 0.84, "camera_or_photography_equipment",
        re.compile(r"фотоаппарат|фотокамер|объектив|фотоувеличител|camera|\bcanon\b|\bnikon\b", re.I),
    ),
    (
        "tv_video", 0.82, "tv_or_video_equipment",
        re.compile(r"телевизор|\btv\b|тюнер|проектор|видеокамер|видеорегистратор", re.I),
    ),
    (
        "audio", 0.82, "audio_equipment",
        re.compile(r"акустик|колонк|усилител|динамик|саундбар|bluetooth[- ]?колон", re.I),
    ),
    (
        "computers", 0.84, "computer_device_title",
        re.compile(r"^(?:игровой пк|ноутбук|ноут\b|laptop|macbook|mac mini|пк\b)", re.I),
    ),
    (
        "computer_components", 0.82, "computer_component_or_peripheral",
        re.compile(
            r"оперативн(ая|ой) память|\bddr[345]\b|\bssd\b|\bhdd\b|видеокарт|процессор|"
            r"материнск[аяой] плат|разъем со шнуром|штекер|шнур питания|кабел[ьи]|креп[её]ж|"
            r"термопаст[аы]|кулер|адаптер|блок[а-я ]+питан", re.I,
        ),
    ),
    (
        "office_electronics", 0.78, "office_or_calculating_device",
        re.compile(r"калькулятор|детектор валют|счетчик банкнот|сч[её]тчик банкнот", re.I),
    ),
]

BUY_INTENT_RE = re.compile(
    r"\b(куплю|купим|ищу|приобрету|приобретём|выкуп(?:лю|им|аем|ает|ают)?|скупаем)\b",
    re.I,
)
SELL_INTENT_RE = re.compile(
    r"\b(продам|продаю|продаём|продаем|продажа|продаётся|продается|отдам|реализую)\b",
    re.I,
)
SERVICE_INTENT_RE = re.compile(
    r"установк|переустановк|диагностик|ремонт|обслуживан|настройк|заправк|"
    r"замен[аы].{0,40}(матриц|экрана|термопаст|блок[а-я ]*питан)|"
    r"могу\s+(записать|прошить|установить)|записать.{0,40}(fmcb|ps[24])|прошивк|прошить|"
    r"выкуп.{0,40}(ноутбук|нетбук|компьютер|системн)|выкуп(лю|им)",
    re.I,
)


def anomaly_group_for_category(category: str, listing_intent: str = "unknown") -> str:
    """Return a broad group with enough observations for a group-level detector."""
    if listing_intent == "service":
        return "services_and_digital"
    return CATEGORY_GROUPS.get(category, "other")


def _intent(text: str, category: str, title: str = "") -> dict[str, Any]:
    if BUY_INTENT_RE.search(text):
        return {"listing_intent": "buy", "listing_intent_source": "text_rules", "listing_intent_confidence": 0.92, "listing_intent_rule": "explicit_buy_or_buyback"}
    # A service must be offered by the seller, not merely mentioned as part of
    # the product's history, configuration or description. Therefore free-text
    # service keywords are checked in the title only. Explicit service
    # categories remain authoritative.
    if category in SERVICE_CATEGORIES or SERVICE_INTENT_RE.search(title):
        return {"listing_intent": "service", "listing_intent_source": "category_or_title_rules", "listing_intent_confidence": 0.86, "listing_intent_rule": "service_category_or_title_action"}
    if SELL_INTENT_RE.search(text):
        return {"listing_intent": "sell", "listing_intent_source": "text_rules", "listing_intent_confidence": 0.90, "listing_intent_rule": "explicit_sell"}
    if category in PHYSICAL_GOODS_CATEGORIES:
        return {"listing_intent": "sell", "listing_intent_source": "marketplace_default", "listing_intent_confidence": 0.60, "listing_intent_rule": "classified_product_offer_default"}
    return {"listing_intent": "unknown", "listing_intent_source": "fallback", "listing_intent_confidence": 0.35, "listing_intent_rule": "no_intent_signal"}


def _result(category: str, source: str, confidence: float, rule: str, text: str, title: str = "") -> dict[str, Any]:
    intent = _intent(text, category, title)
    group = anomaly_group_for_category(category, intent["listing_intent"])
    return {
        "normalized_category": category,
        "category_label": CATEGORY_LABELS.get(category, CATEGORY_LABELS["other"]),
        "category_source": source,
        "category_confidence": round(float(confidence), 2),
        "category_rule": rule,
        "listing_intent": intent["listing_intent"],
        "listing_intent_source": intent["listing_intent_source"],
        "listing_intent_confidence": intent["listing_intent_confidence"],
        "listing_intent_rule": intent["listing_intent_rule"],
        "anomaly_group": group,
    }


def classify_listing_category(
    platform: str,
    title: str = "",
    description: str = "",
    raw_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return normalized category, commercial intent and anomaly group."""
    metadata = raw_metadata if isinstance(raw_metadata, dict) else {}
    platform = str(platform or "").lower()
    title = str(title or "")
    description = str(description or "")
    text = f"{title}\n{description}"

    if platform == "av_by":
        vehicle_type = str(metadata.get("vehicle_type", "cars")).lower()
        if vehicle_type in {"cars", "moto", "truck"}:
            return _result("vehicles", "platform_metadata", 0.99, f"av_by_vehicle_type:{vehicle_type}", text, title)

    if platform == "kufar":
        category_id = str(metadata.get("category_id", ""))
        mapped = KUFAR_CATEGORY_MAP.get(category_id)
        if mapped:
            category, confidence, rule = mapped
            return _result(category, "observed_platform_category_mapping", confidence, rule, text, title)

    if platform == "onliner":
        for category, confidence, rule, pattern in ONLINER_RULES:
            candidate_text = title if rule in {"computer_device_or_buyback_title", "computer_device_title"} else text
            if pattern.search(candidate_text):
                return _result(category, "text_rules", confidence, rule, text, title)

    return _result("other", "fallback", 0.35, "no_matching_category_rule", text, title)
