from django.urls import path

from core.spa import spa

urlpatterns = [
    path("", spa, name="insights"),
    path("<uuid:chat_id>/", spa, name="insights_detail"),
]
