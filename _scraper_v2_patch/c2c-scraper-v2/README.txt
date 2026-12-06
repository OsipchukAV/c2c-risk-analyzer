C2C Risk Analyzer - Scraper v2 Patch
===================================

WHY THIS PATCH EXISTS
---------------------
The previous UI patch had two scraper issues:
1. Kufar called scraper_stop_requested()/emit_scraper_progress() without importing them.
2. Onliner selected only rows containing td.cost. Listings without a price were silently excluded.
3. The task marked any normally returned parser call as "completed", even if fewer than the requested number of new listings had been saved.

WHAT V2 CHANGES
---------------
- Fixes the missing helper imports in Kufar.
- Onliner no longer requires a price cell to treat a topic as a valid listing.
- Onliner checks up to 40 pages (50 topics per page) to move past known listings and try to reach the requested number of NEW listings.
- Onliner reports pages scanned, rows seen, topic IDs parsed, duplicates skipped, rows with invalid IDs, saved listings without price, and an end reason.
- The scraper Celery task reports platform status as completed, partial, stopped, or failed. A run that saves 48/200 is no longer labelled simply completed.
- The scraping task card in the dashboard displays the requested/saved count and available per-platform counters/reason.
- No database schema or migration changes.

IMPORTANT
---------
The previous 48 saved Onliner listings are preserved. The next run skips existing IDs and tries to collect additional unique listings.
A result below the requested amount may still be legitimate if the selected forum feed has no more eligible listings. The new counters will show whether the parser saw duplicates, no-price listings, invalid topic rows, or reached the end/safety bound.
The 40-page cap is a safety limit, not a promise that 200 new listings exist.

INSTALL ON WINDOWS
------------------
1. Let the currently running analysis of 398 listings finish. Do not interrupt it.
2. After analysis finishes, stop Django and Celery with Ctrl+C. Keep Docker and Ollama running.
3. Copy this ZIP into W:\c2c-risk-analyzer-audited.
4. Extract it into W:\c2c-risk-analyzer-audited\_scraper_v2_patch.
5. From PowerShell in the project root run:

   powershell -ExecutionPolicy Bypass -File .\_scraper_v2_patch\c2c-scraper-v2\apply_scraper_v2_patch.ps1 -ProjectRoot $PWD

6. The installer creates a timestamped _scraper_v2_backup_... folder.
7. Check the code:

   .\.venv\Scripts\python.exe -m compileall apps\scraper
   .\.venv\Scripts\python.exe manage.py check

8. Start Django and Celery again. Refresh the browser with Ctrl+F5.
9. Test Onliner alone with a modest target (e.g. 50) before requesting 200 again.

FILES REPLACED
--------------
apps/scraper/services/kufar.py
apps/scraper/services/onliner.py
apps/scraper/tasks.py
templates/dashboard.html

ROLLBACK
--------
Stop Django and Celery. Restore those four files from the timestamped _scraper_v2_backup_... folder.
No database changes are part of this patch.
