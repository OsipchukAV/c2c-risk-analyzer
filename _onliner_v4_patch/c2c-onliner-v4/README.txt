C2C Onliner Scraper v4
======================

WHAT THIS PATCH CHANGES
-----------------------
- Onliner follows actual pagination links from the HTML instead of blindly
  requesting start=0,50,100,... up to the safety limit.
- If pagination links are unavailable, it falls back to +50 and stops if the
  exact ordered topic-ID sequence is repeated.
- Database duplicates and repeated IDs encountered during the same scraping run
  are counted separately.
- Each page records requested/final URL, HTTP status, offset, row count, unique
  IDs, newly saved IDs, duplicates, first/last IDs, page fingerprint, and the
  pagination offsets exposed by the page.
- The dashboard task card gets expandable per-page diagnostics.
- The scraper safety cap is raised to 100 pages only for fallback cases; normal
  runs stop at the actual last page advertised by Onliner.

NOT CHANGED
-----------
- Kufar and av.by scraper implementations are untouched.
- Existing listings and risk assessments are not deleted or modified.
- No database migrations.

INSTALL
-------
1. Wait until all scraping and analysis tasks finish.
2. Stop Django and Celery with Ctrl+C. Keep Docker and Ollama running.
3. Copy this ZIP to W:\c2c-risk-analyzer-audited.
4. Extract to W:\c2c-risk-analyzer-audited\_onliner_v4_patch.
5. From project root run:

   powershell -ExecutionPolicy Bypass -File .\_onliner_v4_patch\c2c-onliner-v4\apply_onliner_v4_patch.ps1 -ProjectRoot $PWD

6. Check:

   .\.venv\Scripts\python.exe -m compileall apps\scraper
   .\.venv\Scripts\python.exe manage.py check
   .\.venv\Scripts\python.exe manage.py test apps.scraper.test_onliner_v4

7. Start Django and Celery, hard-refresh the browser with Ctrl+F5.
8. Test Onliner alone with a small limit such as 20 or 50. Inspect the new
   expandable 'Диагностика Onliner' section for offsets and page fingerprints.

ROLLBACK
--------
Stop Django and Celery, then restore the four replaced files from the timestamped
_onliner_v4_backup_... folder.
