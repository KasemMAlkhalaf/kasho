from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import permissions, serializers, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.billing.access import check_can_work
from apps.billing.models import subscription_of
from apps.restaurants.models import Device, Membership, pin_digest

from .models import ApiToken
from .phone import normalize_phone

User = get_user_model()


def membership_json(m):
    return {
        'id': m.id,
        'display_name': m.display_name,
        'role': m.role,
        'role_label': m.get_role_display(),
        'restaurant': {'id': m.restaurant_id, 'name': m.restaurant.name},
    }


class LoginSerializer(serializers.Serializer):
    phone = serializers.CharField()
    password = serializers.CharField(style={'input_type': 'password'})


class LoginView(APIView):
    """Owners and managers: phone + password → a token for every restaurant
    they belong to."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'login'

    def post(self, request):
        s = LoginSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            phone = normalize_phone(s.validated_data['phone'])
        except DjangoValidationError:
            phone = None
        user = phone and authenticate(request, phone=phone, password=s.validated_data['password'])
        if not user:
            return Response({'detail': 'رقم الهاتف أو كلمة المرور غير صحيحة.'}, status=status.HTTP_400_BAD_REQUEST)
        token, secret = ApiToken.issue(user=user)
        memberships = user.memberships.filter(is_active=True, restaurant__is_active=True).select_related('restaurant')
        return Response({
            'token': secret,
            'expires_at': token.expires_at,
            'user': {'id': user.id, 'name': user.name, 'phone': user.phone},
            'memberships': [membership_json(m) for m in memberships],
        })


class PinLoginSerializer(serializers.Serializer):
    pin = serializers.RegexField(r'^\d{4,6}$', error_messages={'invalid': 'الرمز السري من 4 إلى 6 أرقام.'})


class PinLoginView(APIView):
    """Staff on a registered device: X-Device-Key header + PIN → a token bound
    to that staff member and that device (12 hours, one shift)."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'pin'

    def post(self, request):
        device = Device.find(request.headers.get('X-Device-Key', ''))
        if device is None or not device.is_active or not device.restaurant.is_active:
            return Response({'detail': 'هذا الجهاز غير مسجّل أو موقوف.'}, status=status.HTTP_403_FORBIDDEN)
        s = PinLoginSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        sub = check_can_work(device.restaurant)
        m = (
            Membership.objects.select_related('restaurant')
            .filter(
                restaurant=device.restaurant,
                pin_hash=pin_digest(device.restaurant_id, s.validated_data['pin']),
                is_active=True,
            )
            .first()
        )
        if m is None or not m.can_use_branch(device.branch_id):
            return Response({'detail': 'الرمز السري غير صحيح.'}, status=status.HTTP_400_BAD_REQUEST)
        token, secret = ApiToken.issue(membership=m, device=device, days=0.5)
        Device.objects.filter(pk=device.pk).update(last_seen_at=timezone.now())
        return Response({
            'token': secret,
            'expires_at': token.expires_at,
            'membership': membership_json(m),
            'branch': {'id': device.branch_id, 'name': device.branch.name},
            'subscription': sub.as_json(),
        })


class LogoutView(APIView):
    def post(self, request):
        request.auth.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        token = request.auth
        if token.is_staff_token:
            return Response({'membership': membership_json(token.membership),
                             'branch': {'id': token.device.branch_id, 'name': token.device.branch.name},
                             'subscription': subscription_of(token.membership.restaurant).as_json()})
        user = request.user
        memberships = user.memberships.filter(is_active=True, restaurant__is_active=True).select_related('restaurant')
        return Response({
            'user': {'id': user.id, 'name': user.name, 'phone': user.phone},
            'memberships': [membership_json(m) for m in memberships],
        })
