from django.apps import AppConfig, apps


class PlannerConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "planner"

    def ready(self):
        from django.db.models.signals import post_save

        def on_project_saved(sender, instance, **kwargs):
            from planner.sync import ensure_project_board
            ensure_project_board(instance)

        def on_project_member_saved(sender, instance, **kwargs):
            from planner.sync import ensure_project_board
            ensure_project_board(instance.project)

        def on_project_task_saved(sender, instance, **kwargs):
            if getattr(instance, "_skip_planner_sync", False):
                return
            from planner.sync import sync_project_task_to_card
            sync_project_task_to_card(instance)

        def on_planner_card_saved(sender, instance, **kwargs):
            if getattr(instance, "_skip_project_sync", False):
                return
            from planner.sync import sync_card_back_to_project
            sync_card_back_to_project(instance)

        if apps.is_installed("projects"):
            post_save.connect(on_project_saved, sender="projects.Project", dispatch_uid="planner_sync_project")
            post_save.connect(on_project_member_saved, sender="projects.Membership", dispatch_uid="planner_sync_project_member")
            post_save.connect(on_project_task_saved, sender="projects.Task", dispatch_uid="planner_sync_project_task")

        post_save.connect(on_planner_card_saved, sender="planner.PlannerCard", dispatch_uid="planner_sync_card_back")
