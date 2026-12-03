from .models import PlannerCard

def open_tasks(site=None):
    qs = PlannerCard.objects.filter(archived=False).exclude(progress="completed")
    if site is not None:
        qs = qs.filter(board__site=site)
    return qs.count()
