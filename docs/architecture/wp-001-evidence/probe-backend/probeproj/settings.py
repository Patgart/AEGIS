# DISPOSABLE WP-001 DISCOVERY PROBE - not product code. Synthetic values only.
import os
SECRET_KEY = os.environ["PROBE_SECRET_KEY"]
DEBUG = False
ALLOWED_HOSTS = ["*"]
INSTALLED_APPS = ["django.contrib.contenttypes", "django.contrib.auth", "rest_framework", "drf_spectacular", "probeproj.probeapp"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "django.middleware.common.CommonMiddleware"]
ROOT_URLCONF = "probeproj.urls"
DATABASES = {"default": {"ENGINE": "django.db.backends.postgresql", "HOST": os.environ["PGHOST"], "NAME": "probe", "USER": "probe", "PASSWORD": os.environ["PGPASSWORD"], "CONN_MAX_AGE": 0}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
REST_FRAMEWORK = {"DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema", "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"]}
SPECTACULAR_SETTINGS = {"TITLE": "probe", "VERSION": "0.0.0-probe"}
CELERY_BROKER_URL = os.environ.get("BROKER_URL", "redis://broker:6379/0")
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_BROKER_TRANSPORT_OPTIONS = {"visibility_timeout": int(os.environ.get("VIS_TIMEOUT", "3600"))}
CELERY_TASK_IGNORE_RESULT = True
TIME_ZONE = "UTC"  # log timestamps in UTC (Django's default is America/Chicago)
CELERY_TIMEZONE = "UTC"
if os.environ.get("PROBE_BEAT") == "1":
    CELERY_BEAT_SCHEDULE = {"probe-tick": {"task": "probeproj.probeapp.tasks.tick", "schedule": 5.0}}
