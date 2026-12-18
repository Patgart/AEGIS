from django.urls import path
from drf_spectacular.views import SpectacularAPIView
from probeproj.probeapp.views import PingView
urlpatterns = [path("api/v1/ping", PingView.as_view()), path("api/schema", SpectacularAPIView.as_view())]
