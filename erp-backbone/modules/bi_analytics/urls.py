from django.urls import path
from . import views

urlpatterns = [
    path("api/bi/executive-summary", views.executive_summary),
    path("api/bi/cashflow-forecast", views.cashflow_forecast),
    path("api/bi/site-comparison", views.site_comparison),
    path("api/bi/snapshots", views.create_snapshot),
    path("api/bi/thresholds", views.thresholds),
    path("api/bi/export.csv", views.export_summary_csv),
]
