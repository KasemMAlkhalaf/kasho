"""Where a subscription that ran out stops a restaurant: staff sign-in,
selling, and orders uploaded from a device after the cut-off. The owner's
dashboard stays open so they can still see their data."""
from rest_framework import exceptions, status

from .models import subscription_of


class SubscriptionBlocked(exceptions.APIException):
    status_code = status.HTTP_402_PAYMENT_REQUIRED
    default_code = 'subscription_blocked'
    default_detail = 'انتهى اشتراك المطعم. تواصل مع كاشو للتجديد.'


def check_can_work(restaurant):
    sub = subscription_of(restaurant)
    if sub.is_blocked:
        raise SubscriptionBlocked(sub.warning())
    return sub


def accepts_offline_order(restaurant, created_at):
    """An order taken offline counts if it was taken before the cut-off."""
    sub = subscription_of(restaurant)
    return not sub.is_blocked or created_at < sub.blocks_at
