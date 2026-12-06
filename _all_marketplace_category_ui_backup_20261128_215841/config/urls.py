from django.contrib import admin
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.ml_analyzer.views import (
    ListingViewSet,
    analyze_batch,
    analyze_task_status,
    dashboard,
    health,
    statistics,
)
from apps.scraper.views import start_scraping, scrape_task_status, stop_scrape_task
from apps.listings.views import proxy_image
from apps.listings.maintenance_views import database_status, clear_database

router = DefaultRouter()
router.register("listings", ListingViewSet, basename="listing")

urlpatterns = [
    path("", dashboard, name="dashboard"),
    path("admin/", admin.site.urls),
    path("proxy-image/", proxy_image, name="proxy-image"),
    path("api/health/", health, name="health"),
    path("api/stats/", statistics, name="statistics"),
    path("api/analyze/", analyze_batch, name="analyze-batch"),
    path("api/analyze/tasks/<str:task_id>/", analyze_task_status, name="analyze-task-status"),
    path("api/scrape/", start_scraping, name="scrape-start"),
    path("api/scrape/tasks/<str:task_id>/", scrape_task_status, name="scrape-task-status"),
    path("api/scrape/tasks/<str:task_id>/stop/", stop_scrape_task, name="scrape-task-stop"),
    path("api/database/", database_status, name="database-status"),
    path("api/database/clear/", clear_database, name="database-clear"),
    path("api/", include(router.urls)),
]
