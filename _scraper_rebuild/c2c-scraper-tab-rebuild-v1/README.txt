C2C SCRAPER TAB REBUILD V1
==========================

Purpose
-------
This is one coherent replacement of the scraping tab and its scraper task
pipeline. It replaces the sequence of overlapping one-file patches.

What is included
----------------
1. templates/dashboard.html
   - Rebuilt complete scraping tab.
   - Independent platform selection for Kufar, av.by and Onliner.
   - Searchable named category selectors with the category/section code shown.
   - New-listing limit per selected platform.
   - One task history with stop, refresh and per-page expandable diagnostics.
   - Same counters for all sources: pages, rows, valid IDs, unique IDs, DB
     duplicates, repeats during this run, invalid rows, no-price records,
     saved new records and end reason.

2. apps/scraper/services/kufar.py
   - Restores the request contract from the original project snapshot:
     rendered-paginated endpoint, lang=ru, size=42, sort=lst.d and `prn`
     for category filtering. It does NOT send the experimental `cat` parameter.
   - Default category is 5000, matching the original baseline that previously
     collected listings. Selecting ID 0 omits the category filter.
   - Cursor pagination and per-page diagnostic records.
   - Distinguishes database duplicates from repeats in the current run.
   - Does not stop merely because several pages contain only known listings.

3. apps/scraper/services/av_by.py
   - Preserves the baseline URLs and parsing selectors for cars, moto and truck.
   - Uses ?page=N pagination from the original implementation.
   - Does not stop after three pages with no new records.
   - Stops on an empty page, exact repeated page content or the safety page cap.
   - Reports page URL, status, rows, IDs, duplicates, no-price and page reason.

4. apps/scraper/services/onliner.py
   - Preserves the previously installed Onliner v4 pagination implementation,
     including real pagination links and repeat-page detection.
   - Normalizes its telemetry fields to the same contract as the other parsers.
   - Default forum ID is 286, which was observed in the user's successful
     100/100 collection. Other categories remain available in the selector.

5. apps/scraper/tasks.py, views.py and utils.py
   - One Celery orchestration layer for all three sources.
   - Per-platform results and page diagnostics are retained in task progress.
   - Cooperative stop request through Redis.
   - Partial completion is reported separately from parser failure.

6. apps/scraper/test_scraper_rebuild.py
   - Regression tests for Kufar's `prn` parameter, av.by URL structure and ID
     extraction, duplicate accounting and Onliner pagination parsing.

Important behavior
------------------
- No database migrations.
- No listing/risk-assessment deletion.
- No analysis/LLM behavior is changed.
- The installer does not change config/urls.py. The installed project already
  has /api/scrape/ routes because the scraping UI was previously running.
- Kufar and av.by request formats are taken from the base project snapshot,
  rather than trying unverified query-parameter alternatives.
- Onliner v4 is retained because it was confirmed to collect 100/100.
- The av.by result of 2/100 cannot be diagnosed from old logs because those
  versions did not report duplicates. This rebuild reports the split and
  keeps scanning through duplicate-only pages until feed end, repeated page
  content or max_pages.

Installation
------------
1. Wait until current Celery analysis/scraping tasks are finished.
2. Stop Django and the Celery worker with Ctrl+C. Docker and Ollama can stay on.
3. Extract this ZIP into a new folder in the project root, e.g. _scraper_rebuild.
4. From the project root, run:

   powershell -ExecutionPolicy Bypass -File .\_scraper_rebuild\apply_scraper_tab_rebuild.ps1 -ProjectRoot $PWD

5. Run checks:

   .\.venv\Scripts\python.exe -m compileall apps\scraper
   .\.venv\Scripts\python.exe manage.py check
   .\.venv\Scripts\python.exe manage.py test apps.scraper.test_scraper_rebuild

6. Start Django and Celery again. Refresh browser with Ctrl+F5.

Backup and rollback
-------------------
The installer backs up every file it replaces into:
_scraper_tab_rebuild_backup_YYYYMMDD_HHMMSS
It writes manifest.json with the exact replaced/created file list.

To restore the exact previous files, use the actual backup path printed by the
installer:

   powershell -ExecutionPolicy Bypass -File .\_scraper_rebuild\rollback_scraper_tab_rebuild.ps1 -ProjectRoot $PWD -BackupPath .\_scraper_tab_rebuild_backup_YYYYMMDD_HHMMSS

Rollback restores replaced files and removes only files that did not exist
before this installation. The backup folder is never deleted.

Validation limits
-----------------
Python syntax and inline JavaScript syntax are checked when the ZIP is built.
Django/Celery/Redis/selectolax are not installed in the packaging environment,
so the Django tests and manage.py check must be run in the user's project venv.
The real websites must be verified by a small test run after installation;
no external website response is fabricated or claimed as tested here.
