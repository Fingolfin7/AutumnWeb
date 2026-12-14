from django.contrib.auth.backends import ModelBackend
from django.contrib.auth import get_user_model
from django.db.models import Q


class EmailOrUsernameModelBackend(ModelBackend):
    def get_user(self, user_id):
        # UserTimezoneMiddleware reads the profile on every signed-in request.
        UserModel = get_user_model()
        try:
            user = UserModel._default_manager.select_related("profile").get(pk=user_id)
        except UserModel.DoesNotExist:
            return None
        return user if self.user_can_authenticate(user) else None

    def authenticate(self, request, username=None, password=None, **kwargs):
        if not username or password is None:
            return None
        UserModel = get_user_model()
        # A username match wins; older accounts may have emails differing only in case.
        candidates = UserModel.objects.filter(
            Q(username=username) | Q(email__iexact=username)
        ).order_by("-is_active", "pk")
        candidates = sorted(candidates, key=lambda user: user.username != username)
        if not candidates:
            UserModel().set_password(password)  # Same cost as a real check.
            return None
        for user in candidates:
            if user.check_password(password) and self.user_can_authenticate(user):
                return user
        return None
