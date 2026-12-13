"""Endpoints a registered device calls with its own key (X-Device-Key), with
no signed-in person: uploading orders taken while the internet was down,
and checking which staff may still use the device offline.

The device is trusted to say which staff member took each order: that
person typed their PIN on it, checked offline against a hash the device kept
from their last online sign-in."""
from datetime import timedelta

from django.utils import timezone
from rest_framework import exceptions, permissions, serializers
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.billing.access import accepts_offline_order
from apps.billing.models import subscription_of
from apps.online.models import CustomerOrder, settings_for
from apps.restaurants.models import Device

from . import services
from .models import Order, Shift
from .serializers import OrderInput, OrderSerializer

MAX_BATCH = 50


def device_from(request):
    device = Device.find(request.headers.get('X-Device-Key', ''))
    if device is None or not device.is_active or not device.restaurant.is_active:
        raise exceptions.AuthenticationFailed('هذا الجهاز غير مسجّل أو موقوف.')
    return device


class SyncOrderInput(OrderInput):
    membership = serializers.IntegerField()
    created_at = serializers.DateTimeField()
    shift = serializers.IntegerField(required=False, allow_null=True)
    device_ref = serializers.CharField(max_length=20, required=False, allow_blank=True)


class DeviceView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sync'


class SyncOrdersView(DeviceView):
    """POST {orders: [...]} → {results: [{client_uuid, ok, order | error}]}.
    Each order stands alone: one bad order never blocks the others, and a
    repeat of an order already received just returns it again."""

    def post(self, request):
        device = device_from(request)
        Device.objects.filter(pk=device.pk).update(last_seen_at=timezone.now())
        raw = request.data.get('orders') if isinstance(request.data, dict) else None
        if not isinstance(raw, list) or len(raw) > MAX_BATCH:
            raise exceptions.ValidationError(f'أرسل قائمة orders (حتى {MAX_BATCH}).')
        results = [self._one(device, item) for item in raw]
        return Response({'results': results})

    def _one(self, device, item):
        uid = item.get('client_uuid') if isinstance(item, dict) else None
        s = SyncOrderInput(data=item)
        if not s.is_valid():
            return {'client_uuid': uid, 'ok': False, 'error': _flat(s.errors)}
        d = s.validated_data
        restaurant = device.restaurant
        try:
            done = restaurant.orders.filter(client_uuid=d['client_uuid']).first()
            if done is None:
                membership = restaurant.memberships.filter(pk=d['membership']).first()
                if membership is None:
                    raise exceptions.ValidationError('الموظف غير موجود.')
                now = timezone.now()
                created = min(d['created_at'], now)  # a device clock running fast
                created = max(created, now - timedelta(days=30))
                if not accepts_offline_order(restaurant, created):
                    raise exceptions.ValidationError('انطلب بعد ما انتهى اشتراك المطعم.')
                shift = Shift.objects.filter(pk=d.get('shift'), branch=device.branch).first() if d.get('shift') else None
                done, _ = services.create_order(
                    restaurant=restaurant, branch=device.branch, membership=membership, device=device,
                    data=d, created_at=created, shift=shift, lenient=True,
                )
            done = Order.objects.select_related('branch', 'created_by').prefetch_related('lines', 'payments').get(pk=done.pk)
            return {'client_uuid': uid, 'ok': True, 'order': OrderSerializer(done).data}
        except (exceptions.ValidationError, exceptions.PermissionDenied) as e:
            return {'client_uuid': uid, 'ok': False, 'error': _flat(e.detail)}


class DeviceStatusView(DeviceView):
    """Which staff are still active (the device forgets anyone else's
    offline PIN), and the branch's open shift."""

    def get(self, request):
        device = device_from(request)
        Device.objects.filter(pk=device.pk).update(last_seen_at=timezone.now())
        staff = device.restaurant.memberships.filter(is_active=True).prefetch_related('branches')
        shift = Shift.objects.filter(branch=device.branch, closed_at__isnull=True).first()
        return Response({
            'active_staff': [m.id for m in staff if m.can_use_branch(device.branch_id)],
            'open_shift': shift.id if shift else None,
            'server_time': timezone.now(),
            'subscription': subscription_of(device.restaurant).as_json(),
            'customer_orders': CustomerOrder.objects.filter(
                branch=device.branch, status=CustomerOrder.Status.PENDING).count(),
            'teryaq': settings_for(device.restaurant).teryaq_ready,
        })


def _flat(detail):
    if isinstance(detail, dict):
        return ' '.join(_flat(v) for v in detail.values())
    if isinstance(detail, list):
        return ' '.join(_flat(v) for v in detail)
    return str(detail)
