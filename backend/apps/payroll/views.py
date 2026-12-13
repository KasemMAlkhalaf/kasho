"""Check in / check out on a restaurant device with a PIN (no sign-in needed)."""
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.billing.access import check_can_work
from apps.orders.sync import DeviceView, device_from
from apps.restaurants.models import Membership, pin_digest

from . import services


class PinInput(serializers.Serializer):
    pin = serializers.RegexField(r'^\d{4,6}$', error_messages={'invalid': 'الرمز السري من 4 إلى 6 أرقام.'})


class AttendanceView(DeviceView):
    """POST {pin} → checks the person in, or out if they're in.
    {name, action: in|out, at, hours}"""

    throttle_scope = 'pin'

    def post(self, request):
        device = device_from(request)
        check_can_work(device.restaurant)
        s = PinInput(data=request.data)
        s.is_valid(raise_exception=True)
        m = Membership.objects.filter(restaurant=device.restaurant, is_active=True,
                                      pin_hash=pin_digest(device.restaurant_id, s.validated_data['pin'])).first()
        if m is None or not m.can_use_branch(device.branch_id):
            raise ValidationError('الرمز السري غير صحيح.')
        rec, action = services.check_in_out(m, device)
        return Response({'name': m.display_name, 'action': action,
                         'at': rec.check_out if action == 'out' else rec.check_in,
                         'hours': rec.hours})
