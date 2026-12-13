from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.restaurants.models import Restaurant

from .models import Subscription


@receiver(post_save, sender=Restaurant)
def start_trial(sender, instance, created, raw=False, **kwargs):
    """Every new restaurant starts on a free trial of the default plan."""
    if created and not raw and not getattr(instance, '_skip_trial', False):
        Subscription.start(instance)
