from django.contrib import admin
from django.urls import include, path
from rest_framework.routers import DefaultRouter
from apps.ml_analyzer.views import ListingViewSet, health, statistics, analyze_batch, analyze_task_status, dashboard
from apps.listings.views import proxy_image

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
    path("api/", include(router.urls)),
]
