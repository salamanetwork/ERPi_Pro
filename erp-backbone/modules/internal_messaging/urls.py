from django.urls import path
from . import views

urlpatterns = [
    path("api/internal-messaging", views.index),
    path("api/internal-messaging/upload", views.upload_attachment),
    path("api/internal-messaging/bulk", views.bulk_action),
    path("api/internal-messaging/read-all", views.mark_all_read),
    path("api/internal-messaging/<int:msg_id>", views.detail),
    path("api/internal-messaging/<int:msg_id>/read", views.mark_read),
    path("api/internal-messaging/<int:msg_id>/attachment/<int:att_index>", views.download_attachment),
]
