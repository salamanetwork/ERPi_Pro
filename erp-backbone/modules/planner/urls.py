from django.urls import path
from . import views

urlpatterns = [
    path("api/planner/bootstrap", views.bootstrap),
    path("api/planner/sections", views.sections),
    path("api/planner/sections/<int:pk>", views.section_detail),
    path("api/planner/boards", views.boards),
    path("api/planner/boards/<int:pk>", views.board_detail),
    path("api/planner/boards/<int:pk>/members", views.board_members),
    path("api/planner/boards/<int:pk>/buckets", views.buckets),
    path("api/planner/buckets/<int:pk>", views.bucket_detail),
    path("api/planner/boards/<int:pk>/cards", views.cards),
    path("api/planner/cards/<int:pk>", views.card_detail),
    path("api/planner/cards/<int:pk>/<slug:operation>", views.card_action),
    path("api/planner/boards/<int:pk>/export", views.export_board),
    path("api/planner/import", views.import_board),
    path("api/planner/groups", views.work_groups),
    path("api/planner/groups/<int:pk>", views.work_group_detail),
    path("api/planner/groups/<int:pk>/members", views.work_group_members),
    path("api/planner/groups/<int:pk>/messages", views.work_group_messages),
    path("api/planner/sync-projects", views.sync_projects_endpoint),
]
