from django.conf import settings


def configured_social_providers():
    return (
        {
            "id": "google",
            "name": "Google",
            "icon": "fab fa-google",
            "enabled": settings.GOOGLE_AUTH_ENABLED,
        },
        {
            "id": "github",
            "name": "GitHub",
            "icon": "fab fa-github",
            "enabled": settings.GITHUB_AUTH_ENABLED,
        },
    )


def auth_features(request):
    """Expose deployment-level authentication features to account pages."""

    return {
        "social_auth_providers": [
            provider for provider in configured_social_providers() if provider["enabled"]
        ],
        "allow_registration": settings.ALLOW_REGISTRATION,
    }
