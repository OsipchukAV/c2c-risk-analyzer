C2C Kufar scraper fix v1

This patch fixes Kufar scraping only. It also updates the scraper task's progress fields and the dashboard's textual labels for the new Kufar end reasons.

Root cause addressed:
- The Kufar rendered-paginated API uses the `cat` query parameter for category filtering. The previous project code sent the selected category ID as `prn`.
- The previous code stopped after 3 pages with zero new listings. That incorrectly treated duplicate-only pages as the end of the feed. A page may contain only already-stored items while a later page still contains new IDs.

Changes:
- Send category as `cat=<category_id>`. Category ID 0 means no category filter and is omitted from the request.
- Continue cursor pagination through pages with only existing listings; stop only at target, no ads, no next cursor, repeated cursor, user stop, or the 25-page safety limit.
- Report pages, raw rows, DB duplicates, repeats within the current run, company ads skipped, invalid rows, new listings without price, cursor availability, and page diagnostics.
- Add 6 focused tests for category query parameter and pagination/duplicate accounting.

Install:
1. Stop Django and Celery with Ctrl+C. Leave Docker and Ollama running.
2. Copy this ZIP into W:\c2c-risk-analyzer-audited.
3. Extract to _kufar_fix_patch.
4. Run:
   powershell -ExecutionPolicy Bypass -File .\_kufar_fix_patch\c2c-kufar-fix-v1\apply_kufar_fix.ps1 -ProjectRoot $PWD
5. Run:
   .\.venv\Scripts\python.exe -m compileall apps\scraper
   .\.venv\Scripts\python.exe manage.py check
   .\.venv\Scripts\python.exe manage.py test apps.scraper.test_kufar_v3
6. Restart Django and Celery.

No migrations. No data deletion. Existing listings and risk assessments remain unchanged. The installer creates a timestamped backup of every replaced file.
