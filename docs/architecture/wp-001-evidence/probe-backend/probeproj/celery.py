import os
from celery import Celery
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "probeproj.settings")
app = Celery("probeproj")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
