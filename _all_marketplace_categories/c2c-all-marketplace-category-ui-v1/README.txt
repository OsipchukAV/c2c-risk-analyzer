C2C Universal Marketplace Category Selectors

What changes
------------
Replaces the numeric Kufar category input with a searchable named dropdown;
adds a searchable av.by dropdown (cars/moto/truck, exactly matching the route
keys supported by the current AvByScraper); retains the existing searchable
Onliner forum dropdown. Every item displays its title and the exact code/ID
sent to the existing scraping API.

Kufar uses numeric `prn` category IDs. The main category IDs and many leaf IDs
are based on a public Kufar category map; the electronics/technology IDs also
match the IDs observed in this project's existing classifier and parser data.
The current official Kufar site lists the major category names, while its web
page does not expose the numeric `prn` IDs in readable page text. Verify a
specific Kufar child category in a small test before a large scrape.

av.by only exposes the three route families already supported by the project's
AvByScraper: cars, moto, truck. The option shows the route key rather than
inventing numeric IDs.

Onliner options and their numeric forum IDs are preserved from the installed
Onliner category UI v1. The scraper/API are not modified.

Install
-------
1. Stop Django (Ctrl+C). Celery can be stopped for a clean template update.
2. Extract this ZIP in the project root to `_all_marketplace_categories`.
3. Run from PowerShell in the project root:

   powershell -ExecutionPolicy Bypass -File .\_all_marketplace_categories\c2c-all-marketplace-category-ui-v1\apply_all_marketplace_category_ui.ps1 -ProjectRoot $PWD

4. Restart Django and hard-refresh the browser (Ctrl+F5).

The installer backs up templates/dashboard.html in a timestamped folder.
No database migrations, no data deletion, no parser changes.
