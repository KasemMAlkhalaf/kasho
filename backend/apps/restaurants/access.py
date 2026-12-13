"""Who may do what inside a restaurant. Every restaurant URL goes through
RestaurantScopedMixin, which finds the caller's membership or answers 404
(so one restaurant cannot even learn that another exists)."""
from django.shortcuts import get_object_or_404
from rest_framework import exceptions, permissions

from .models import MANAGER_ROLES, Membership, Restaurant


def membership_for(request, restaurant_id):
    token = request.auth
    if token is None:
        return None
    if token.is_staff_token:
        m = token.membership
        return m if m.restaurant_id == int(restaurant_id) else None
    return (
        Membership.objects.select_related('restaurant')
        .filter(user=request.user, restaurant_id=restaurant_id, is_active=True, restaurant__is_active=True)
        .first()
    )


class RestaurantScopedMixin:
    """Sets self.restaurant and self.membership. Reads are open to every
    member; writes need one of `write_roles` (owner and manager by default)."""

    write_roles = MANAGER_ROLES
    read_roles = None  # None = every role

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        rid = kwargs.get('restaurant_pk')
        self.membership = membership_for(request, rid)
        if self.membership is None:
            raise exceptions.NotFound('المطعم غير موجود.')
        self.restaurant = self.membership.restaurant
        allowed = self.read_roles if request.method in permissions.SAFE_METHODS else self.write_roles
        if allowed is not None and self.membership.role not in allowed:
            raise exceptions.PermissionDenied('ليس لديك صلاحية لهذا الإجراء.')

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx['restaurant'] = getattr(self, 'restaurant', None)
        ctx['membership'] = getattr(self, 'membership', None)
        return ctx


class UserTokenOnly(permissions.BasePermission):
    """Account-level actions (create a restaurant, list my restaurants) need a
    phone + password sign-in, not a device PIN."""

    message = 'هذا الإجراء يحتاج تسجيل الدخول بالهاتف وكلمة المرور.'

    def has_permission(self, request, view):
        return request.auth is not None and not request.auth.is_staff_token


def get_restaurant_or_404(pk):
    return get_object_or_404(Restaurant, pk=pk)
