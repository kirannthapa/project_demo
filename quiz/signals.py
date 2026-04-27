"""
Signals: automatically create / update a UserProfile whenever
a User is created.
"""

import logging
from django.db.models.signals import post_save
from django.contrib.auth.models import User
from django.dispatch import receiver

from .models import UserProfile

logger = logging.getLogger(__name__)


@receiver(post_save, sender=User)
def create_or_update_user_profile(sender, instance, created, **kwargs):
    """
    Ensure every User has exactly one UserProfile.
    On creation  → create a fresh profile.
    On update    → save the existing profile (keeps stats in sync).
    """
    if created:
        try:
            UserProfile.objects.get_or_create(user=instance)
            logger.debug("UserProfile created for user '%s'.", instance.username)
        except Exception as exc:
            logger.error("Failed to create UserProfile for user '%s': %s", instance.username, exc)
    else:
        try:
            if hasattr(instance, "userprofile"):
                instance.userprofile.save()
        except UserProfile.DoesNotExist:
            UserProfile.objects.create(user=instance)