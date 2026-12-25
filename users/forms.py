from django import forms
from .emails import send_templated
from django.contrib.auth.models import User
from django.contrib.auth.forms import UserCreationForm, AuthenticationForm, UsernameField, PasswordResetForm
from django.urls import reverse


def clean_unique_email(form):
    """Each email belongs to one account: login by email and reset links depend on it."""
    email = form.cleaned_data.get('email', '').strip()
    others = User.objects.filter(email__iexact=email)
    if form.instance.pk:
        others = others.exclude(pk=form.instance.pk)
    if email and others.exists():
        raise forms.ValidationError('An account already uses this email.')
    return email


class UserPasswordResetForm(PasswordResetForm):
    def send_mail(
        self, subject_template_name, email_template_name, context,
        from_email, to_email, html_email_template_name=None,
    ):
        # Django's default swallows send failures. Let the view show a retry error,
        # while retaining Django's account filtering and token generation.
        path = reverse("password_reset_confirm", kwargs={"uidb64": context["uid"], "token": context["token"]})
        send_templated(to_email, "Reset your Autumn password", "password_reset", {
            **context, "action_url": f"{context['protocol']}://{context['domain']}{path}",
            "action_label": "Reset password",
        })


class UserRegisterForm(UserCreationForm):
    username = forms.CharField(widget=forms.TextInput(attrs={'placeholder': 'Username', 'class': 'full-width'}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={'placeholder': 'example@domain.com', 'class': 'full-width'}),)
    password1 = forms.CharField(widget=forms.PasswordInput(attrs={'placeholder': 'Password', 'class': 'full-width'}))
    password2 = forms.CharField(label='Confirm password',
                                widget=forms.PasswordInput(attrs={
                                    'placeholder': 'Confirm Password',
                                    'class': 'full-width'
                                }))

    class Meta:
        model = User
        fields = ['username', 'email', 'password1', 'password2']

    clean_email = clean_unique_email


class UserLoginForm(AuthenticationForm):
    username = UsernameField(widget=forms.TextInput(attrs={'placeholder': 'Username or email', 'class': 'full-width'}),
                             label="Username or email")
    password = forms.CharField(widget=forms.PasswordInput(
        attrs={'placeholder': 'Password', 'class': 'full-width', 'autocomplete': 'on', 'id': 'password'}),
        label="Password")


class AccountUpdateForm(forms.ModelForm):
    email = forms.EmailField()

    class Meta:
        model = User
        fields = ['username', 'email', 'first_name', 'last_name']

    clean_email = clean_unique_email
