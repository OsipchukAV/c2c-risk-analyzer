C2C Kufar API category fix v1

What this patch fixes
- Uses the Kufar search API parameter `cat` for category filters.
- Uses category 0 as the default unfiltered search (no `cat` or `prn` parameter).
- Removes the previous guessed 5000/5010/5030... group IDs from the dropdown.
- Offers only currently verified leaf IDs in the dropdown: 16020 (desktop PCs), 16030 (monitors), 16040 (laptops).
- Reports an empty filtered category explicitly instead of labelling it as the normal end of the feed.
- Does not change av.by or Onliner scraper code.

Install
1. Stop Django and Celery with Ctrl+C. Keep Docker and Ollama running.
2. Put this ZIP in W:\c2c-risk-analyzer-audited.
3. Extract to _kufar_api_fix.
4. From PowerShell in the project root run:

   powershell -ExecutionPolicy Bypass -File .\_kufar_api_fix\c2c-kufar-api-fix-v1\apply_kufar_api_fix.ps1 -ProjectRoot $PWD

5. Run:
   .\.venv\Scripts\python.exe -m compileall apps\scraper
   .\.venv\Scripts\python.exe manage.py check
   .\.venv\Scripts\python.exe manage.py test apps.scraper.test_scraper_rebuild
6. Restart Django and Celery.
7. Test Kufar only, limit 10, with "All categories" selected. Expected request URL has neither `prn` nor `cat`.

The installer backs up only the five changed files and writes a manifest. Use rollback_kufar_api_fix.ps1 with the printed backup path to restore that exact backup. The backup is retained.
No database migrations, no database deletion, and no existing records or risk assessments are changed.
