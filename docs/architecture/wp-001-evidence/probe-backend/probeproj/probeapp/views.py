from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema
class PingSerializer(serializers.Serializer):
    status = serializers.CharField()
class PingView(APIView):
    @extend_schema(responses=PingSerializer)
    def get(self, request):
        return Response(PingSerializer({"status": "ok"}).data)
