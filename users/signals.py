from .models import Profile
from django.dispatch import receiver
from django.contrib.auth.models import User
from django.db.models.signals import post_save
from allauth.account.signals import user_signed_up
from allauth.socialaccount.signals import social_account_added, social_account_removed

from .emails import notify_owner_of_signup, notify_security


# Basically we are hooking the create_user_profile and save_user_profile methods to the User model,
# whenever a save event occurs.
@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        Profile.objects.create(user=instance)


@receiver(post_save, sender=User)
def save_user_profile(sender, instance, **kwargs):
    instance.profile.save()


PROVIDER_NAMES = {"google": "Google", "github": "GitHub"}


@receiver(social_account_added)
def notify_social_account_added(request, sociallogin, **kwargs):
    name = PROVIDER_NAMES.get(sociallogin.account.provider, sociallogin.account.provider)
    notify_security(request, sociallogin.user, f"{name} sign-in was connected",
                    f"{name} can now be used to log in to your Autumn account.")


@receiver(social_account_removed)
def notify_social_account_removed(request, socialaccount, **kwargs):
    name = PROVIDER_NAMES.get(socialaccount.provider, socialaccount.provider)
    notify_security(request, socialaccount.user, f"{name} sign-in was removed",
                    f"{name} can no longer be used to log in to your Autumn account.")


@receiver(user_signed_up)
def notify_owner_of_social_signup(request, user, **kwargs):
    sociallogin = kwargs.get("sociallogin")
    if sociallogin is not None:
        name = PROVIDER_NAMES.get(sociallogin.account.provider, sociallogin.account.provider)
        notify_owner_of_signup(request, user, f"{name} sign-in")
