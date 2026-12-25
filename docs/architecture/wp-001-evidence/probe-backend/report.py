import sys, django; django.setup()
from django.db.models import Count
from probeproj.probeapp.models import ProbeJob
qs=ProbeJob.objects.filter(key__startswith=sys.argv[1])
print(list(qs.values("state","attempts").annotate(n=Count("id")).order_by("state","attempts")))
