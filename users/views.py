from .forms import UserRegisterForm, UserPasswordResetForm
from django.shortcuts import get_object_or_404, render, redirect
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.models import User
from django.contrib.auth.views import LoginView, PasswordResetConfirmView, PasswordResetView
from django.db.models import Q
from django.utils import timezone
from django.utils.http import urlsafe_base64_decode
from datetime import timedelta
from .emails import confirmation_tokens, notify_owner_of_signup, notify_security, send_confirmation
from .throttle import client_ip, over_limit
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.http import HttpResponse, FileResponse, HttpResponseBadRequest
from django.views.decorators.http import require_GET, require_POST
from allauth.socialaccount.forms import DisconnectForm
from allauth.socialaccount.models import SocialAccount
from allauth.socialaccount.providers.github import views as github_oauth_views
from allauth.socialaccount.providers.google import views as google_oauth_views
import logging
import mimetypes
import os
import requests
import smtplib

logger = logging.getLogger('main')

CONFIRMATION_WINDOW = timedelta(days=3)  # Matches PASSWORD_RESET_TIMEOUT, the token's lifetime.
SIGNUPS_PER_IP_PER_HOUR = 5
SIGNUPS_PER_HOUR = 20  # Site-wide; counted from the database, so a forged IP can't get past it.


def _unconfirmed():
    return User.objects.filter(is_active=False, profile__awaiting_email_confirmation=True)


def _release_unconfirmed(username, email):
    """Unconfirmed sign-ups can't hold a name or address against someone who can confirm it.

    An address goes to whoever signs up with it next (only its inbox can confirm);
    a username only once its link has expired, so nobody can bump a pending sign-up.
    """
    stale = _unconfirmed().filter(date_joined__lt=timezone.now() - CONFIRMATION_WINDOW)
    stale.delete()
    if email:
        _unconfirmed().filter(email__iexact=email.strip()).delete()


def register(request):
    if not settings.ALLOW_REGISTRATION:
        # Registration stays closed unless explicitly enabled via the
        # ALLOW_REGISTRATION env var.
        messages.error(request, 'Registration is disabled on this server.')
        return redirect('login')
    if request.method == 'POST':
        recent = User.objects.filter(date_joined__gte=timezone.now() - timedelta(hours=1)).count()
        if recent >= SIGNUPS_PER_HOUR or over_limit('signup', client_ip(request), SIGNUPS_PER_IP_PER_HOUR):
            messages.error(request, 'Too many sign-ups right now. Try again in an hour.')
            return render(request, 'users/register.html', {'form': UserRegisterForm(request.POST)}, status=429)
        _release_unconfirmed(request.POST.get('username', ''), request.POST.get('email', ''))
        form = UserRegisterForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            user.is_active = False
            user.save()
            user.profile.awaiting_email_confirmation = True
            user.profile.save(update_fields=['awaiting_email_confirmation'])
            return _send_confirmation_page(request, user)
        messages.error(request, 'Error creating account. Please try again.')
    else:
        form = UserRegisterForm()
    return render(request, 'users/register.html', {'form': form})


def _send_confirmation_page(request, user):
    sent = True
    try:
        send_confirmation(request, user)
    except (smtplib.SMTPException, OSError):
        logger.exception("Failed to send the confirmation email to user %s", user.pk)
        sent = False
    return render(request, 'users/register_done.html', {'email': user.email, 'sent': sent})


def register_resend(request):
    if request.method != 'POST':
        return render(request, 'users/register_done.html', {'resend_only': True})
    email = request.POST.get('email', '').strip()
    user = _unconfirmed().filter(email__iexact=email).first()
    limited = over_limit('confirm-resend', email, 3) or over_limit('confirm-resend-ip', client_ip(request), 10)
    if user is None or limited:
        # Same page either way, so this can't be used to probe for accounts.
        return render(request, 'users/register_done.html', {'email': email, 'sent': True})
    return _send_confirmation_page(request, user)


@require_GET
def register_confirm(request, uidb64, token):
    try:
        user = User.objects.get(pk=urlsafe_base64_decode(uidb64).decode())
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None
    if user is not None and user.is_active:
        messages.info(request, 'Your email is already confirmed. Log in to continue.')
        return redirect('login')
    if user is None or not confirmation_tokens.check_token(user, token):
        messages.error(request, 'That confirmation link has expired. Enter your email to get a new one.')
        return redirect('register_resend')
    user.is_active = True
    user.save(update_fields=['is_active'])
    user.profile.awaiting_email_confirmation = False
    user.profile.save(update_fields=['awaiting_email_confirmation'])
    login(request, user, backend='users.auth_backends.EmailOrUsernameModelBackend')
    notify_owner_of_signup(request, user, 'email sign-up')
    messages.success(request, f'Welcome to Autumn, {user.get_username()}.')
    return redirect('home')


class CustomPasswordResetView(PasswordResetView):
    form_class = UserPasswordResetForm

    def form_valid(self, form):
        email = form.cleaned_data['email']
        if over_limit('password-reset', email, 3) or over_limit('password-reset-ip', client_ip(self.request), 10):
            # Look the same as a sent email, so this can't be used to probe for accounts.
            return redirect(self.get_success_url())
        try:
            return super().form_valid(form)
        except (smtplib.SMTPException, OSError):
            logger.exception("Failed to send password reset email")
            form.add_error(None, "Couldn't send the email right now. Try again later.")
            return self.form_invalid(form)


