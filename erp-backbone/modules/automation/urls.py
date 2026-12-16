from django.urls import path
from . import views

urlpatterns = [
    path("api/automation/rules", views.rules),
    path("api/automation/rules/<int:pk>", views.rule_detail),
    path("api/automation/trigger", views.simulate_or_trigger),
    path("api/automation/logs", views.execution_logs),
]
