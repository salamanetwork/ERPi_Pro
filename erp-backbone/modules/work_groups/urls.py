from django.urls import path
from . import views

urlpatterns = [
    path("api/work-groups", views.index),
    path("api/work-groups/<int:pk>", views.detail),
    path("api/work-groups/<int:pk>/members", views.members),
    path("api/work-groups/<int:pk>/messages", views.messages),
]
