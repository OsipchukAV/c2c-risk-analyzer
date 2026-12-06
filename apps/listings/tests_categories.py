from django.test import SimpleTestCase

from apps.listings.category_classifier import classify_listing_category


class ListingCategoryClassifierTests(SimpleTestCase):
    def test_av_by_car_uses_platform_metadata(self):
        result = classify_listing_category("av_by", "BMW 5 серия", "", {"vehicle_type": "cars"})
        self.assertEqual(result["normalized_category"], "vehicles")
        self.assertEqual(result["category_source"], "platform_metadata")
        self.assertEqual(result["anomaly_group"], "vehicles")

    def test_kufar_game_category_uses_observed_mapping(self):
        result = classify_listing_category("kufar", "Sony PS4", "", {"category_id": "5040"})
        self.assertEqual(result["normalized_category"], "gaming")
        self.assertEqual(result["category_source"], "observed_platform_category_mapping")
        self.assertEqual(result["anomaly_group"], "physical_goods")

    def test_onliner_computer_installation_is_service(self):
        result = classify_listing_category(
            "onliner", "Установка Windows 11", "Установка и настройка ОС", {"forum_id": 1178}
        )
        self.assertEqual(result["normalized_category"], "computer_services")
        self.assertEqual(result["listing_intent"], "service")
        self.assertEqual(result["anomaly_group"], "services_and_digital")

    def test_onliner_software_development_is_software_service(self):
        result = classify_listing_category(
            "onliner", "Разработка системы управления документами DMS", "Версии, поиск, архив", {"forum_id": 1178}
        )
        self.assertEqual(result["normalized_category"], "software_services")
        self.assertEqual(result["listing_intent"], "service")

    def test_onliner_cartridges_are_printing_supplies_and_buy_intent(self):
        result = classify_listing_category(
            "onliner", "Куплю новые оригинальные картриджи HP", "Картриджи для принтера", {"forum_id": 1178}
        )
        self.assertEqual(result["normalized_category"], "printing_supplies")
        self.assertEqual(result["listing_intent"], "buy")
        self.assertEqual(result["anomaly_group"], "physical_goods")

    def test_windows_installation_with_license_word_is_computer_service(self):
        result = classify_listing_category(
            "onliner",
            "Установка Windows 11/10/8.1/7/XP/Server,macOS-Лицензия",
            "Установка WINDOWS на компьютер, ноутбук. Чистка от пыли.",
            {"forum_id": 1178},
        )
        self.assertEqual(result["normalized_category"], "computer_services")

    def test_gaming_pc_is_not_misclassified_by_component_specs(self):
        result = classify_listing_category(
            "onliner", "Игровой ПК", "SSD Samsung, оперативная память DDR5, процессор Intel Core", {"forum_id": 1178}
        )
        self.assertEqual(result["normalized_category"], "computers")

    def test_unknown_listing_falls_back_to_other(self):
        result = classify_listing_category("onliner", "Неизвестный товар", "", {"forum_id": 1178})
        self.assertEqual(result["normalized_category"], "other")
        self.assertEqual(result["category_source"], "fallback")
        self.assertEqual(result["listing_intent"], "unknown")

    def test_bitmainer_repair_is_computer_service_not_component(self):
        result = classify_listing_category(
            "onliner", "Bitmainer, блоки питания разъемы - замена, ремонт", "Bitmainer блоки питания", {"forum_id": 1178}
        )
        self.assertEqual(result["normalized_category"], "computer_services")
        self.assertEqual(result["listing_intent"], "service")

    def test_computer_buyback_is_computers_category_with_buy_intent(self):
        result = classify_listing_category(
            "onliner", "Срочный выкуп ноутбуков/нетбуков/системных блоков", "Куплю у Вас ноутбук", {"forum_id": 1178}
        )
        self.assertEqual(result["normalized_category"], "computers")
        self.assertEqual(result["listing_intent"], "buy")

    def test_printer_glass_is_component_not_consumable(self):
        result = classify_listing_category(
            "onliner", "Стекло к МФУ, ксероксу, сканеру", "", {"forum_id": 1178}
        )
        self.assertEqual(result["normalized_category"], "printing_components")

    def test_fmcb_recording_is_gaming_category_but_service_intent(self):
        result = classify_listing_category(
            "kufar", "Могу записать FMCB для PS2", "", {"category_id": "5040"}
        )
        self.assertEqual(result["normalized_category"], "gaming")
        self.assertEqual(result["listing_intent"], "service")
        self.assertEqual(result["anomaly_group"], "services_and_digital")


    def test_vehicle_maintenance_in_description_is_not_a_service_offer(self):
        result = classify_listing_category(
            "av_by",
            "Volkswagen Atlas I · 2-й Рестайлинг, 7 мест",
            "Установлены новый аккумулятор и свечи зажигания, заменены масло и фильтры. Автомобиль прошел обслуживание.",
            {"vehicle_type": "cars"},
        )
        self.assertEqual(result["normalized_category"], "vehicles")
        self.assertEqual(result["listing_intent"], "sell")
        self.assertEqual(result["anomaly_group"], "vehicles")

    def test_already_flashed_console_in_description_is_still_a_product_offer(self):
        result = classify_listing_category(
            "kufar",
            "Прошитая Sony PS4 Slim + 25 игр (GoldHEN v2)",
            "Установлена прошивка GoldHEN. На приставке уже установлено 25 игр.",
            {"category_id": "5040"},
        )
        self.assertEqual(result["normalized_category"], "gaming")
        self.assertEqual(result["listing_intent"], "sell")
        self.assertEqual(result["anomaly_group"], "physical_goods")

    def test_regular_product_offer_defaults_to_sell_with_low_confidence(self):
        result = classify_listing_category("kufar", "Sony PlayStation 4", "Хорошее состояние", {"category_id": "5040"})
        self.assertEqual(result["listing_intent"], "sell")
        self.assertEqual(result["listing_intent_source"], "marketplace_default")
        self.assertLess(result["listing_intent_confidence"], 0.7)

    def test_audio_and_headphones_remain_physical_goods(self):
        audio = classify_listing_category("kufar", "Колонка Bluetooth", "", {"category_id": "5020"})
        headphones = classify_listing_category("kufar", "Наушники", "", {"category_id": "5100"})
        self.assertEqual(audio["anomaly_group"], "physical_goods")
        self.assertEqual(headphones["anomaly_group"], "physical_goods")
