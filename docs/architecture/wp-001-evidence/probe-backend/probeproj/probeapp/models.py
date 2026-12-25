from django.db import models
class ProbeJob(models.Model):
    """Durable job record owned by PostgreSQL, independent of the broker."""
    key = models.CharField(max_length=64, unique=True)
    state = models.CharField(max_length=16, default="queued")
    attempts = models.PositiveIntegerField(default=0)
    updated = models.DateTimeField(auto_now=True)
