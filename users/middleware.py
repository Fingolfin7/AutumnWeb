from django.utils import timezone

from core.utils import user_timezone


class UserTimezoneMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        timezone.deactivate()
        try:
            if request.user.is_authenticated:
                timezone.activate(user_timezone(request.user))
            return self.get_response(request)
        finally:
            timezone.deactivate()
