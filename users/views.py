from .forms import UserRegisterForm, UserPasswordResetForm
from django.shortcuts import render, redirect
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
from django.conf import settings
from django.views.decorators.http import require_GET
from allauth.socialaccount.providers.github import views as github_oauth_views
from allauth.socialaccount.providers.google import views as google_oauth_views
import logging
import smtplib

logger = logging.getLogger('main')

CONFIRMATION_WINDOW = timedelta(days=3)  # Matches PASSWORD_RESET_TIMEOUT, the token's lifetime.
SIGNUPS_PER_IP_PER_HOUR = 5
SIGNUPS_PER_HOUR = 20  # Site-wide; counted from the database, so a forged IP can't get past it.


def _unconfirmed():
    return User.objects.filter(is_active=False, profile__awaiting_email_confirmation=True)


def _release_unconfirmed(email):
    """Unconfirmed sign-ups can't hold a name or address against someone who can confirm it.

    An address goes to whoever signs up with it next (only its inbox can confirm);
    a username only once its link has expired, so nobody can bump a pending sign-up.
    """
    _unconfirmed().filter(date_joined__lt=timezone.now() - CONFIRMATION_WINDOW).delete()
    if email:
        _unconfirmed().filter(email__iexact=email.strip()).delete()


def register(request):
    if not settings.ALLOW_REGISTRATION:
        messages.error(request, 'Registration is disabled on this server.')
        return redirect('login')
    if request.method == 'POST':
        recent = User.objects.filter(date_joined__gte=timezone.now() - timedelta(hours=1)).count()
        if recent >= SIGNUPS_PER_HOUR or over_limit('signup', client_ip(request), SIGNUPS_PER_IP_PER_HOUR):
            messages.error(request, 'Too many sign-ups right now. Try again in an hour.')
            return render(request, 'users/register.html', {'form': UserRegisterForm(request.POST)}, status=429)
        _release_unconfirmed(request.POST.get('email', ''))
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
    awaiting_confirmation = False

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
