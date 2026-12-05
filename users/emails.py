"""Account emails: sign-up confirmation, security notices and the owner's sign-up notice."""

import logging
import smtplib

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.mail import EmailMultiAlternatives, send_mail
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

logger = logging.getLogger("main")


class EmailConfirmationTokenGenerator(PasswordResetTokenGenerator):
    """Valid until the account is activated or its email changes (then it stops matching)."""

    key_salt = "users.emails.EmailConfirmationTokenGenerator"

    def _make_hash_value(self, user, timestamp):
        return f"{user.pk}{user.email}{user.is_active}{timestamp}"


confirmation_tokens = EmailConfirmationTokenGenerator()


def site_context(request):
    return {"protocol": "https" if request.is_secure() else "http", "domain": request.get_host()}


def send_templated(to, subject, template, context):
    message = EmailMultiAlternatives(
        subject, render_to_string(f"users/email/{template}.txt", context), None, [to]
    )
    message.attach_alternative(render_to_string(f"users/email/{template}.html", context), "text/html")
    message.send()


def send_confirmation(request, user):
    """Raises on SMTP failure so the caller can offer a resend."""
    site = site_context(request)
    path = reverse("register_confirm", kwargs={
        "uidb64": urlsafe_base64_encode(force_bytes(user.pk)),
        "token": confirmation_tokens.make_token(user),
    })
    send_templated(user.email, "Confirm your Autumn email", "confirm", {
        **site, "user": user,
        "action_url": f"{site['protocol']}://{site['domain']}{path}", "action_label": "Confirm email",
    })


def notify_security(request, user, heading, message, to=None):
    """Tell the account owner that access to their account changed. Never blocks the change."""
    address = to or user.email
    if not address:
        return
    site = site_context(request)
    try:
        send_templated(address, f"Autumn: {heading}", "notice", {
            **site, "user": user, "heading": heading, "message": message,
            "action_url": f"{site['protocol']}://{site['domain']}{reverse('password_reset')}",
            "action_label": "Reset password",
        })
    except (smtplib.SMTPException, OSError):
        logger.exception("Failed to send security notice %r to user %s", heading, user.pk)


def notify_owner_of_signup(request, user, how):
    owners = list(
        User.objects.filter(is_superuser=True, is_active=True)
        .exclude(pk=user.pk).exclude(email="").values_list("email", flat=True)
    )
    if not owners:
        return
    site = site_context(request)
    body = (
        f"{user.get_username()} <{user.email}> just joined Autumn ({how}).\n\n"
        f"Accounts: {User.objects.filter(is_active=True).count()}\n"
        f"Admin: {site['protocol']}://{site['domain']}{reverse('admin:auth_user_change', args=[user.pk])}\n"
    )
    try:
        send_mail(f"New Autumn account: {user.get_username()}", body, None, owners)
    except (smtplib.SMTPException, OSError):
        logger.exception("Failed to send the sign-up notice for user %s", user.pk)
