from django.urls import path
from . import views

urlpatterns = [
    path("api/automation/rules", views.rules),
    path("api/automation/rules/<int:pk>", views.rule_detail),
    path("api/automation/trigger", views.simulate_or_trigger),
    path("api/automation/logs", views.execution_logs),
    path("api/automation/schedules", views.schedules),
    path("api/automation/schedules/run-due", views.run_schedules_now),
    path("api/automation/webhooks", views.webhooks),
    path("api/automation/webhooks/deliveries", views.webhook_deliveries),
    path("api/automation/webhooks/deliveries/<int:pk>/retry", views.retry_webhook_delivery),
]
