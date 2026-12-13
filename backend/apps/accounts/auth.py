from django.utils import timezone
from rest_framework import authentication, exceptions


class StaffPrincipal:
    """request.user for a PIN sign-in: the staff member, not a User account."""

    is_authenticated = True
    is_anonymous = False
    is_staff = False
    is_superuser = False

    def __init__(self, membership):
        self.membership = membership
        self.pk = None

    def __str__(self):
        return self.membership.display_name


class ApiTokenAuthentication(authentication.BaseAuthentication):
    keyword = 'Bearer'

    def authenticate(self, request):
        header = authentication.get_authorization_header(request).decode('latin-1').split()
        if not header or header[0] != self.keyword:
            return None
        if len(header) != 2:
            raise exceptions.AuthenticationFailed('رمز الدخول غير صالح.')
        from .models import ApiToken

        token = ApiToken.find(header[1])
        if token is None:
            raise exceptions.AuthenticationFailed('انتهت الجلسة، سجّل الدخول من جديد.')
        if token.is_staff_token:
            m = token.membership
            if not (m.is_active and m.restaurant.is_active and token.device and token.device.is_active):
                raise exceptions.AuthenticationFailed('هذا الحساب أو الجهاز موقوف.')
            from apps.billing.models import subscription_of
            sub = subscription_of(m.restaurant)
            if sub.is_blocked:
                raise exceptions.AuthenticationFailed(sub.warning())
            principal = StaffPrincipal(m)
        else:
            if not token.user.is_active:
                raise exceptions.AuthenticationFailed('هذا الحساب موقوف.')
            principal = token.user
        now = timezone.now()
        if token.last_used_at is None or (now - token.last_used_at).total_seconds() > 300:
            type(token).objects.filter(pk=token.pk).update(last_used_at=now)
        return principal, token

    def authenticate_header(self, request):
        return self.keyword
