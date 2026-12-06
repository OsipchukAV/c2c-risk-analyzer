C2C Universal Marketplace Category UI v2

This version fixes the earlier installer dependency bug. It DOES NOT require the Onliner category dropdown to already exist. It validates only the existing scraper form fields (Kufar, av.by, Onliner, scrape count and launch button), then installs the complete dashboard template containing searchable category selectors for all three marketplaces.

It also installs the guarded database cleanup view and merges /api/database/ and /api/database/clear/ routes into the existing config/urls.py without replacing other routes.

Install
1. Stop Django (Ctrl+C). Celery may also be stopped for a clean UI update. Keep Docker and Ollama running.
2. Extract this ZIP in the project root to _all_marketplace_categories_v2.
3. Run in PowerShell from the project root:
   powershell -ExecutionPolicy Bypass -File .\_all_marketplace_categories_v2\c2c-all-marketplace-category-ui-v2\apply_all_marketplace_category_ui.ps1 -ProjectRoot $PWD
4. Check: .\.venv\Scripts\python.exe manage.py check
5. Restart Django and hard-refresh the browser (Ctrl+F5). Restart Celery if you stopped it.

The installer creates a timestamped backup of every replaced file. No migrations or data deletion. Kufar/av.by/Onliner parser modules and Celery scraper tasks are not modified.
