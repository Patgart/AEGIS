import time
from django.db import models
from celery import shared_task
from django.db import transaction
from .models import ProbeJob
@shared_task(bind=True)
def run_job(self, key, sleep=0):
    with transaction.atomic():
        job = ProbeJob.objects.select_for_update().get(key=key)
        if job.state == "done":
            return "already-done"  # idempotent redelivery
        job.attempts += 1; job.state = "running"; job.save()
    time.sleep(sleep)
    ProbeJob.objects.filter(key=key).update(state="done")
    return "done"

@shared_task
def tick():
    """Beat probe: proves a scheduled message is published and consumed."""
    ProbeJob.objects.get_or_create(key="beat-tick")
    ProbeJob.objects.filter(key="beat-tick").update(attempts=models.F("attempts") + 1, state="done")
    return "tick"
