from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema, OpenApiResponse
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError

from core.api_v2.exceptions import V2APIView
from core.api_v2.serializers import FiniteFloatField
from core.models import Projects, ProjectReading, Sessions


class ProjectReadingSerializer(serializers.ModelSerializer):
    session_id = serializers.IntegerField(allow_null=True, read_only=True)

    class Meta:
        model = ProjectReading
        fields = ('id', 'recorded_at', 'value', 'note', 'session_id')


class ProjectReadingRequestSerializer(serializers.Serializer):
    value = FiniteFloatField()
    recorded_at = serializers.DateTimeField(required=False)
    note = serializers.CharField(required=False, allow_blank=True)
    session_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)


class ProjectReadingQuerySerializer(serializers.Serializer):
    limit = serializers.IntegerField(required=False, default=100, min_value=1, max_value=1000)
    offset = serializers.IntegerField(required=False, default=0, min_value=0)


class ProjectReadingListSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    total = serializers.IntegerField()
    readings = ProjectReadingSerializer(many=True)


def _project(request, project_id):
    return get_object_or_404(Projects, user=request.user, pk=project_id)


def _data(request, project, partial=False):
    serializer = ProjectReadingRequestSerializer(data=request.data, partial=partial)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    if data.get('session_id') is not None and not Sessions.objects.filter(pk=data['session_id'], user=request.user, project=project).exists():
        raise ValidationError({'session_id': ['Session must belong to this project.']})
    return data


class ProjectReadingsView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id='projects_readings_list', parameters=[ProjectReadingQuerySerializer], responses=ProjectReadingListSerializer)
    def get(self, request, project_id):
        project = _project(request, project_id)
        query = ProjectReadingQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        rows = project.readings.all()
        total = rows.count()
        offset, limit = query.validated_data['offset'], query.validated_data['limit']
        page = list(rows[offset:offset + limit])
        return Response({'count': len(page), 'total': total, 'readings': ProjectReadingSerializer(page, many=True).data})

    @extend_schema(operation_id='projects_readings_create', request=ProjectReadingRequestSerializer, responses={201: ProjectReadingSerializer})
    def post(self, request, project_id):
        project = _project(request, project_id)
        if not project.metric_name:
            raise ValidationError({'metric': ['Configure a metric first.']})
        reading = ProjectReading.objects.create(project=project, **_data(request, project))
        return Response(ProjectReadingSerializer(reading).data, status=status.HTTP_201_CREATED)


class ProjectReadingDetailView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id='projects_readings_partial_update', request=ProjectReadingRequestSerializer(partial=True), responses=ProjectReadingSerializer)
    def patch(self, request, project_id, reading_id):
        project = _project(request, project_id)
        reading = get_object_or_404(ProjectReading, project=project, pk=reading_id)
        for key, value in _data(request, project, partial=True).items():
            setattr(reading, key, value)
        reading.save()
        return Response(ProjectReadingSerializer(reading).data)

    @extend_schema(operation_id='projects_readings_destroy', request=None, responses={204: OpenApiResponse(description='Reading deleted.')})
    def delete(self, request, project_id, reading_id):
        project = _project(request, project_id)
        get_object_or_404(ProjectReading, project=project, pk=reading_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
