from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.api_v2.exceptions import V2APIView, _envelope
from core.api_v2.serializers import (
    LunaRecommendationsSerializer,
    LunaRefreshRequestSerializer,
    LunaRefreshResponseSerializer,
    RecommendationUsageQuerySerializer,
    RecommendationUsageSerializer,
    TimerSuggestionGroupsSerializer,
)
from core.models import RecommendationCache
from core.services import timer_suggestions
from core.services.recommendation_usage import usage_summary

from .base import CONTEXT_PARAMETER, _requested_context


def _suggestion_payload(suggestion):
    project = suggestion.get("project")
    return {
        "kind": suggestion["kind"],
        "label": suggestion.get("title", ""),
        "detail": suggestion.get("detail", ""),
        "recommendation_detail": suggestion.get("recommendation_detail", ""),
        "icon": suggestion.get("icon", ""),
        "project": (
            {"id": project.pk, "name": project.name} if project is not None else None
        ),
        "subprojects": [
            {"id": subproject.pk, "name": subproject.name}
            for subproject in suggestion.get("subprojects", [])
        ],
        "metric": suggestion.get("metric"),
        "recommendation_score": suggestion.get("recommendation_score"),
        **(
            {"no_activity": True}
            if suggestion.get("no_activity")
            else {}
        ),
    }


class TimerRecommendationsView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        parameters=[CONTEXT_PARAMETER],
        responses=TimerSuggestionGroupsSerializer,
    )
    def get(self, request):
        suggestions = timer_suggestions.build_timer_suggestions(
            request.user,
            _requested_context(request),
            timer_suggestions.evaluated_commitments(request.user),
        )
        return Response(
            {
                group: [_suggestion_payload(item) for item in suggestions[group]]
                for group in ("commitments", "habits", "recent")
            }
        )


class LunaRecommendationsView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        parameters=[CONTEXT_PARAMETER],
        responses={
            200: LunaRecommendationsSerializer,
            202: LunaRecommendationsSerializer,
        },
    )
    def get(self, request):
        result = timer_suggestions.build_luna_suggestions(
            request.user, _requested_context(request)
        )
        payload = {
            "suggestions": [
                _suggestion_payload(item) for item in result.suggestions
            ],
            "advice_status": result.advice_status,
            "stale_since": result.stale_since,
        }
        response = Response(payload)
        if result.pending:
            response.status_code = status.HTTP_202_ACCEPTED
            response["Retry-After"] = "5"
        response["Cache-Control"] = "no-store"
        return response


class LunaRecommendationsRefreshView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=LunaRefreshRequestSerializer,
        responses={200: LunaRefreshResponseSerializer},
    )
    def post(self, request):
        serializer = LunaRefreshRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = request.user.profile
        effort = serializer.validated_data.get("luna_effort")
        if effort is not None:
            if not profile.ai_features_enabled:
                return Response(
                    _envelope(
                        "permission_denied",
                        "AI features are not enabled for this account.",
                    ),
                    status=status.HTTP_403_FORBIDDEN,
                )
            profile.luna_recommendation_effort = effort
            profile.save(update_fields=["luna_recommendation_effort"])
        RecommendationCache.objects.filter(
            user=request.user, provider="luna"
        ).update(expires_at=timezone.now())
        return Response(
            {
                "refreshed": True,
                "luna_recommendation_effort": profile.luna_recommendation_effort,
            }
        )


class RecommendationUsageView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        parameters=[RecommendationUsageQuerySerializer],
        responses=RecommendationUsageSerializer,
    )
    def get(self, request):
        query = RecommendationUsageQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        summary = usage_summary(request.user, query.validated_data["days"])
        return Response(RecommendationUsageSerializer(summary).data)
