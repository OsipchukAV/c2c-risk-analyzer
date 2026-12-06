Kufar category selection fix v2 - Windows PowerShell 5.1 encoding fix

The installer is saved as UTF-8 with BOM so Windows PowerShell 5.1 reads
Cyrillic text correctly.

From the project root, run:

  Expand-Archive .\c2c-kufar-category-fix-v2-fixed.zip -DestinationPath .\_kufar_category_fix_v2_fixed -Force
  powershell -ExecutionPolicy Bypass -File .\_kufar_category_fix_v2_fixed\c2c-kufar-category-fix-v2\apply_kufar_category_fix.ps1 -ProjectRoot $PWD

Then run:
  .\.venv\Scripts\python.exe manage.py check
  .\.venv\Scripts\python.exe manage.py test apps.scraper.test_kufar_v3