class CustomPasswordResetConfirmView(PasswordResetConfirmView):
    def form_valid(self, form):
        response = super().form_valid(form)
        notify_security(self.request, form.user, 'Your password was changed',
                        'the password for your Autumn account was just changed with a reset link.')
        return response


class CustomLoginView(LoginView):
    def form_invalid(self, form):
        name = form.data.get('username', '').strip()
        self.awaiting_confirmation = bool(name) and _unconfirmed().filter(
            Q(username=name) | Q(email__iexact=name)
        ).exists()
        response = super().form_invalid(form)
        if self.awaiting_confirmation:
            messages.error(self.request, 'Confirm your email first: follow the link we sent when you signed up.')
        else:
            messages.error(self.request, 'Invalid username or password.')
        return response

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs),
                'awaiting_confirmation': getattr(self, 'awaiting_confirmation', False)}

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, 'Login successful.')
        return response


def _social_oauth_view(request, provider, view):
    enabled_setting = {
        'google': settings.GOOGLE_AUTH_ENABLED,
        'github': settings.GITHUB_AUTH_ENABLED,
    }
    if not enabled_setting[provider]:
        messages.error(request, f'{provider.title()} sign-in is not configured.')
        return redirect('login')
    return view(request)


def google_oauth_login(request):
    return _social_oauth_view(request, 'google', google_oauth_views.oauth2_login)


def google_oauth_callback(request):
    return _social_oauth_view(request, 'google', google_oauth_views.oauth2_callback)


def github_oauth_login(request):
    return _social_oauth_view(request, 'github', github_oauth_views.oauth2_login)


def github_oauth_callback(request):
    return _social_oauth_view(request, 'github', github_oauth_views.oauth2_callback)


@require_GET
def account_login_redirect(request):
    """Send allauth fallbacks to Autumn's canonical login page."""

    return redirect('login')


@login_required
@require_POST
def disconnect_social_account(request, provider):
    if provider not in {'google', 'github'}:
        return HttpResponseBadRequest('Unsupported social account provider.')

    account = get_object_or_404(
        SocialAccount,
        user=request.user,
        provider=provider,
    )
    form = DisconnectForm(data={'account': account.pk}, request=request)
    if form.is_valid():
        form.save()
        messages.success(request, f'{provider.title()} account disconnected.')
    else:
        error = next(
            (message for errors in form.errors.values() for message in errors),
            f'{provider.title()} could not be disconnected.',
        )
        messages.error(request, error)
    return redirect('settings_account')



@login_required
@require_POST
def set_background_dimming(request):
    """Persist the header's backdrop-dimming slider.

    The slider lives in the app header, so it fires on every drag. It writes
    one integer and returns no body: the page has already applied the value to
    --background-dim-opacity locally, and this is only catching up the server
    so the choice survives a reload and follows the user to another device.

    Clamped to the same 0-85 the profile form enforces rather than trusted,
    and saved with update_fields so a rapid drag cannot race the rest of the
    profile out from under a form the user may have open in another tab.
    """
    try:
        value = int(request.POST.get("value", ""))
    except (TypeError, ValueError):
        return HttpResponseBadRequest("value must be an integer")

    profile = request.user.profile
    profile.background_dimming = max(0, min(85, value))
    profile.save(update_fields=["background_dimming"])
    return HttpResponse(status=204)


@login_required
def download_background(request):
    """Force download of the user's current background image (automatic or manual)."""
    profile = request.user.profile

    # Automatic background sources
    if profile.automatic_background:
        from core.templatetags.background_images import (
            bing_background,
            nasa_apod_background,
            bing_background_title,
            nasa_apod_title,
        )
        if profile.bing_background:
            url = bing_background()
            title = bing_background_title() or 'bing_daily'
        elif profile.nasa_apod_background:
            url = nasa_apod_background()
            title = nasa_apod_title() or 'nasa_apod'
        else:
            messages.error(request, 'No automatic background source selected.')
            return redirect('settings_account')

        if not url:
            messages.error(request, 'No automatic background image available right now.')
            return redirect('settings_account')

        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            content_type = resp.headers.get('Content-Type') or mimetypes.guess_type(url)[0] or 'application/octet-stream'
            ext = mimetypes.guess_extension(content_type) or '.jpg'
            filename = f"{title}{ext}".replace(' ', '_')
            response = HttpResponse(resp.content, content_type=content_type)
            response['Content-Disposition'] = f'attachment; filename="{filename}"'
            return response
        except Exception as e:
            logger.warning('Failed to fetch automatic background for download: %s', e)
            messages.error(request, 'Failed to download automatic background image.')
            return redirect('settings_account')

    # Manual uploaded background
    if profile.background_image:
        try:
            file_field = profile.background_image
            filename = os.path.basename(file_field.name)
            return FileResponse(file_field.open('rb'), as_attachment=True, filename=filename)
        except Exception as e:
            logger.error('Failed to open manual background for download: %s', e)
            messages.error(request, 'Failed to download background image.')
            return redirect('settings_account')

    messages.error(request, 'No background image to download.')
    return redirect('settings_account')
