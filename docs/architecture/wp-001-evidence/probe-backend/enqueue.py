import sys, django; django.setup()
from probeproj.probeapp.models import ProbeJob
from probeproj.probeapp.tasks import run_job
prefix, n, sleep = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])
for i in range(n):
    k=f"{prefix}-{i}"; ProbeJob.objects.get_or_create(key=k); run_job.delay(k, sleep)
print("enqueued", n)
